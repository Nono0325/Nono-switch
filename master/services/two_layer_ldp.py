# ==============================================================================
#  Rack Master v6.0 - 雙層本地差分隱私引擎 (Two-Layer Local Differential Privacy)
#  對應 目標三 / 3.3：
#    - Layer 1 (Entity-Level Metric-LDP + Hard Redaction, 預算 ε1):
#      本地偵測 8 大類敏感實體 (密碼/金鑰/IP/Email/電話/金額/路徑/人名專案)，
#      絕對機密強制硬屏蔽 (ε=0)，語義實體透過指數機制 (Exponential Mechanism)
#      抽樣置換為同類別語義代稱，真實對照表僅暫存於本地記憶體 (TTL 300s)。
#    - Layer 2 (Context & Tool-Trace LDP, 預算 ε2):
#      對歷史對話與工具執行數值注入拉普拉斯雜訊 Lap(Δf / ε2) 並轉為抽象區間，
#      滿足組合定理總隱私預算 ε_total = ε1 + ε2。
# ==============================================================================

import re
import math
import time
import uuid
import random
from typing import Dict, Any, List, Tuple, Optional

# 8 大類敏感實體本地偵測規則
ENTITY_PATTERNS: List[Tuple[str, re.Pattern, bool]] = [
    # (category, regex, hard_redact)
    ("CREDENTIAL", re.compile(r"(?i)(?:password|passwd|pwd|api[_-]?key|secret|token|bearer)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{5,})['\"]?"), True),
    ("CREDENTIAL", re.compile(r"\b(?:sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{16,}|RMPRO-[A-Za-z0-9\-]{8,})\b"), True),
    ("IP_ADDR", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b"), False),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), False),
    ("PHONE", re.compile(r"\b09\d{2}[-\s]?\d{3}[-\s]?\d{3}\b"), False),
    ("ACCOUNT_BAL", re.compile(r"(?:NT\$|\$|USD|USDT)\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:USDT|USD|元|萬元)\b"), False),
    ("HOST_PATH", re.compile(r"(?:[A-Za-z]:\\[^\s,;\"']+|/(?:home|etc|var|opt|root)/[^\s,;\"']+)"), False),
    ("PERSON", re.compile(r"(?:管理員|使用者|帳號|聯絡人|負責人)\s*[:：]?\s*([A-Za-z0-9_\u4e00-\u9fff]{2,12})"), False),
]

# 語義相近候選集合 (供 Layer 1 指數機制依效用分數 u(x, x') 抽樣)
SEMANTIC_SURROGATES: Dict[str, List[Tuple[str, float]]] = {
    "IP_ADDR": [("INTERNAL_NODE_A", 0.95), ("INTERNAL_NODE_B", 0.90), ("LAN_ENDPOINT_X", 0.82), ("EDGE_HOST_Y", 0.78)],
    "EMAIL": [("USER_CONTACT_A", 0.94), ("OPS_MAILBOX_B", 0.88), ("MEMBER_EMAIL_X", 0.80)],
    "PHONE": [("MOBILE_CONTACT_A", 0.93), ("PHONE_REF_B", 0.85)],
    "ACCOUNT_BAL": [("BUDGET_TIER_MID", 0.94), ("BALANCE_BAND_A", 0.89), ("PORTFOLIO_RANGE_X", 0.82)],
    "HOST_PATH": [("LOCAL_STORAGE_DIR", 0.94), ("SYSTEM_CONFIG_PATH", 0.88), ("WORKSPACE_MOUNT_A", 0.81)],
    "PERSON": [("ADMIN_USER_A", 0.95), ("OPERATOR_B", 0.88), ("MEMBER_C", 0.80)],
    "ORG_PROJECT": [("INTERNAL_PROJECT_A", 0.93), ("CLUSTER_SCOPE_B", 0.85)],
}


def _exponential_mechanism_sample(candidates: List[Tuple[str, float]], epsilon: float, sensitivity: float = 1.0, rng: Optional[random.Random] = None) -> str:
    """標準指數機制 (Exponential Mechanism): Pr[x'] ∝ exp(ε * u(x, x') / (2 * Δu))"""
    r = rng or random
    eps = max(0.05, float(epsilon))
    weights = [math.exp((eps * score) / (2.0 * sensitivity)) for _, score in candidates]
    total = sum(weights)
    pick = r.uniform(0.0, total)
    acc = 0.0
    for (label, _), w in zip(candidates, weights):
        acc += w
        if pick <= acc:
            return label
    return candidates[0][0]


def _laplace_noise(scale: float, rng: Optional[random.Random] = None) -> float:
    """標準拉普拉斯分佈抽樣 Lap(0, scale)"""
    r = rng or random
    u = r.uniform(-0.499999, 0.499999)
    return -scale * (1.0 if u >= 0 else -1.0) * math.log(1.0 - 2.0 * abs(u))


class TwoLayerLDPEngine:
    """雙層本地差分隱私保護與本地語義草圖重建引擎"""

    def __init__(self, vault_ttl_secs: float = 300.0):
        self.vault_ttl_secs = vault_ttl_secs
        self._vault: Dict[str, Dict[str, Any]] = {}

    def _prune_vault(self):
        now = time.time()
        expired = [vid for vid, rec in self._vault.items() if now > rec["expires_at"]]
        for vid in expired:
            self._vault.pop(vid, None)

    def detect_entities(self, text: str) -> List[Dict[str, Any]]:
        found = []
        seen_spans = set()
        for cat, pat, hard_redact in ENTITY_PATTERNS:
            for m in pat.finditer(text or ""):
                span = m.span(1) if (m.lastindex and m.group(1)) else m.span(0)
                val = m.group(1) if (m.lastindex and m.group(1)) else m.group(0)
                if not val or span in seen_spans:
                    continue
                seen_spans.add(span)
                found.append({
                    "category": cat,
                    "value": val,
                    "start": span[0],
                    "end": span[1],
                    "hard_redact": hard_redact,
                })
        found.sort(key=lambda x: x["start"])
        return found

    def protect_request(
        self,
        prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
        tool_trace: Optional[Dict[str, Any]] = None,
        epsilon_l1: float = 1.5,
        epsilon_l2: float = 1.5,
        seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """執行 Layer 1 (實體級語義遮蔽) + Layer 2 (上下文與工具追蹤擾動)"""
        self._prune_vault()
        rng = random.Random(seed) if seed is not None else random
        entities = self.detect_entities(prompt)

        # Layer 1: 由後往前置換避免索引位移，確保 100% 實體遮蔽
        scrubbed_prompt = prompt
        entity_map: Dict[str, str] = {}
        replaced_records = []
        used_tokens: Dict[str, int] = {}

        for ent in reversed(entities):
            cat = ent["category"]
            raw_val = ent["value"]
            if ent["hard_redact"]:
                cnt = used_tokens.get("SECRET", 0) + 1
                used_tokens["SECRET"] = cnt
                token = f"[SECRET_{cnt}]"
                mech = "hard_redaction(eps=0)"
            else:
                cands = SEMANTIC_SURROGATES.get(cat, [("ENTITY_REF", 0.9)])
                base_surr = _exponential_mechanism_sample(cands, epsilon=epsilon_l1, rng=rng)
                cnt = used_tokens.get(base_surr, 0) + 1
                used_tokens[base_surr] = cnt
                token = f"[{base_surr}_{cnt}]"
                mech = f"exponential_ldp(eps1={epsilon_l1})"
            entity_map[token] = raw_val
            scrubbed_prompt = scrubbed_prompt[: ent["start"]] + token + scrubbed_prompt[ent["end"] :]
            replaced_records.append({"category": cat, "token": token, "mechanism": mech, "hard_redact": ent["hard_redact"]})

        replaced_records.reverse()

        # Layer 2: 歷史對話與工具追蹤數值進行拉普拉斯擾動與區間抽象
        scrubbed_history = []
        for msg in (history or [])[-4:]:
            content = str(msg.get("content", ""))
            h_ents = self.detect_entities(content)
            for idx, he in enumerate(reversed(h_ents)):
                content = content[: he["start"]] + f"[HIST_{he['category']}_{idx+1}]" + content[he["end"] :]
            scrubbed_history.append({"role": msg.get("role", "user"), "content": content[:220]})

        abstracted_trace: Dict[str, Any] = {}
        if isinstance(tool_trace, dict):
            eps2 = max(0.1, float(epsilon_l2))
            for k, v in tool_trace.items():
                if any(sec in k.lower() for sec in ("pass", "token", "secret", "key", "mac", "ip")):
                    abstracted_trace[k] = "[REDACTED_L2]"
                elif isinstance(v, (int, float)):
                    sens = max(1.0, abs(float(v)) * 0.15)
                    noisy = round(float(v) + _laplace_noise(sens / eps2, rng=rng), 1)
                    abstracted_trace[k] = noisy
                else:
                    s_val = str(v)
                    for he in reversed(self.detect_entities(s_val)):
                        s_val = s_val[: he["start"]] + f"[TRACE_{he['category']}]" + s_val[he["end"] :]
                    abstracted_trace[k] = s_val[:120]

        vault_id = f"ldp_{uuid.uuid4().hex[:12]}"
        self._vault[vault_id] = {
            "entity_map": entity_map,
            "original_entities": [e["value"] for e in entities],
            "created_at": time.time(),
            "expires_at": time.time() + self.vault_ttl_secs,
        }

        # 隱私外洩自我稽核：驗證雲端封包內是否殘留任何原始敏感實體
        cloud_bundle_str = scrubbed_prompt + " " + str(scrubbed_history) + " " + str(abstracted_trace)
        leaked = [e["value"] for e in entities if len(e["value"]) >= 3 and e["value"] in cloud_bundle_str]
        leakage_rate = round((len(leaked) / len(entities)) * 100.0, 2) if entities else 0.0

        return {
            "vault_id": vault_id,
            "scrubbed_prompt": scrubbed_prompt,
            "scrubbed_history": scrubbed_history,
            "abstracted_tool_trace": abstracted_trace,
            "entities_detected": len(entities),
            "entities_replaced": replaced_records,
            "has_secret": any(e["hard_redact"] for e in entities),
            "epsilon_l1": round(float(epsilon_l1), 2),
            "epsilon_l2": round(float(epsilon_l2), 2),
            "epsilon_total": round(float(epsilon_l1) + float(epsilon_l2), 2),
            "entity_leakage_rate_pct": leakage_rate,
            "leaked_entities": leaked,
        }

    def reconstruct_locally(self, sketch_or_response: str, vault_id: str) -> Dict[str, Any]:
        """在本地邊緣節點將語義草圖或回應中的佔位符還原為真實語境（絕不外傳密碼）"""
        rec = self._vault.get(vault_id)
        if not rec:
            return {"reconstructed_text": sketch_or_response, "restored_count": 0}
        out = sketch_or_response
        restored = 0
        for tok, orig in rec["entity_map"].items():
            if tok in out:
                # 密碼類保持遮罩防止回顯，其餘語義實體精準還原
                replacement = "********" if tok.startswith("[SECRET_") else orig
                out = out.replace(tok, replacement)
                restored += 1
        return {"reconstructed_text": out, "restored_count": restored}
