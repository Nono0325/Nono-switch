# ==============================================================================
#  Rack Master v6.0 - 四因子完成時間預測器與成本函數 (LatencyPredictor)
#  對應 3.2：
#    T(r, n) = Q(n) + L(r, n) + X(r, n) + E(r, n)
#    J(r, n) = T(r, n) + P(r, n) + G(r, n)
#  動態結合即時佇列、VRAM 熱/冷載入狀態、網路 RTT 與各節點實測 TPOT 指數滑動平均
# ==============================================================================

import math
from typing import Dict, Any, Tuple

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
    """預測異質節點完成時間 T(r,n) = Q+L+X+E 與綜合成本 J(r,n) = T+P+G"""

    def __init__(self):
        # 線上實測 TPOT (ms/token) 指數滑動平均，key = (node_id, model)
        self._tpot_ema_ms: Dict[Tuple[str, str], float] = {}

    def update_observed_tpot(self, node_id: str, model: str, observed_tpot_ms: float, alpha: float = 0.25):
        if observed_tpot_ms <= 0 or observed_tpot_ms > 5000:
            return
        key = (node_id, model)
        prev = self._tpot_ema_ms.get(key)
        self._tpot_ema_ms[key] = observed_tpot_ms if prev is None else (1.0 - alpha) * prev + alpha * observed_tpot_ms

    def _base_tpot_ms(self, node: Dict[str, Any], model: str) -> float:
        nid = node.get("id", "")
        if (nid, model) in self._tpot_ema_ms:
            return self._tpot_ema_ms[(nid, model)]
        gpu = (node.get("gpu_name") or "").lower()
        sz = estimate_model_size_gb(model)
        if "4070" in gpu or "rtx" in gpu:
            # 實測 RTX 4070: 14B ~35-38ms/tok, 7B ~11ms/tok, 1.5B ~6ms/tok
            return 37.0 if sz >= 8.0 else (11.5 if sz >= 4.0 else 6.0)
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

        # 1. Q(n): 排隊等待延遲
        q_depth = int(node.get("queue_depth") or 0)
        tpot_ms = self._base_tpot_ms(node, effective_model)
        q_secs = (q_depth * (0.4 + est_output_tokens * (tpot_ms / 1000.0) * 0.65)) if enable_queue_cold_model else 0.0

        # 2. L(r, n): 模型冷載入開銷 (VRAM 已熱駐留則 L = 0)
        if not enable_queue_cold_model or is_hot or is_cloud:
            l_secs = 0.0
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

        # 4. E(r, n): 實際執行推論時間 (TTFT_base + K_out * TPOT)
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
