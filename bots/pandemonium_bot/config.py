"""Configuration loader for Pandemonium Bot (Femme Soule AI Companion)."""

from dataclasses import dataclass, field
import os
from typing import List

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


def _split_csv(val: str) -> List[str]:
    return [x.strip() for x in (val or "").split(",") if x.strip()]


@dataclass
class BotConfig:
    discord_token: str = ""
    ai_provider: str = "auto"  # auto | ollama | gemini | openai

    # Local Ollama / Rack Master Elastic Compute Pool (方案 A 預設主力)
    ollama_endpoints: List[str] = field(
        default_factory=lambda: [
            "http://127.0.0.1:8080/api/ollama-pool",
            "http://127.0.0.1:11434",
        ]
    )
    ollama_model: str = "qwen2.5:14b"
    ollama_fallback_models: List[str] = field(
        default_factory=lambda: ["qwen2.5:7b", "gemma3:4b", "qwen3:8b"]
    )
    ollama_keep_alive: str = "60m"
    ollama_timeout_sec: float = 90.0

    # Optional Cloud Providers (Gemini / OpenAI Compatible)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    # Companion behavior & safety limits
    db_path: str = "data/pandemonium.db"
    max_history_turns: int = 12
    cooldown_sec: float = 6.0
    max_concurrent_ai: int = 2
    max_reply_chars: int = 1800
    temperature: float = 0.85
    tipsiness_decay_per_hour: float = 8.0

    @classmethod
    def from_env(cls) -> "BotConfig":
        endpoints = _split_csv(os.getenv("OLLAMA_ENDPOINTS", "")) or [
            "http://127.0.0.1:8080/api/ollama-pool",
            "http://127.0.0.1:11434",
        ]
        fb_models = _split_csv(os.getenv("OLLAMA_FALLBACK_MODELS", "")) or [
            "qwen2.5:7b",
            "gemma3:4b",
            "qwen3:8b",
        ]
        return cls(
            discord_token=os.getenv("DISCORD_BOT_TOKEN", "").strip(),
            ai_provider=(os.getenv("AI_PROVIDER", "auto") or "auto").strip().lower(),
            ollama_endpoints=endpoints,
            ollama_model=(os.getenv("OLLAMA_MODEL", "qwen2.5:14b") or "qwen2.5:14b").strip(),
            ollama_fallback_models=fb_models,
            ollama_keep_alive=(os.getenv("OLLAMA_KEEP_ALIVE", "60m") or "60m").strip(),
            ollama_timeout_sec=float(os.getenv("OLLAMA_TIMEOUT_SEC", "90")),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=(os.getenv("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash").strip(),
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            openai_base_url=(os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1") or "https://api.openai.com/v1").rstrip("/"),
            openai_model=(os.getenv("OPENAI_MODEL", "gpt-4o-mini") or "gpt-4o-mini").strip(),
            db_path=os.getenv("BOT_DB_PATH", "data/pandemonium.db").strip(),
            max_history_turns=max(4, min(30, int(os.getenv("MAX_HISTORY_TURNS", "12")))),
            cooldown_sec=max(1.0, float(os.getenv("USER_COOLDOWN_SEC", "6.0"))),
            max_concurrent_ai=max(1, min(8, int(os.getenv("MAX_CONCURRENT_AI", "2")))),
            temperature=max(0.1, min(1.3, float(os.getenv("AI_TEMPERATURE", "0.85")))),
            tipsiness_decay_per_hour=max(0.0, float(os.getenv("TIPSINESS_DECAY_PER_HOUR", "8.0"))),
        )
