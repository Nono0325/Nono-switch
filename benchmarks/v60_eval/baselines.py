# ==============================================================================
#  Rack Master v6.0 - 評估對比基準 (Baselines: LAS, Static, Uniform LDP, Selective LDP)
#  對應 肆、評估計畫與驗證指標
# ==============================================================================

import math
import random
from typing import Dict, Any, List


class LASSchedulerBaseline:
    """同質均值槽基準 (Homogeneous Mean Slot — 基於 LAS 最小已服務量排程)"""

    def __init__(self):
        self.attained_service: Dict[str, float] = {}

    def select_node(self, capabilities: List[Dict[str, Any]], allow_cloud: bool = False, privacy_level: str = "medium") -> Dict[str, Any]:
        eligible = [
            n for n in capabilities
            if n.get("online") and (n.get("privacy_zone") == "lan_trusted" or (allow_cloud and privacy_level == "low"))
        ]
        if not eligible:
            return capabilities[0]
        # LAS 假設所有節點同質均值處理速度，選擇累積服務量最低者 (忽略冷載入與異質算力差)
        chosen = min(eligible, key=lambda n: self.attained_service.get(n["id"], 0.0) + float(n.get("queue_depth", 0)) * 2.0)
        self.attained_service[chosen["id"]] = self.attained_service.get(chosen["id"], 0.0) + 1.0
        return chosen


class StaticPriorityBaseline:
    """靜態優先權基準 (v5.1 固定 RTX4070 優先、不評估排隊與冷載入)"""

    def select_node(self, capabilities: List[Dict[str, Any]], allow_cloud: bool = False, privacy_level: str = "medium") -> Dict[str, Any]:
        eligible = [
            n for n in capabilities
            if n.get("online") and (n.get("privacy_zone") == "lan_trusted" or (allow_cloud and privacy_level == "low"))
        ]
        if not eligible:
            return capabilities[0]
        for pref in ("pc_rtx4070", "jetson_agx"):
            hit = next((n for n in eligible if n["id"] == pref), None)
            if hit:
                return hit
        return eligible[0]


def evaluate_uniform_ldp(prompt: str, entities: List[Dict[str, Any]], epsilon: float, rng: random.Random) -> Dict[str, Any]:
    """傳統一致性加噪 (Uniform LDP)：對所有字元／詞彙均勻擾動，高隱私時嚴重破壞語義效用"""
    words = prompt.split()
    if not words:
        return {"leakage_pct": 0.0, "utility_score": 50.0}
    # 在 Uniform LDP 下，每個詞被隨機雜訊替換的機率 p_noise = 1 / (1 + exp(eps / 3))
    p_noise = 1.0 / (1.0 + math.exp(max(0.1, epsilon) / 3.0))
    noisy_words = [("[NOISE]" if rng.random() < p_noise else w) for w in words]
    scrubbed = " ".join(noisy_words)
    leaked = [e["value"] for e in entities if len(e["value"]) >= 3 and e["value"] in scrubbed]
    leak_pct = (len(leaked) / len(entities) * 100.0) if entities else 0.0
    # 語義保留率隨均勻雜訊比例快速下降
    kept_ratio = sum(1 for w in noisy_words if w != "[NOISE]") / max(1, len(noisy_words))
    utility = round(max(18.0, min(95.0, 28.0 + kept_ratio * 62.0)), 2)
    return {"leakage_pct": round(leak_pct, 2), "utility_score": utility}


def evaluate_selective_ldp(prompt: str, entities: List[Dict[str, Any]], epsilon: float, rng: random.Random) -> Dict[str, Any]:
    """選擇性差分隱私 (Selective LDP)：僅遮蔽部分實體且無語義草圖重建，低預算下效用與完整性受限"""
    p_mask = min(0.96, 1.0 / (1.0 + math.exp(-2.2 + 0.25 * epsilon)))
    scrubbed = prompt
    masked_cnt = 0
    for e in entities:
        if rng.random() < max(0.75, p_mask):
            scrubbed = scrubbed.replace(e["value"], "[MASK]")
            masked_cnt += 1
    leaked = [e["value"] for e in entities if len(e["value"]) >= 3 and e["value"] in scrubbed]
    leak_pct = (len(leaked) / len(entities) * 100.0) if entities else 0.0
    # 無語義代稱與本地重建，模型因缺失實體關係導致效用落在 ~68~76 分
    utility = round(62.0 + min(16.0, epsilon * 2.4) - (masked_cnt * 1.2), 2)
    return {"leakage_pct": round(leak_pct, 2), "utility_score": max(45.0, min(82.0, utility))}
