# ==============================================================================
#  Rack Master v6.0 - 軟體閘門三模式路由器 (Soft Gating Router)
#  對應 目標三 / 3.3：
#    - 捨棄傳統二元決策，以輕量特徵向量輸出三模式機率分佈：
#        (1) edge_only         : 完全本地邊緣推論
#        (2) cloud_edge_hybrid : 雙層 LDP 雲端語義草圖 ＋ 本地邊緣重建
#        (3) cloud_direct      : 直接雲端推論 (僅限公開低敏感且明確授權)
#    - 與 ConsentLedger 深度連動：未授權或斷網時進行硬約束投影 (Fail-Closed)。
# ==============================================================================

import math
from typing import Dict, Any, List, Optional

COMPLEX_KEYWORDS = (
    "架構", "演算法", "重構", "分析", "論文", "報告", "比較", "策略", "計畫書",
    "推導", "證明", "最佳化", "benchmark", "architecture", "algorithm", "refactor", "design",
)


class SoftGateRouter:
    """輕量級多特徵軟體閘門分類器（延遲 < 2ms，可原生運行於 Raspberry Pi 4）"""

    def __init__(self, consent_ledger, ldp_engine, temperature: float = 0.85):
        self.consent = consent_ledger
        self.ldp = ldp_engine
        self.temperature = max(0.2, float(temperature))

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

        # 4. 計算三模式 Logits 並經溫度縮放 Softmax 產生連續機率分佈
        z_edge = 1.6 * privacy_score + 1.4 * local_cap - 1.1 * complexity_score + (0.6 if deadline_secs <= 4.0 else 0.0)
        z_hybrid = 1.7 * complexity_score + 0.9 * (1.0 if privacy_level in ("medium", "high") else 0.2) - 0.5 * local_cap
        z_cloud = 1.5 * complexity_score + 1.3 * (1.0 - privacy_score) - 2.5 * privacy_score - 0.6 * local_cap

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
