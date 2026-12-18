"""Hybrid AI Router: Local Cluster Ollama (RTX 4070 / AGX Pool) + Optional Gemini / OpenAI.

Speed optimizations:
  - Persistent aiohttp.ClientSession (TCP keep-alive reuse)
  - 60-second /api/tags model discovery cache (avoids probing every message)
  - Ollama keep_alive="60m" + startup warmup() to eliminate 15s VRAM cold-loads
  - Automatic think=false on qwen3 models & tuned num_ctx=2048 + reply-length-aware num_predict
  - Native NDJSON streaming (generate_stream) for <1s perceived first-token replies in Discord
"""

from dataclasses import dataclass
import json
import re
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
import aiohttp

from ai.mood import extract_mood_tag
from config import BotConfig

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_PARTIAL_MOOD_PREFIX_RE = re.compile(r"^\s*\[\s*M(?:O(?:O(?:D(?::[a-zA-Z_]*)?)?)?)?$", flags=re.IGNORECASE)

REPLY_LENGTH_TOKENS = {
    "short": 140,
    "medium": 240,
    "long": 420,
}


def clean_model_reply(text: str) -> str:
    """Strip <think>...</think> blocks, [MOOD:xxx] tags, awkward speech quotes (“ ”) & tidy whitespace."""
    if not text:
        return ""
    cleaned = _THINK_TAG_RE.sub("", text).strip()
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx].strip()
    _, cleaned = extract_mood_tag(cleaned)
    # Hide incomplete leading "[MOOD:..." while streaming first few tokens
    if _PARTIAL_MOOD_PREFIX_RE.match(cleaned):
        return ""
    # Remove curly double quotes (“ ”) & asterisks (*) so Discord replies stay clean plain chat
    cleaned = cleaned.replace("\u201c", "").replace("\u201d", "").replace("*", "").replace("＊", "")
    # Also strip wrapping ASCII double quotes on individual lines
    lines = [ln.strip('"') if (ln.startswith('"') and ln.endswith('"')) else ln for ln in cleaned.splitlines()]
    return "\n".join(lines).strip()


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
    mood: Optional[str] = None


class HybridAIRouter:
    """Routes chat completions across local Ollama pool first, with optional cloud fallback."""

    def __init__(self, cfg: BotConfig):
        self.cfg = cfg
        self._last_provider: str = "init"
        self._last_model: str = ""
        self._last_endpoint: str = ""
        self._last_latency_ms: int = 0
        self._last_error: str = ""
        self._session: Optional[aiohttp.ClientSession] = None
        self._tags_cache: Dict[str, Tuple[float, List[str]]] = {}
        self._tags_ttl_sec: float = 60.0

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=16, keepalive_timeout=60)
            self._session = aiohttp.ClientSession(connector=connector)
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def get_status(self) -> Dict[str, Any]:
        return {
            "mode": self.cfg.ai_provider,
            "ollama_endpoints": self.cfg.ollama_endpoints,
            "preferred_ollama_model": self.cfg.ollama_model,
            "keep_alive": self.cfg.ollama_keep_alive,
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
        for cand in candidates:
            base = cand.split(":")[0].lower()
            for m in available:
                if m.lower().startswith(base):
                    return m
        for m in available:
            if "embed" not in m.lower() and "nomic" not in m.lower():
                return m
        return available[0]

    async def _list_ollama_models(
        self, session: aiohttp.ClientSession, endpoint: str, force: bool = False
    ) -> List[str]:
        ep = endpoint.rstrip("/")
        now = time.monotonic()
        if not force and ep in self._tags_cache:
            ts, cached = self._tags_cache[ep]
            if (now - ts) < self._tags_ttl_sec:
                return cached
        url = f"{ep}/api/tags"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=4)) as resp:
            if resp.status != 200:
                return []
            data = await resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            self._tags_cache[ep] = (now, models)
            return models

    def _build_ollama_payload(
        self,
        model: str,
        messages: List[Dict[str, str]],
        stream: bool,
        reply_length: str = "medium",
    ) -> Dict[str, Any]:
        num_predict = REPLY_LENGTH_TOKENS.get((reply_length or "medium").lower(), 240)
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "keep_alive": self.cfg.ollama_keep_alive or "60m",
            "options": {
                "temperature": self.cfg.temperature,
                "num_predict": num_predict,
                "num_ctx": 2048,
            },
        }
        # Disable hidden chain-of-thought on qwen3 models for 4x-6x faster chat replies
        if model.lower().startswith("qwen3"):
            payload["think"] = False
        return payload

    async def warmup(self) -> Optional[str]:
        """Preload preferred Ollama model into GPU VRAM on startup so first reply is <1s."""
        if self.cfg.ai_provider in ("gemini", "openai"):
            return None
        session = await self._get_session()
        for ep in self.cfg.ollama_endpoints:
            ep_clean = ep.rstrip("/")
            try:
                models = await self._list_ollama_models(session, ep_clean, force=True)
                model = self._pick_ollama_model(models)
                if not model:
                    continue
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "hi"}],
                    "stream": False,
                    "keep_alive": self.cfg.ollama_keep_alive or "60m",
                    "options": {"num_predict": 1, "num_ctx": 2048},
                }
                if model.lower().startswith("qwen3"):
                    payload["think"] = False
                async with session.post(
                    f"{ep_clean}/api/chat",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=45),
                ) as resp:
                    if resp.status == 200:
                        await resp.read()
                        return f"{model} @ {ep_clean}"
            except Exception:
                continue
        return None

    async def _call_ollama(
        self,
        session: aiohttp.ClientSession,
        messages: List[Dict[str, str]],
        reply_length: str = "medium",
        on_chunk: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> AIResponse:
        errors: List[str] = []
        use_stream = on_chunk is not None
        for ep in self.cfg.ollama_endpoints:
            ep_clean = ep.rstrip("/")
            try:
                models = await self._list_ollama_models(session, ep_clean)
                model = self._pick_ollama_model(models) if models else self.cfg.ollama_model
                if not model:
                    errors.append(f"{ep_clean}: no models loaded")
                    continue

                payload = self._build_ollama_payload(model, messages, stream=use_stream, reply_length=reply_length)
                t0 = time.perf_counter()
                async with session.post(
                    f"{ep_clean}/api/chat",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self.cfg.ollama_timeout_sec),
                ) as resp:
                    if resp.status != 200:
                        # Invalidate cache in case model unloaded or PC slept
                        self._tags_cache.pop(ep_clean, None)
                        body = await resp.text()
                        errors.append(f"{ep_clean} ({model}): HTTP {resp.status} {body[:120]}")
                        continue

                    if not use_stream:
                        data = await resp.json()
                        raw_txt = (data.get("message") or {}).get("content") or ""
                    else:
                        parts: List[str] = []
                        last_emit = 0.0
                        async for raw_line in resp.content:
                            ln = raw_line.decode("utf-8", errors="replace").strip()
                            if not ln:
                                continue
                            try:
                                obj = json.loads(ln)
                            except Exception:
                                continue
                            piece = (obj.get("message") or {}).get("content") or ""
                            if piece:
                                parts.append(piece)
                                now_m = time.monotonic()
                                joined = clean_model_reply("".join(parts))
                                # Emit first visible chunk quickly, then throttle edits (~0.45s) for Discord rate limits
                                if joined and (
                                    (last_emit == 0.0 and len(joined) >= 8)
                                    or (last_emit > 0.0 and (now_m - last_emit) >= 0.45)
                                ):
                                    last_emit = now_m
                                    try:
                                        await on_chunk(joined)
                                    except Exception:
                                        pass
                            if obj.get("done"):
                                break
                        raw_txt = "".join(parts)

                    explicit_mood, _ = extract_mood_tag(raw_txt)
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
                        mood=explicit_mood,
                    )
            except Exception as e:
                self._tags_cache.pop(ep_clean, None)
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
            raw_joined = "".join(p.get("text", "") for p in parts)
            explicit_mood, _ = extract_mood_tag(raw_joined)
            txt = clean_model_reply(raw_joined)
            if not txt:
                raise RuntimeError("Gemini 回傳空白內容")
            ms = int((time.perf_counter() - t0) * 1000)
            return AIResponse(
                text=txt,
                provider="gemini",
                model=self.cfg.gemini_model,
                endpoint="generativelanguage.googleapis.com",
                latency_ms=ms,
                mood=explicit_mood,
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
            explicit_mood, _ = extract_mood_tag(raw_txt)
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
                mood=explicit_mood,
            )

    async def probe_ollama(self) -> List[Tuple[str, List[str]]]:
        """Probe configured Ollama endpoints and return [(endpoint, models), ...]."""
        results: List[Tuple[str, List[str]]] = []
        session = await self._get_session()
        for ep in self.cfg.ollama_endpoints:
            try:
                models = await self._list_ollama_models(session, ep, force=True)
                results.append((ep, models))
            except Exception:
                results.append((ep, []))
        return results

    async def generate(
        self,
        messages: List[Dict[str, str]],
        reply_length: str = "medium",
        on_chunk: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> AIResponse:
        mode = self.cfg.ai_provider
        order: List[str]
        if mode == "ollama":
            order = ["ollama"]
        elif mode == "gemini":
            order = ["gemini", "ollama"]
        elif mode == "openai":
            order = ["openai", "ollama"]
        else:
            order = ["ollama"]
            if self.cfg.gemini_api_key:
                order.append("gemini")
            if self.cfg.openai_api_key:
                order.append("openai")

        errs: List[str] = []
        session = await self._get_session()
        for prov in order:
            try:
                if prov == "ollama":
                    res = await self._call_ollama(
                        session, messages, reply_length=reply_length, on_chunk=on_chunk
                    )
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
