# ==============================================================================
#  Rack Master v6.1 - 線上自適應軟體閘門三模式路由器 (Adaptive Soft Gating Router)
#  對應 目標三 / 3.3 + v6.1 改進四：
#    - 捨棄傳統二元決策，以輕量特徵向量輸出三模式機率分佈：
#        (1) edge_only         : 完全本地邊緣推論
#        (2) cloud_edge_hybrid : 雙層 LDP 雲端語義草圖 ＋ 本地邊緣重建
#        (3) cloud_direct      : 直接雲端推論 (僅限公開低敏感且明確授權)
#    - 線上 Contextual Bandit / Logistic 回饋更新：僅於取得 Training Plane Consent 時
#      根據使用者 👍 / 👎 / 🐢（太慢）回饋自動微調權重與溫度 τ，並持久化保存。
# ==============================================================================

import os
import json
import math
import time
from typing import Dict, Any, List, Optional

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
SOFT_GATE_STATE_PATH = os.path.join(DATA_DIR, "soft_gate_weights.json")

COMPLEX_KEYWORDS = (
    "架構", "演算法", "重構", "分析", "論文", "報告", "比較", "策略", "計畫書",
    "推導", "證明", "最佳化", "benchmark", "architecture", "algorithm", "refactor", "design",
)

DEFAULT_GATE_WEIGHTS = {
    "edge_bias": 0.0,
    "edge_priv": 1.6,
    "edge_cap": 1.4,
    "edge_comp": -1.1,
    "hybrid_bias": 0.0,
    "hybrid_comp": 1.7,
    "hybrid_priv_mid": 0.9,
    "hybrid_cap": -0.5,
    "cloud_bias": 0.0,
    "cloud_comp": 1.5,
    "cloud_open": 1.3,
    "cloud_priv_pen": -2.5,
    "cloud_cap": -0.6,
}


class SoftGateRouter:
    """輕量級線上自適應軟體閘門分類器（延遲 < 2ms，可原生運行於 Raspberry Pi 4）"""

    def __init__(self, consent_ledger, ldp_engine, temperature: float = 0.85, state_path: Optional[str] = None):
        self.consent = consent_ledger
        self.ldp = ldp_engine
        self.temperature = max(0.3, min(1.8, float(temperature)))
        self.state_path = state_path or SOFT_GATE_STATE_PATH
        self.weights: Dict[str, float] = dict(DEFAULT_GATE_WEIGHTS)
        self.feedback_stats = {"good": 0, "too_slow": 0, "bad_quality": 0, "updates_applied": 0, "last_updated": None}
        self._load_state()

    def _load_state(self):
        if self.state_path and os.path.isfile(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d.get("weights"), dict):
                    for k, v in d["weights"].items():
                        if k in self.weights:
                            self.weights[k] = float(v)
                if "temperature" in d:
                    self.temperature = max(0.3, min(1.8, float(d["temperature"])))
                if isinstance(d.get("feedback_stats"), dict):
                    self.feedback_stats.update(d["feedback_stats"])
            except Exception:
                pass

    def _save_state(self):
        if not self.state_path:
            return
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump({
                "temperature": round(self.temperature, 3),
                "weights": {k: round(v, 4) for k, v in self.weights.items()},
                "feedback_stats": self.feedback_stats,
            }, f, ensure_ascii=False, indent=2)

    def get_adaptive_state(self) -> Dict[str, Any]:
        return {
            "temperature": round(self.temperature, 3),
            "weights": {k: round(v, 4) for k, v in self.weights.items()},
            "feedback_stats": dict(self.feedback_stats),
        }

    def record_user_feedback(
        self,
        selected_mode: str,
        rating: str,
        features: Optional[Dict[str, Any]] = None,
        consent_allowed: bool = False,
    ) -> Dict[str, Any]:
        """依據使用者滿意度回饋 (good / too_slow / bad_quality) 線上微調軟閘門權重與溫度 τ"""
        r = (rating or "").strip().lower()
        if r not in ("good", "too_slow", "bad_quality"):
            return {"ok": False, "detail": "rating must be good | too_slow | bad_quality"}

        self.feedback_stats[r] = int(self.feedback_stats.get(r, 0)) + 1
        if not consent_allowed:
            return {
                "ok": True,
                "applied_to_weights": False,
                "reason": "training_plane_consent_disabled",
                "state": self.get_adaptive_state(),
            }

        lr = 0.08
        comp = float((features or {}).get("complexity_score") or 0.5)
        cap = float((features or {}).get("local_capacity_score") or 0.6)

        if r == "good":
            # 強化當前選擇模式的自信度（略降溫度 τ）
            if selected_mode == "edge_only":
                self.weights["edge_bias"] += lr * 0.4
            elif selected_mode == "cloud_edge_hybrid":
                self.weights["hybrid_bias"] += lr * 0.4
            elif selected_mode == "cloud_direct":
                self.weights["cloud_bias"] += lr * 0.4
            self.temperature = max(0.45, self.temperature - 0.015)
        elif r == "too_slow":
            # 若回報太慢：降低慢路徑權重並提升低延遲本地邊緣權重
            if selected_mode == "cloud_edge_hybrid":
                self.weights["hybrid_bias"] -= lr * 0.8
                self.weights["edge_bias"] += lr * 0.6
            elif selected_mode == "edge_only":
                self.weights["edge_cap"] += lr * 0.5 * cap
                self.weights["edge_comp"] -= lr * 0.3 * comp
            self.temperature = min(1.35, self.temperature + 0.025)
        elif r == "bad_quality":
            # 若回報品質不足：複雜任務更傾向升級為雲邊語義草圖協同
            if selected_mode == "edge_only":
                self.weights["edge_comp"] -= lr * 0.7 * max(0.3, comp)
                self.weights["hybrid_comp"] += lr * 0.7 * max(0.3, comp)
                self.weights["hybrid_bias"] += lr * 0.4
            self.temperature = min(1.35, self.temperature + 0.02)

        # 安全範圍裁剪防止權重漂移
        for k in ("edge_bias", "hybrid_bias", "cloud_bias"):
            self.weights[k] = max(-1.2, min(1.2, self.weights[k]))
        self.weights["edge_comp"] = max(-2.4, min(-0.2, self.weights["edge_comp"]))
        self.weights["hybrid_comp"] = max(0.6, min(3.0, self.weights["hybrid_comp"]))
        self.weights["edge_cap"] = max(0.5, min(2.6, self.weights["edge_cap"]))

        self.feedback_stats["updates_applied"] = int(self.feedback_stats.get("updates_applied", 0)) + 1
        self.feedback_stats["last_updated"] = round(time.time(), 1)
        self._save_state()
        return {
            "ok": True,
            "applied_to_weights": True,
            "state": self.get_adaptive_state(),
        }

    def evaluate(
        self,
        prompt: str,
        deadline_secs: float = 10.0,
        local_has_14b: bool = False,
        local_queue_depth: int = 0,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        text = (prompt or "").strip()
        entities = self.ldp.detect_entities(text)
        has_secret = any(e["hard_redact"] for e in entities)
        ent_cnt = len(entities)

        # 1. 敏感度分數 s_priv ∈ [0, 1]
        if has_secret:
            privacy_score = 0.98
            privacy_level = "secret"
        elif ent_cnt >= 3:
            privacy_score = 0.85
            privacy_level = "high"
        elif ent_cnt >= 1:
            privacy_score = 0.58
            privacy_level = "medium"
        else:
            privacy_score = 0.10
            privacy_level = "low"

        # 2. 任務複雜度分數 s_comp ∈ [0, 1]
        tok_est = max(1, len(text) // 2) + sum(len(str(m.get("content", ""))) // 2 for m in (history or [])[-4:])
        kw_hits = sum(1 for kw in COMPLEX_KEYWORDS if kw in text.lower())
        complexity_score = min(1.0, (tok_est / 450.0) * 0.6 + min(1.0, kw_hits / 3.0) * 0.4)

        # 3. 本地算力充裕度 s_cap ∈ [0, 1]
        local_cap = (0.85 if local_has_14b else 0.45) - min(0.4, local_queue_depth * 0.15)
        local_cap = max(0.05, min(1.0, local_cap))

        # 4. 使用可學習權重計算三模式 Logits 並經溫度縮放 Softmax 產生連續機率分佈
        w = self.weights
        z_edge = (
            w["edge_bias"]
            + w["edge_priv"] * privacy_score
            + w["edge_cap"] * local_cap
            + w["edge_comp"] * complexity_score
            + (0.6 if deadline_secs <= 4.0 else 0.0)
        )
        z_hybrid = (
            w["hybrid_bias"]
            + w["hybrid_comp"] * complexity_score
            + w["hybrid_priv_mid"] * (1.0 if privacy_level in ("medium", "high") else 0.2)
            + w["hybrid_cap"] * local_cap
        )
        z_cloud = (
            w["cloud_bias"]
            + w["cloud_comp"] * complexity_score
            + w["cloud_open"] * (1.0 - privacy_score)
            + w["cloud_priv_pen"] * privacy_score
            + w["cloud_cap"] * local_cap
        )

        raw_logits = {"edge_only": z_edge, "cloud_edge_hybrid": z_hybrid, "cloud_direct": z_cloud}
        mx = max(raw_logits.values())
        exps = {k: math.exp((v - mx) / self.temperature) for k, v in raw_logits.items()}
        s_exp = sum(exps.values())
        raw_probs = {k: round(v / s_exp, 4) for k, v in exps.items()}

        # 5. 依據 ConsentLedger 與 Fail-Closed 進行合法投影
        pol = self.consent.get_policy(include_secret=False)
        wan_ok = not pol.get("simulate_wan_outage", False)

        eff_weights = dict(raw_probs)
        if not wan_ok:
            eff_weights["cloud_edge_hybrid"] = 0.0
            eff_weights["cloud_direct"] = 0.0
        else:
            if not pol.get("allow_cloud_hybrid_sketch"):
                eff_weights["cloud_edge_hybrid"] = 0.0
            if (not pol.get("allow_cloud_direct")) or privacy_level in ("high", "secret"):
                eff_weights["cloud_direct"] = 0.0

        tot_eff = sum(eff_weights.values())
        if tot_eff <= 0:
            effective_probs = {"edge_only": 1.0, "cloud_edge_hybrid": 0.0, "cloud_direct": 0.0}
        else:
            effective_probs = {k: round(v / tot_eff, 4) for k, v in eff_weights.items()}

        selected_mode = max(effective_probs.items(), key=lambda kv: kv[1])[0]
        egress_auth = self.consent.authorize_egress(selected_mode, privacy_level=privacy_level)
        final_mode = egress_auth["effective_mode"]

        return {
            "selected_mode": final_mode,
            "raw_preferred_mode": max(raw_probs.items(), key=lambda kv: kv[1])[0],
            "raw_probabilities": raw_probs,
            "effective_probabilities": effective_probs,
            "temperature": round(self.temperature, 3),
            "features": {
                "privacy_score": round(privacy_score, 3),
                "privacy_level": privacy_level,
                "entities_count": ent_cnt,
                "has_secret": has_secret,
                "complexity_score": round(complexity_score, 3),
                "local_capacity_score": round(local_cap, 3),
                "est_input_tokens": tok_est,
                "deadline_secs": deadline_secs,
            },
            "consent_gate": egress_auth,
        }
