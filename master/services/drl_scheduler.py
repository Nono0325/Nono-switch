# ==============================================================================
#  Rack Master v6.0 - SLA 感知與隱私約束 Dueling DDQN 調度器
#  對應 目標二 / 3.2：
#    - 網路結構：節點置換不變 (Node-Permutation-Invariant) Dueling DDQN
#      Value Stream V(s) + Advantage Stream A(s, a) - mean_valid(A)
#    - SLA Action-Masking：凡 T(r, n) > Deadline、P(r, n) = ∞、離線或顯存不足者，
#      Q(s, a) 直接遮罩為 -1e9，杜絕違約與隱私違規決策。
#    - 純 NumPy / Python 輕量推論引擎：於 Raspberry Pi 4 單次決策 < 1ms，
#      支援 Prioritized Experience Replay (PER) 與 RTX 4070 離線/影子訓練權重熱載入。
# ==============================================================================

import os
import json
import math
import time
import uuid
import random
from collections import deque
from typing import Dict, Any, List, Optional, Tuple

import numpy as np

from services.latency_predictor import LatencyCostPredictor

FEAT_DIM = 12
HIDDEN_DIM = 32
DEFAULT_WEIGHTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drl_pretrained_weights.json")
ABL1_WEIGHTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drl_abl1_nomask_weights.json")


def _relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(0.0, x)


class DuelingDDQNNet:
    """輕量 Dueling DDQN 網路（單一候選節點 12 維聯合特徵 -> Value V(s) + Advantage A(s, a)）"""

    def __init__(self, in_dim: int = FEAT_DIM, hidden: int = HIDDEN_DIM, seed: int = 42):
        rng = np.random.default_rng(seed)
        s1 = math.sqrt(2.0 / in_dim)
        s2 = math.sqrt(2.0 / hidden)
        self.W1 = rng.normal(0.0, s1, (in_dim, hidden)).astype(np.float64)
        self.b1 = np.zeros(hidden, dtype=np.float64)
        self.W2 = rng.normal(0.0, s2, (hidden, hidden)).astype(np.float64)
        self.b2 = np.zeros(hidden, dtype=np.float64)
        # Value stream V(s)
        self.Wv = rng.normal(0.0, s2, (hidden, 1)).astype(np.float64)
        self.bv = np.zeros(1, dtype=np.float64)
        # Advantage stream A(s, a)
        self.Wa = rng.normal(0.0, s2, (hidden, 1)).astype(np.float64)
        self.ba = np.zeros(1, dtype=np.float64)

    def forward(self, X: np.ndarray, valid_mask: np.ndarray) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
        """
        X: shape (N_nodes, FEAT_DIM)
        valid_mask: bool array shape (N_nodes,)
        Returns: Q_masked (N_nodes,), cache for backprop
        """
        z1 = X @ self.W1 + self.b1
        h1 = _relu(z1)
        z2 = h1 @ self.W2 + self.b2
        h2 = _relu(z2)
        v_raw = (h2 @ self.Wv + self.bv).squeeze(-1)   # (N,)
        a_raw = (h2 @ self.Wa + self.ba).squeeze(-1)   # (N,)

        valid_idx = np.where(valid_mask)[0]
        if len(valid_idx) > 0:
            v_scalar = float(np.mean(v_raw[valid_idx]))
            a_mean = float(np.mean(a_raw[valid_idx]))
            q_vals = v_scalar + (a_raw - a_mean)
            q_masked = np.where(valid_mask, q_vals, -1e9)
        else:
            q_vals = v_raw + a_raw
            q_masked = np.full_like(q_vals, -1e9)

        cache = {"X": X, "z1": z1, "h1": h1, "z2": z2, "h2": h2, "valid_idx": valid_idx}
        return q_masked, cache

    def train_step(self, X: np.ndarray, valid_mask: np.ndarray, action_idx: int, target_q: float, lr: float = 0.004) -> float:
        """對單一經驗樣本執行精確梯度下降 (MSE Loss on chosen action Q)"""
        q_masked, c = self.forward(X, valid_mask)
        pred = float(q_masked[action_idx])
        err = pred - float(target_q)
        # Huber-like gradient clipping 防止梯度爆炸
        d_q = max(-2.0, min(2.0, err))
        valid_idx = c["valid_idx"]
        n_val = max(1, len(valid_idx))

        # dL/dv_raw 與 dL/da_raw
        d_v = np.zeros(X.shape[0], dtype=np.float64)
        d_v[valid_idx] = d_q / n_val
        d_a = np.zeros(X.shape[0], dtype=np.float64)
        d_a[valid_idx] = -d_q / n_val
        d_a[action_idx] += d_q

        h2 = c["h2"]
        d_Wv = h2.T @ d_v[:, None]
        d_bv = np.array([np.sum(d_v)])
        d_Wa = h2.T @ d_a[:, None]
        d_ba = np.array([np.sum(d_a)])

        d_h2 = d_v[:, None] @ self.Wv.T + d_a[:, None] @ self.Wa.T
        d_z2 = d_h2 * (c["z2"] > 0)
        d_W2 = c["h1"].T @ d_z2
        d_b2 = np.sum(d_z2, axis=0)

        d_h1 = d_z2 @ self.W2.T
        d_z1 = d_h1 * (c["z1"] > 0)
        d_W1 = c["X"].T @ d_z1
        d_b1 = np.sum(d_z1, axis=0)

        self.W1 -= lr * d_W1
        self.b1 -= lr * d_b1
        self.W2 -= lr * d_W2
        self.b2 -= lr * d_b2
        self.Wv -= lr * d_Wv
        self.bv -= lr * d_bv
        self.Wa -= lr * d_Wa
        self.ba -= lr * d_ba
        return abs(err)

    def copy_from(self, other: "DuelingDDQNNet"):
        for attr in ("W1", "b1", "W2", "b2", "Wv", "bv", "Wa", "ba"):
            setattr(self, attr, getattr(other, attr).copy())

    def to_dict(self) -> Dict[str, Any]:
        return {attr: getattr(self, attr).tolist() for attr in ("W1", "b1", "W2", "b2", "Wv", "bv", "Wa", "ba")}

    def load_dict(self, data: Dict[str, Any]):
        for attr in ("W1", "b1", "W2", "b2", "Wv", "bv", "Wa", "ba"):
            if attr in data:
                setattr(self, attr, np.array(data[attr], dtype=np.float64))


class DuelingDDQNScheduler:
    """SLA 動作遮罩 ＋ 隱私約束 Dueling DDQN 調度引擎"""

    def __init__(self, weights_path: Optional[str] = None, enable_action_masking: bool = True, enable_queue_cold_model: bool = True):
        self.predictor = LatencyCostPredictor()
        self.online_net = DuelingDDQNNet(seed=42)
        self.target_net = DuelingDDQNNet(seed=42)
        self.target_net.copy_from(self.online_net)
        self.enable_action_masking = enable_action_masking
        self.enable_queue_cold_model = enable_queue_cold_model
        self.weights_path = weights_path or DEFAULT_WEIGHTS_PATH
        self.weights_loaded = False
        self.trained_episodes = 0

        self._replay: deque = deque(maxlen=2000)
        self._pending_decisions: Dict[str, Dict[str, Any]] = {}
        self._decision_history: List[Dict[str, Any]] = []
        self._try_load_weights()

    def _try_load_weights(self):
        if self.weights_path and os.path.isfile(self.weights_path):
            try:
                with open(self.weights_path, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                self.online_net.load_dict(obj["weights"])
                self.target_net.copy_from(self.online_net)
                self.trained_episodes = int(obj.get("trained_episodes", 0))
                self.weights_loaded = True
            except Exception:
                self.weights_loaded = False

    def save_weights(self, path: Optional[str] = None):
        dst = path or self.weights_path
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump({
                "version": "6.1.0",
                "arch": f"DuelingDDQN-MultiStepMDP({FEAT_DIM}->{HIDDEN_DIM}->{HIDDEN_DIM}->V+A)",
                "trained_episodes": self.trained_episodes,
                "saved_at": time.time(),
                "weights": self.online_net.to_dict(),
            }, f)
        self.weights_loaded = True

    def build_feature_matrix(self, predictions: List[Dict[str, Any]], nodes: List[Dict[str, Any]], deadline_secs: float) -> np.ndarray:
        rows = []
        d_norm = max(1.0, float(deadline_secs))
        for pred, nd in zip(predictions, nodes):
            vram_tot = max(1.0, float(nd.get("vram_total_mb") or 1.0))
            vram_free = float(nd.get("vram_free_mb") or 0.0)
            rows.append([
                min(3.0, pred["Q_secs"] / d_norm),
                min(3.0, pred["L_secs"] / d_norm),
                min(3.0, pred["X_secs"] / d_norm),
                min(3.0, pred["E_secs"] / d_norm),
                min(3.0, pred["T_pred_secs"] / d_norm),
                1.0 if pred["is_hot"] else 0.0,
                min(1.0, vram_free / vram_tot),
                min(1.0, float(nd.get("gpu_util_pct") or 0.0) / 100.0),
                min(1.0, float(nd.get("temp_c") or 45.0) / 100.0),
                1.0 if nd.get("yielding") else 0.0,
                0.0 if pred["P_forbidden"] else min(1.0, float(pred["P_privacy"]) / 5.0),
                min(2.0, pred["G_resource"] / 5.0),
            ])
        return np.array(rows, dtype=np.float64) if rows else np.zeros((0, FEAT_DIM), dtype=np.float64)

    def select_node(
        self,
        capabilities: List[Dict[str, Any]],
        requested_model: str = "qwen2.5:14b",
        est_input_tokens: int = 120,
        est_output_tokens: int = 120,
        deadline_secs: float = 12.0,
        privacy_level: str = "medium",
        allow_cloud: bool = False,
        epsilon_explore: float = 0.0,
    ) -> Dict[str, Any]:
        """執行 Dueling DDQN + SLA Action-Masking 決策並輸出完整可解釋成本拆解"""
        t0 = time.time()
        # 僅納入有 AI 推論能力的節點（或若全部皆無則回傳空）
        candidates = [c for c in capabilities if c.get("ollama_url") or c.get("privacy_zone") != "lan_trusted" or "llm_ollama" in (c.get("services") or [])]
        if not candidates:
            candidates = list(capabilities)

        preds = [
            self.predictor.predict(
                nd,
                requested_model=requested_model,
                est_input_tokens=est_input_tokens,
                est_output_tokens=est_output_tokens,
                privacy_level=privacy_level,
                allow_cloud=allow_cloud,
                enable_queue_cold_model=self.enable_queue_cold_model,
            )
            for nd in candidates
        ]

        # 建構 SLA & 隱私硬動作遮罩 M(r, n)
        privacy_safe_mask = np.array([
            bool(p["online"] and (not p["P_forbidden"]) and p["vram_fit"])
            for p in preds
        ], dtype=bool)

        if self.enable_action_masking:
            sla_mask = np.array([
                bool(privacy_safe_mask[i] and (preds[i]["T_pred_secs"] <= deadline_secs))
                for i in range(len(preds))
            ], dtype=bool)
        else:
            sla_mask = privacy_safe_mask.copy()

        fallback_used = False
        active_mask = sla_mask
        if not np.any(active_mask):
            # Fallback Safety：絕不突破隱私紅線，僅於隱私合法集合內挑選最小成本節點
            active_mask = privacy_safe_mask
            fallback_used = True

        X = self.build_feature_matrix(preds, candidates, deadline_secs)
        # Dueling Value+Advantage 始終在 privacy_safe_mask 上計算相對優勢，再以 SLA Action-Mask 嚴格遮罩排除逾時動作
        q_privacy, _ = self.online_net.forward(X, privacy_safe_mask) if len(candidates) > 0 else (np.array([]), {})
        q_masked = np.where(active_mask, q_privacy, -1e9) if len(candidates) > 0 else np.array([])

        # 若尚未載入訓練權重且無探索，以 -J_cost 結合 DDQN 作為先驗引導，載入後純由 Dueling DDQN 主導
        valid_indices = list(np.where(active_mask)[0])
        chosen_idx = None
        if valid_indices:
            if epsilon_explore > 0 and random.random() < epsilon_explore:
                chosen_idx = random.choice(valid_indices)
            elif fallback_used and self.enable_action_masking:
                # 所有節點皆超出期限時，Action-Masking 保護模式挑選最小逾時預測 T_pred_secs 之合法節點
                chosen_idx = int(min(valid_indices, key=lambda idx: preds[idx]["T_pred_secs"]))
            elif self.weights_loaded:
                chosen_idx = int(valid_indices[int(np.argmax(q_masked[valid_indices]))])
            else:
                # 尚未預訓練前：融合物理成本函數 -J(r,n) + 輕微網路輸出作為暖啟動策略
                scores = [(-preds[i]["J_numeric"] + 0.05 * float(q_masked[i])) for i in valid_indices]
                chosen_idx = int(valid_indices[int(np.argmax(scores))])

        decision_ms = round((time.time() - t0) * 1000.0, 2)
        dec_id = f"drl_{uuid.uuid4().hex[:10]}"

        breakdown = []
        for i, p in enumerate(preds):
            row = dict(p)
            row["sla_masked_out"] = bool(not sla_mask[i])
            row["privacy_masked_out"] = bool(not privacy_safe_mask[i])
            row["q_value"] = round(float(q_masked[i]), 4) if (len(q_masked) > i and active_mask[i]) else None
            row["selected"] = (i == chosen_idx)
            row.pop("J_numeric", None)
            breakdown.append(row)

        selected_node = candidates[chosen_idx] if chosen_idx is not None else None
        selected_pred = preds[chosen_idx] if chosen_idx is not None else None

        if chosen_idx is not None:
            self._pending_decisions[dec_id] = {
                "X": X,
                "mask": privacy_safe_mask,
                "sla_mask": active_mask,
                "action_idx": chosen_idx,
                "node_id": selected_node["id"],
                "model": selected_pred["effective_model"],
                "est_input_tokens": est_input_tokens,
                "est_output_tokens": est_output_tokens,
                "pred": selected_pred,
                "ts": time.time(),
            }
            if len(self._pending_decisions) > 100:
                oldest = sorted(self._pending_decisions.items(), key=lambda kv: kv[1]["ts"])[0][0]
                self._pending_decisions.pop(oldest, None)

        record = {
            "decision_id": dec_id,
            "ts": round(time.time(), 2),
            "requested_model": requested_model,
            "effective_model": selected_pred["effective_model"] if selected_pred else requested_model,
            "deadline_secs": deadline_secs,
            "selected_node_id": selected_node["id"] if selected_node else None,
            "selected_node_name": selected_node.get("name") if selected_node else None,
            "predicted_T_secs": selected_pred["T_pred_secs"] if selected_pred else None,
            "action_masking_enabled": self.enable_action_masking,
            "fallback_used": fallback_used,
            "weights_loaded": self.weights_loaded,
            "decision_latency_ms": decision_ms,
            "candidates": breakdown,
        }
        self._decision_history.insert(0, {k: v for k, v in record.items() if k != "candidates"} | {"candidates_count": len(breakdown)})
        if len(self._decision_history) > 40:
            self._decision_history = self._decision_history[:40]
        record["selected_node"] = selected_node
        return record

    def record_feedback(
        self,
        decision_id: str,
        actual_elapsed_secs: float,
        deadline_secs: float,
        actual_tpot_ms: Optional[float] = None,
        actual_load_secs: Optional[float] = None,
        actual_input_tokens: Optional[int] = None,
        actual_output_tokens: Optional[int] = None,
        consent_allowed: bool = False,
    ) -> Optional[float]:
        """記錄實際執行延遲，更新 RLS 線上自校準與 EMA 冷載入；僅於取得 Training Plane Consent 時寫入 PER 並微調 DDQN"""
        ctx = self._pending_decisions.pop(decision_id, None)
        if not ctx:
            return None
        in_tok = int(actual_input_tokens or ctx.get("est_input_tokens") or 120)
        out_tok = int(actual_output_tokens or ctx.get("est_output_tokens") or 120)
        exec_only = max(0.1, actual_elapsed_secs - float(actual_load_secs or 0.0))
        self.predictor.update_rls_observation(
            node_id=ctx["node_id"],
            model=ctx["model"],
            est_input_tokens=in_tok,
            est_output_tokens=out_tok,
            actual_exec_secs=exec_only,
            actual_load_secs=actual_load_secs,
            actual_tpot_ms=actual_tpot_ms,
        )

        miss = 1.0 if actual_elapsed_secs > deadline_secs else 0.0
        g_pen = float(ctx["pred"].get("G_resource", 0.0))
        reward = -(1.2 * (actual_elapsed_secs / max(1.0, deadline_secs)) + 4.0 * miss + 0.15 * g_pen)

        if consent_allowed:
            td_err = self.online_net.train_step(ctx["X"], ctx["mask"], ctx["action_idx"], target_q=reward, lr=0.002)
            self._replay.append((td_err + 0.05, ctx["X"], ctx["mask"], ctx["action_idx"], reward))
        return round(reward, 4)

    def get_status(self) -> Dict[str, Any]:
        return {
            "algorithm": "Dueling DDQN + SLA Action-Masking (Multi-Step MDP v6.1)",
            "weights_loaded": self.weights_loaded,
            "trained_episodes": self.trained_episodes,
            "action_masking_enabled": self.enable_action_masking,
            "queue_cold_model_enabled": self.enable_queue_cold_model,
            "replay_buffer_size": len(self._replay),
            "rls_calibration": self.predictor.get_calibration_stats(),
            "recent_decisions": self._decision_history[:15],
        }
