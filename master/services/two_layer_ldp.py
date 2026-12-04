# ==============================================================================
#  Rack Master v6.1 - 雙層本地差分隱私引擎 (Two-Layer LDP + Hybrid NER + Custom Glossary)
#  對應 目標三 / 3.3 + v6.1 改進三：
#    - Layer 1 (Entity-Level Metric-LDP + Hard Redaction, 預算 ε1):
#      1. 自訂機密詞庫 (Custom Privacy Glossary) 強制保護
#      2. 本地 <1ms Regex 偵測 10 大類實體 (密碼/金鑰/身分證/IP/Email/電話/金額/路徑/人名/機構專案)
#      3. 選配本地 1.5B 輕量 NER 補捉自然口語人名與專案代號
#      絕對機密強制硬屏蔽 (ε=0)，語義實體透過指數機制 (Exponential Mechanism) 抽樣置換。
#    - Layer 2 (Context & Tool-Trace LDP, 預算 ε2):
#      對歷史對話與工具執行數值注入拉普拉斯雜訊 Lap(Δf / ε2) 並轉為抽象區間。
# ==============================================================================

import os
import re
import json
import math
import time
import uuid
import random
from typing import Dict, Any, List, Tuple, Optional

import httpx

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
GLOSSARY_PATH = os.path.join(DATA_DIR, "privacy_glossary.json")

# 10 大類敏感實體本地偵測規則
ENTITY_PATTERNS: List[Tuple[str, re.Pattern, bool]] = [
    # (category, regex, hard_redact)
    ("CREDENTIAL", re.compile(r"(?i)(?:password|passwd|pwd|api[_-]?key|secret|token|bearer)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{5,})['\"]?"), True),
    ("CREDENTIAL", re.compile(r"\b(?:sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{16,}|RMPRO-[A-Za-z0-9\-]{8,})\b"), True),
    ("NATIONAL_ID", re.compile(r"\b[A-Z][1289]\d{8}\b"), True),
    ("IP_ADDR", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b"), False),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), False),
    ("PHONE", re.compile(r"\b09\d{2}[-\s]?\d{3}[-\s]?\d{3}\b"), False),
    ("ACCOUNT_BAL", re.compile(r"(?:NT\$|\$|USD|USDT)\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:USDT|USD|元|萬元)\b"), False),
    ("HOST_PATH", re.compile(r"(?:[A-Za-z]:\\[^\s,;\"']+|/(?:home|etc|var|opt|root)/[^\s,;\"']+)"), False),
    ("PERSON", re.compile(r"(?:管理員|使用者|帳號|聯絡人|負責人|客戶)\s*[:：]?\s*([A-Za-z0-9_\u4e00-\u9fff]{2,12})"), False),
    ("ORG_PROJECT", re.compile(r"([\u4e00-\u9fffA-Za-z0-9]{2,10}(?:科技|公司|銀行|醫院|實驗室|專案))"), False),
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
    "CUSTOM_SECRET": [("PROTECTED_TERM_A", 0.95), ("CONFIDENTIAL_REF_B", 0.88)],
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
    """雙層本地差分隱私保護、自訂機密詞庫與本地 1.5B Hybrid NER 引擎"""

    def __init__(self, vault_ttl_secs: float = 300.0, glossary_path: Optional[str] = None):
        self.vault_ttl_secs = vault_ttl_secs
        self._vault: Dict[str, Dict[str, Any]] = {}
        self.glossary_path = glossary_path or GLOSSARY_PATH
        self._glossary: List[Dict[str, Any]] = []
        self._load_glossary()

    def _load_glossary(self):
        if self.glossary_path and os.path.isfile(self.glossary_path):
            try:
                with open(self.glossary_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    self._glossary = [x for x in data if isinstance(x, dict) and x.get("term")]
            except Exception:
                self._glossary = []

    def _save_glossary(self):
        if not self.glossary_path:
            return
        os.makedirs(os.path.dirname(self.glossary_path), exist_ok=True)
        with open(self.glossary_path, "w", encoding="utf-8") as f:
            json.dump(self._glossary, f, ensure_ascii=False, indent=2)

    def get_glossary(self) -> List[Dict[str, Any]]:
        return list(self._glossary)

    def add_glossary_term(self, term: str, category: str = "CUSTOM_SECRET", hard_redact: bool = True) -> List[Dict[str, Any]]:
        clean = (term or "").strip()
        if len(clean) < 2:
            return self.get_glossary()
        self._glossary = [x for x in self._glossary if x["term"].lower() != clean.lower()]
        self._glossary.append({
            "term": clean,
            "category": category or "CUSTOM_SECRET",
            "hard_redact": bool(hard_redact),
            "added_at": round(time.time(), 1),
        })
        self._save_glossary()
        return self.get_glossary()

    def remove_glossary_term(self, term: str) -> List[Dict[str, Any]]:
        clean = (term or "").strip().lower()
        self._glossary = [x for x in self._glossary if x["term"].lower() != clean]
        self._save_glossary()
        return self.get_glossary()

    def _prune_vault(self):
        now = time.time()
        expired = [vid for vid, rec in self._vault.items() if now > rec["expires_at"]]
        for vid in expired:
            self._vault.pop(vid, None)

    @staticmethod
    def _overlaps(span: Tuple[int, int], occupied: List[Tuple[int, int]]) -> bool:
        s, e = span
        for os_, oe_ in occupied:
            if not (e <= os_ or s >= oe_):
                return True
        return False

    def detect_entities(self, text: str, extra_terms: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        found = []
        occupied: List[Tuple[int, int]] = []
        src = text or ""

        # 1. 自訂機密詞庫優先 (最長詞優先避免子字串衝突)
        glossary_sorted = sorted(self._glossary, key=lambda x: len(x["term"]), reverse=True)
        for item in glossary_sorted:
            term = item["term"]
            for m in re.finditer(re.escape(term), src, flags=re.IGNORECASE):
                span = m.span(0)
                if self._overlaps(span, occupied):
                    continue
                occupied.append(span)
                found.append({
                    "category": item.get("category", "CUSTOM_SECRET"),
                    "value": m.group(0),
                    "start": span[0],
                    "end": span[1],
                    "hard_redact": bool(item.get("hard_redact", True)),
                    "source": "custom_glossary",
                })

        # 2. 本地 <1ms Regex 規則
        for cat, pat, hard_redact in ENTITY_PATTERNS:
            for m in pat.finditer(src):
                span = m.span(1) if (m.lastindex and m.group(1)) else m.span(0)
                val = m.group(1) if (m.lastindex and m.group(1)) else m.group(0)
                if not val or self._overlaps(span, occupied):
                    continue
                occupied.append(span)
                found.append({
                    "category": cat,
                    "value": val,
                    "start": span[0],
                    "end": span[1],
                    "hard_redact": hard_redact,
                    "source": "regex",
                })

        # 3. 選配本地 1.5B NER 補充實體
        for nt in (extra_terms or []):
            term = (nt.get("value") or "").strip()
            if len(term) < 2:
                continue
            for m in re.finditer(re.escape(term), src):
                span = m.span(0)
                if self._overlaps(span, occupied):
                    continue
                occupied.append(span)
                found.append({
                    "category": nt.get("category", "PERSON"),
                    "value": m.group(0),
                    "start": span[0],
                    "end": span[1],
                    "hard_redact": False,
                    "source": "local_ner_1.5b",
                })

        found.sort(key=lambda x: x["start"])
        return found

    async def extract_local_ner_entities(
        self,
        text: str,
        ollama_url: str = "http://192.168.50.253:11435",
        model: str = "qwen2.5:1.5b",
        timeout: float = 2.5,
    ) -> List[Dict[str, Any]]:
        """兩段式本地 Hybrid NER：於本地邊緣小模型抽取口語人名與機構專案（逾時自動靜默降級回 Regex）"""
        if not text or len(text) < 40 or not ollama_url:
            return []
        prompt = (
            "請從以下文字中抽取尚未標記的「真實人名」或「公司／機構／內部專案代號」，"
            "僅回傳 JSON 陣列格式：[{\"value\":\"...\",\"category\":\"PERSON|ORG_PROJECT\"}]，若無則回傳 []。\n"
            f"文字：{text[:400]}"
        )
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(
                    f"{ollama_url.rstrip('/')}/api/generate",
                    json={"model": model, "prompt": prompt, "stream": False, "options": {"num_predict": 96, "temperature": 0.0}},
                )
                if r.status_code != 200:
                    return []
                raw = (r.json().get("response") or "").strip()
                m = re.search(r"\[.*\]", raw, flags=re.S)
                if not m:
                    return []
                arr = json.loads(m.group(0))
                out = []
                for it in arr:
                    if isinstance(it, dict) and isinstance(it.get("value"), str) and it["value"] in text:
                        cat = it.get("category") if it.get("category") in ("PERSON", "ORG_PROJECT") else "PERSON"
                        out.append({"value": it["value"], "category": cat})
                return out[:8]
        except Exception:
            return []

    def protect_request(
        self,
        prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
        tool_trace: Optional[Dict[str, Any]] = None,
        epsilon_l1: float = 1.5,
        epsilon_l2: float = 1.5,
        seed: Optional[int] = None,
        extra_ner_entities: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """執行 Layer 1 (自訂詞庫 + Regex + Hybrid NER 實體級語義遮蔽) + Layer 2 (上下文與工具追蹤擾動)"""
        self._prune_vault()
        rng = random.Random(seed) if seed is not None else random
        entities = self.detect_entities(prompt, extra_terms=extra_ner_entities)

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
