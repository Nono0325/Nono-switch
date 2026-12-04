# ==============================================================================
#  Rack Master v6.1 - 四因子完成時間預測器與 RLS 線上自校準器 (LatencyPredictor)
#  對應 3.2 + v6.1 改進二：
#    T(r, n) = Q(n) + L(r, n) + X(r, n) + E(r, n)
#    J(r, n) = T(r, n) + P(r, n) + G(r, n)
#    - 帶遺忘因子 λ=0.92 之遞迴最小平方法 (RLS) 線上校準 E(r,n) = θ0 + θ1·Kin + θ2·Kout
#    - 指數滑動平均線上校準真實冷載入時間 L(r,n) 與實測 TPOT
# ==============================================================================

import math
from typing import Dict, Any, Tuple, Optional

import numpy as np

MODEL_SIZE_GB_HINTS = {
    "qwen2.5:14b": 9.0,
    "qwen2.5-coder:14b": 9.0,
    "deepseek-r1:14b": 9.0,
    "gemma3:12b": 8.1,
    "qwen2.5:7b": 4.7,
    "qwen2.5-coder:7b": 4.7,
    "qwen2.5:1.5b": 1.0,
    "nomic-embed-text": 0.28,
}


def estimate_model_size_gb(model_name: str) -> float:
    m = (model_name or "").lower().strip()
    if m in MODEL_SIZE_GB_HINTS:
        return MODEL_SIZE_GB_HINTS[m]
    if "14b" in m:
        return 9.0
    if "12b" in m:
        return 8.1
    if "7b" in m or "8b" in m:
        return 4.7
    if "3b" in m:
        return 2.0
    if "1.5b" in m or "1b" in m:
        return 1.0
    return 4.5


class LatencyCostPredictor:
    """預測異質節點完成時間 T(r,n) = Q+L+X+E 與綜合成本 J(r,n) = T+P+G（含 RLS 線上自校準）"""

    def __init__(self, rls_forgetting: float = 0.92):
        self._rls_lambda = max(0.80, min(0.995, float(rls_forgetting)))
        # 線上實測 TPOT (ms/token) 指數滑動平均，key = (node_id, model)
        self._tpot_ema_ms: Dict[Tuple[str, str], float] = {}
        # 線上實測冷載入開銷 L(r,n) 指數滑動平均，key = (node_id, model)
        self._cold_load_ema_s: Dict[Tuple[str, str], float] = {}
        # RLS 狀態: key -> {"theta": np.ndarray(3,), "P": np.ndarray(3,3), "samples": int}
        self._rls_models: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def update_observed_tpot(self, node_id: str, model: str, observed_tpot_ms: float, alpha: float = 0.25):
        if observed_tpot_ms <= 0 or observed_tpot_ms > 5000:
            return
        key = (node_id, model)
        prev = self._tpot_ema_ms.get(key)
        self._tpot_ema_ms[key] = observed_tpot_ms if prev is None else (1.0 - alpha) * prev + alpha * observed_tpot_ms

    def update_rls_observation(
        self,
        node_id: str,
        model: str,
        est_input_tokens: int,
        est_output_tokens: int,
        actual_exec_secs: float,
        actual_load_secs: Optional[float] = None,
        actual_tpot_ms: Optional[float] = None,
    ) -> Dict[str, Any]:
        """以真實回傳之執行時間、冷載入耗時與 TPOT 執行 RLS 線上回歸自校準"""
        key = (node_id, model)
        if actual_tpot_ms and 0 < actual_tpot_ms < 5000:
            self.update_observed_tpot(node_id, model, actual_tpot_ms)

        if actual_load_secs is not None and 0.15 < actual_load_secs < 120.0:
            prev_l = self._cold_load_ema_s.get(key)
            self._cold_load_ema_s[key] = actual_load_secs if prev_l is None else (0.70 * prev_l + 0.30 * actual_load_secs)

        if actual_exec_secs is None or actual_exec_secs <= 0.05 or actual_exec_secs > 300.0:
            return {"updated": False, "key": f"{node_id}:{model}"}

        # 特徵向量 φ = [1.0, K_in / 100.0, K_out / 100.0] (縮放至 ~O(1) 避免數值病態)
        phi = np.array([1.0, max(1.0, float(est_input_tokens)) / 100.0, max(1.0, float(est_output_tokens)) / 100.0], dtype=np.float64)
        st = self._rls_models.get(key)
        if st is None:
            tpot_s = (self._tpot_ema_ms.get(key) or 35.0) / 1000.0
            theta0 = np.array([0.35, tpot_s * 8.0, tpot_s * 100.0], dtype=np.float64)
            st = {"theta": theta0, "P": np.eye(3, dtype=np.float64) * 2.5, "samples": 0}
            self._rls_models[key] = st

        P = st["P"]
        theta = st["theta"]
        lam = self._rls_lambda
        # 標準 RLS 遞迴更新: K = P φ / (λ + φᵀ P φ)
        P_phi = P @ phi
        denom = lam + float(phi @ P_phi)
        gain = P_phi / max(1e-6, denom)
        pred_y = float(phi @ theta)
        err = max(-20.0, min(20.0, float(actual_exec_secs) - pred_y))
        new_theta = theta + gain * err
        # 保持物理非負約束 (截距與每 token 延遲不可為負)
        new_theta = np.clip(new_theta, [0.05, 0.005, 0.15], [8.0, 5.0, 40.0])
        new_P = (P - np.outer(gain, P_phi)) / lam
        st["theta"] = new_theta
        st["P"] = new_P
        st["samples"] += 1
        return {
            "updated": True,
            "key": f"{node_id}:{model}",
            "samples": st["samples"],
            "pred_before": round(pred_y, 3),
            "actual": round(float(actual_exec_secs), 3),
            "theta": [round(float(x), 4) for x in new_theta],
        }

    def get_calibration_stats(self) -> Dict[str, Any]:
        entries = []
        all_keys = set(self._rls_models.keys()) | set(self._cold_load_ema_s.keys()) | set(self._tpot_ema_ms.keys())
        for nid, mod in sorted(all_keys):
            st = self._rls_models.get((nid, mod))
            entries.append({
                "node_id": nid,
                "model": mod,
                "rls_samples": st["samples"] if st else 0,
                "rls_theta": [round(float(x), 4) for x in st["theta"]] if st else None,
                "cold_load_ema_s": round(self._cold_load_ema_s[(nid, mod)], 3) if (nid, mod) in self._cold_load_ema_s else None,
                "tpot_ema_ms": round(self._tpot_ema_ms[(nid, mod)], 1) if (nid, mod) in self._tpot_ema_ms else None,
            })
        return {
            "rls_forgetting_factor": self._rls_lambda,
            "calibrated_pairs": len(entries),
            "entries": entries,
        }

    def _base_tpot_ms(self, node: Dict[str, Any], model: str) -> float:
        nid = node.get("id", "")
        if (nid, model) in self._tpot_ema_ms:
            return self._tpot_ema_ms[(nid, model)]
        gpu = (node.get("gpu_name") or "").lower()
        sz = estimate_model_size_gb(model)
        if "4070" in gpu or "rtx" in gpu:
            # 實測 RTX 4070: 14B ~23-35ms/tok, 7B ~11ms/tok, 1.5B ~6ms/tok
            return 32.0 if sz >= 8.0 else (11.5 if sz >= 4.0 else 6.0)
        if "volta" in gpu or "xavier" in nid.lower():
            # 實測 Jetson AGX Xavier: 7B ~60ms/tok, 1.5B ~22ms/tok
            return 145.0 if sz >= 8.0 else (60.0 if sz >= 4.0 else 22.0)
        if "cloud" in nid.lower():
            return 22.0
        return float(node.get("tpot_ms") or 160.0)

    def predict(
        self,
        node: Dict[str, Any],
        requested_model: str,
        est_input_tokens: int = 120,
        est_output_tokens: int = 120,
        privacy_level: str = "medium",
        allow_cloud: bool = False,
        enable_queue_cold_model: bool = True,
    ) -> Dict[str, Any]:
        nid = node.get("id", "unknown")
        online = bool(node.get("online", False))
        privacy_zone = node.get("privacy_zone", "lan_trusted")
        is_cloud = (privacy_zone != "lan_trusted")
        hot_models = list(node.get("models_hot") or [])
        cold_models = list(node.get("models_cold") or [])
        all_models = hot_models + cold_models

        # 選擇該節點實際可執行之模型
        effective_model = requested_model
        if all_models and requested_model not in all_models:
            # 優先選同家族最大可用模型（例如電腦離線時 14B 自動降階為 Xavier 7B）
            pref = next((m for m in all_models if m.split(":")[0] == requested_model.split(":")[0]), all_models[0])
            effective_model = pref

        model_sz_gb = estimate_model_size_gb(effective_model)
        vram_tot_mb = int(node.get("vram_total_mb") or 0)
        vram_free_mb = int(node.get("vram_free_mb") or vram_tot_mb)
        is_hot = effective_model in hot_models

        # 1. Q(n): 排隊等待延遲（若電腦正在遊戲禮讓，GPU 佇列需計入禮讓等待時間）
        q_depth = int(node.get("queue_depth") or 0)
        tpot_ms = self._base_tpot_ms(node, effective_model)
        yield_q = 3.8 if node.get("yielding") else 0.0
        q_secs = (q_depth * (0.4 + est_output_tokens * (tpot_ms / 1000.0) * 0.65) + yield_q) if enable_queue_cold_model else 0.0

        # 2. L(r, n): 模型冷載入開銷 (VRAM 已熱駐留則 L = 0；若有實測 EMA 優先採用)
        if not enable_queue_cold_model or is_hot or is_cloud:
            l_secs = 0.0
        elif (nid, effective_model) in self._cold_load_ema_s:
            l_secs = round(self._cold_load_ema_s[(nid, effective_model)], 3)
        else:
            disk_bw = 0.90 if ("4070" in (node.get("gpu_name") or "").lower() or "rtx" in (node.get("gpu_name") or "").lower()) else 0.55
            init_s = 1.2 if disk_bw >= 0.8 else 1.8
            l_secs = round(model_sz_gb / disk_bw + init_s, 3)

        # 3. X(r, n): 網路傳輸延遲 (LAN vs WAN)
        payload_kb = max(1.0, (est_input_tokens * 4.0) / 1024.0)
        if is_cloud:
            x_secs = 0.28 + payload_kb / 1200.0
        else:
            x_secs = 0.012 + payload_kb / 80000.0

        # 4. E(r, n): 實際執行推論時間（累計 >= 3 筆實測時啟用 RLS 線上自校準預測）
        rls_st = self._rls_models.get((nid, effective_model))
        rls_used = False
        if rls_st and rls_st["samples"] >= 3:
            phi = np.array([1.0, max(1.0, float(est_input_tokens)) / 100.0, max(1.0, float(est_output_tokens)) / 100.0], dtype=np.float64)
            e_secs = max(0.15, float(phi @ rls_st["theta"]))
            rls_used = True
        else:
            ttft_base = 0.25 if ("4070" in (node.get("gpu_name") or "").lower() or is_cloud) else 0.65
            ttft_prefill = est_input_tokens * (tpot_ms / 1000.0) * 0.08
            e_secs = ttft_base + ttft_prefill + est_output_tokens * (tpot_ms / 1000.0)

        total_t = q_secs + l_secs + x_secs + e_secs

        # 5. P(r, n): 隱私策略懲罰 (違反資料落地直接設為 +inf)
        if is_cloud:
            if (not allow_cloud) or privacy_level in ("high", "secret"):
                p_cost = math.inf
            else:
                p_cost = 1.8
        else:
            p_cost = 0.0

        # 6. G(r, n): 資源／過熱／顯存壓力／遊戲禮讓懲罰
        g_cost = 0.0
        if node.get("yielding"):
            g_cost += 12.0
        temp_c = float(node.get("temp_c") or 45.0)
        if temp_c > 70.0:
            g_cost += (temp_c - 70.0) * 0.45
        if vram_tot_mb > 0 and (not is_hot):
            need_mb = model_sz_gb * 1024 * 0.92
            vram_fit = (vram_tot_mb >= need_mb)
            if vram_free_mb < need_mb:
                g_cost += 1.5
        else:
            vram_fit = True if (is_hot or is_cloud or vram_tot_mb == 0) else False

        # 若降階模型（例如需要 14B 但該節點只有 7B），納入輕微品質折損成本
        if effective_model != requested_model:
            g_cost += 0.9

        total_j = math.inf if (math.isinf(p_cost) or not online) else (total_t + p_cost + g_cost)

        return {
            "node_id": nid,
            "node_name": node.get("name", nid),
            "online": online,
            "effective_model": effective_model,
            "is_hot": is_hot,
            "vram_fit": vram_fit,
            "rls_calibrated": rls_used,
            "Q_secs": round(q_secs, 3),
            "L_secs": round(l_secs, 3),
            "X_secs": round(x_secs, 3),
            "E_secs": round(e_secs, 3),
            "T_pred_secs": round(total_t, 3),
            "P_privacy": "INF" if math.isinf(p_cost) else round(p_cost, 3),
            "P_forbidden": math.isinf(p_cost),
            "G_resource": round(g_cost, 3),
            "J_cost": "INF" if math.isinf(total_j) else round(total_j, 3),
            "J_numeric": total_j,
            "tpot_ms": round(tpot_ms, 1),
        }
