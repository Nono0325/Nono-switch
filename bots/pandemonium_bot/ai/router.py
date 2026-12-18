"""Hybrid AI Router: Local Cluster Ollama (RTX 4070 / AGX Pool) + Optional Gemini / OpenAI."""

from dataclasses import dataclass
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import aiohttp

from config import BotConfig

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)


def clean_model_reply(text: str) -> str:
    """Strip <think>...</think> reasoning blocks & tidy whitespace."""
    if not text:
        return ""
    cleaned = _THINK_TAG_RE.sub("", text).strip()
    # Handle unclosed <think> if model truncated mid-thought
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx].strip()
    return cleaned


def split_discord_message(text: str, limit: int = 1900) -> List[str]:
    """Safely split long AI replies under Discord's 2000-char limit."""
    t = (text or "").strip()
    if len(t) <= limit:
        return [t] if t else ["……"]
    chunks: List[str] = []
    while t:
        if len(t) <= limit:
            chunks.append(t)
            break
        cut = t.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = t.rfind("。", 0, limit)
        if cut < limit // 2:
            cut = limit
        else:
            cut += 1
        chunks.append(t[:cut].strip())
        t = t[cut:].strip()
    return [c for c in chunks if c]


@dataclass
class AIResponse:
    text: str
    provider: str
    model: str
    endpoint: str
    latency_ms: int


class HybridAIRouter:
    """Routes chat completions across local Ollama pool first, with optional cloud fallback."""

    def __init__(self, cfg: BotConfig):
        self.cfg = cfg
        self._last_provider: str = "init"
        self._last_model: str = ""
        self._last_endpoint: str = ""
        self._last_latency_ms: int = 0
        self._last_error: str = ""

    def get_status(self) -> Dict[str, Any]:
        return {
            "mode": self.cfg.ai_provider,
            "ollama_endpoints": self.cfg.ollama_endpoints,
            "preferred_ollama_model": self.cfg.ollama_model,
            "gemini_configured": bool(self.cfg.gemini_api_key),
            "openai_configured": bool(self.cfg.openai_api_key),
            "last_provider": self._last_provider,
            "last_model": self._last_model,
            "last_endpoint": self._last_endpoint,
            "last_latency_ms": self._last_latency_ms,
            "last_error": self._last_error,
        }

    def _pick_ollama_model(self, available: List[str]) -> Optional[str]:
        if not available:
            return None
        candidates = [self.cfg.ollama_model] + list(self.cfg.ollama_fallback_models)
        for cand in candidates:
            if cand in available:
                return cand
        # Prefix match (e.g. "qwen2.5:14b" matching "qwen2.5:14b-instruct")
        for cand in candidates:
            base = cand.split(":")[0].lower()
            for m in available:
                if m.lower().startswith(base):
                    return m
        # Avoid embedding-only models if possible
        for m in available:
            if "embed" not in m.lower() and "nomic" not in m.lower():
                return m
        return available[0]

    async def _list_ollama_models(self, session: aiohttp.ClientSession, endpoint: str) -> List[str]:
        url = f"{endpoint.rstrip('/')}/api/tags"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=4)) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    async def _call_ollama(
        self,
        session: aiohttp.ClientSession,
        messages: List[Dict[str, str]],
    ) -> AIResponse:
        errors: List[str] = []
        for ep in self.cfg.ollama_endpoints:
            ep_clean = ep.rstrip("/")
            try:
                models = await self._list_ollama_models(session, ep_clean)
                model = self._pick_ollama_model(models) if models else self.cfg.ollama_model
                if not model:
                    errors.append(f"{ep_clean}: no models loaded")
                    continue

                payload = {
                    "model": model,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": self.cfg.temperature,
                        "num_predict": 420,
                    },
                }
                t0 = time.perf_counter()
                async with session.post(
                    f"{ep_clean}/api/chat",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self.cfg.ollama_timeout_sec),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        errors.append(f"{ep_clean} ({model}): HTTP {resp.status} {body[:120]}")
                        continue
                    data = await resp.json()
                    raw_txt = (data.get("message") or {}).get("content") or ""
                    txt = clean_model_reply(raw_txt)
                    if not txt:
                        errors.append(f"{ep_clean} ({model}): empty reply")
                        continue
                    ms = int((time.perf_counter() - t0) * 1000)
                    return AIResponse(
                        text=txt,
                        provider="ollama",
                        model=model,
                        endpoint=ep_clean,
                        latency_ms=ms,
                    )
            except Exception as e:
                errors.append(f"{ep_clean}: {type(e).__name__}: {str(e)[:100]}")

        raise RuntimeError("所有本地 Ollama 節點皆無法回應：" + " | ".join(errors))

    async def _call_gemini(
        self,
        session: aiohttp.ClientSession,
        messages: List[Dict[str, str]],
    ) -> AIResponse:
        if not self.cfg.gemini_api_key:
            raise RuntimeError("尚未設定 GEMINI_API_KEY")

        system_parts = []
        contents = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            if role == "system":
                system_parts.append({"text": content})
            else:
                g_role = "model" if role == "assistant" else "user"
                contents.append({"role": g_role, "parts": [{"text": content}]})

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": self.cfg.temperature,
                "maxOutputTokens": 512,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.cfg.gemini_model}:generateContent?key={self.cfg.gemini_api_key}"
        )
        t0 = time.perf_counter()
        async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=45)) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise RuntimeError(f"Gemini HTTP {resp.status}: {body[:160]}")
            data = await resp.json()
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            txt = clean_model_reply("".join(p.get("text", "") for p in parts))
            if not txt:
                raise RuntimeError("Gemini 回傳空白內容")
            ms = int((time.perf_counter() - t0) * 1000)
            return AIResponse(
                text=txt,
                provider="gemini",
                model=self.cfg.gemini_model,
                endpoint="generativelanguage.googleapis.com",
                latency_ms=ms,
            )

    async def _call_openai(
        self,
        session: aiohttp.ClientSession,
        messages: List[Dict[str, str]],
    ) -> AIResponse:
        if not self.cfg.openai_api_key:
            raise RuntimeError("尚未設定 OPENAI_API_KEY")

        url = f"{self.cfg.openai_base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.cfg.openai_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.cfg.openai_model,
            "messages": messages,
            "temperature": self.cfg.temperature,
            "max_tokens": 512,
        }
        t0 = time.perf_counter()
        async with session.post(
            url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=45)
        ) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise RuntimeError(f"OpenAI HTTP {resp.status}: {body[:160]}")
            data = await resp.json()
            choices = data.get("choices") or []
            raw_txt = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
            txt = clean_model_reply(raw_txt)
            if not txt:
                raise RuntimeError("OpenAI 回傳空白內容")
            ms = int((time.perf_counter() - t0) * 1000)
            return AIResponse(
                text=txt,
                provider="openai",
                model=self.cfg.openai_model,
                endpoint=self.cfg.openai_base_url,
                latency_ms=ms,
            )

    async def probe_ollama(self) -> List[Tuple[str, List[str]]]:
        """Probe configured Ollama endpoints and return [(endpoint, models), ...]."""
        results: List[Tuple[str, List[str]]] = []
        async with aiohttp.ClientSession() as session:
            for ep in self.cfg.ollama_endpoints:
                try:
                    models = await self._list_ollama_models(session, ep)
                    results.append((ep, models))
                except Exception:
                    results.append((ep, []))
        return results

    async def generate(self, messages: List[Dict[str, str]]) -> AIResponse:
        mode = self.cfg.ai_provider
        order: List[str]
        if mode == "ollama":
            order = ["ollama"]
        elif mode == "gemini":
            order = ["gemini", "ollama"]
        elif mode == "openai":
            order = ["openai", "ollama"]
        else:
            # auto (方案 A 預設)：優先本地機櫃 Ollama，斷線時自動備援已設定的雲端 API
            order = ["ollama"]
            if self.cfg.gemini_api_key:
                order.append("gemini")
            if self.cfg.openai_api_key:
                order.append("openai")

        errs: List[str] = []
        async with aiohttp.ClientSession() as session:
            for prov in order:
                try:
                    if prov == "ollama":
                        res = await self._call_ollama(session, messages)
                    elif prov == "gemini":
                        res = await self._call_gemini(session, messages)
                    elif prov == "openai":
                        res = await self._call_openai(session, messages)
                    else:
                        continue
                    self._last_provider = res.provider
                    self._last_model = res.model
                    self._last_endpoint = res.endpoint
                    self._last_latency_ms = res.latency_ms
                    self._last_error = ""
                    return res
                except Exception as e:
                    errs.append(f"{prov}: {e}")

        self._last_error = " ; ".join(errs)
        raise RuntimeError(self._last_error)
