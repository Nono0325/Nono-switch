# ==============================================================================
#  Rack Master v6.2 - AI 多模態創作與分鏡工廠 (CreativeStudioService)
#  支援五大創作模式（與現有 AI 程式開發工廠無縫整合）：
#    1. script : 影視短片 / 動漫 / 四格漫畫結構化分鏡腳本 (RTX 4070 / Xavier LLM)
#    2. image  : AI 圖片生成 (Local SD WebUI -> Cloud OpenAI Image -> Free Flux -> Local High-Art Offline)
#    3. comic  : 四格漫畫全自動流水線 (LLM 分鏡 + 4 格繪圖 + Pillow 繁中對話氣泡排版 1280x1520 PNG)
#    4. voice  : AI 神經語音配音合成 (Microsoft Edge Neural TTS 繁中/日/英 MP3 + 離線 WAV 備援)
#    5. video  : AI 有聲短片生成 (分鏡 -> 多場景繪圖 -> 繁中字幕燒錄 -> 神經旁白 -> ffmpeg H.264 MP4)
# ==============================================================================

import io
import os
import re
import math
import json
import time
import uuid
import wave
import shutil
import struct
import random
import hashlib
import asyncio
import logging
import subprocess
import urllib.parse
from typing import Dict, Any, List, Optional, Tuple

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.CreativeStudio")

CREATIVE_STYLES = {
    "anime": {"name": "日系動漫風", "prompt_suffix": "high quality Japanese anime illustration, vibrant cel shading, clean lineart, expressive lighting, detailed eyes, masterpiece"},
    "manga": {"name": "黑白日漫網點風", "prompt_suffix": "Japanese manga ink art, dramatic screentone shading, expressive speed lines, clean black and white comic illustration"},
    "cyberpunk": {"name": "賽博龐克霓虹風", "prompt_suffix": "cyberpunk futuristic neon city, dramatic volumetric lighting, sci-fi cinematic atmosphere, ultra detailed, sharp focus"},
    "photoreal": {"name": "寫實電影攝影", "prompt_suffix": "raw candid photograph, natural skin texture, 35mm lens, soft natural window lighting, shallow depth of field, sharp eyes, realistic proportions, film grain"},
    "watercolor": {"name": "溫暖水彩繪本", "prompt_suffix": "warm storybook watercolor illustration, soft pastel brushstrokes, charming hand-painted art"},
    "pixel": {"name": "復古像素遊戲風", "prompt_suffix": "16-bit retro pixel art, crisp sprite aesthetics, cozy indie game background, vibrant palette"},
}

SD_MODEL_OPTIONS = [
    {"id": "auto", "name": "智慧自動選模（寫實→RealVisXL V5 / 動漫→DreamShaper XL）"},
    {"id": "realvis_v5", "name": "RealVisXL V5.0 Lightning（寫實人像 / 攝影旗艦 · 1024px）"},
    {"id": "dreamshaper_xl", "name": "DreamShaper XL v2 Turbo（動漫 / 漫畫 / 賽博龐克 · 1024px）"},
    {"id": "sdxl_turbo", "name": "SDXL-Turbo（極速草圖預覽 · 4步）"},
]

STYLE_NEGATIVE_PROMPTS = {
    "photoreal": (
        "plastic skin, wax face, uncanny valley, deformed face, asymmetrical eyes, extra fingers, bad hands, "
        "mutated limbs, blurry, lowres, bad anatomy, watermark, signature, text, subtitle, caption, "
        "3d render, cgi, cartoon, anime, oversaturated, airbrushed"
    ),
    "anime": (
        "bad anatomy, extra fingers, deformed hands, blurry, lowres, worst quality, watermark, signature, "
        "text, logo, ugly face, distorted eyes, messy lineart, monochrome"
    ),
    "manga": (
        "blurry, lowres, bad anatomy, extra fingers, watermark, text, logo, messy ink, deformed face"
    ),
    "default": (
        "blurry, lowres, bad anatomy, deformed face, extra fingers, bad hands, mutated limbs, "
        "watermark, signature, text, logo, worst quality, artifacts"
    ),
}

_CJK_RE = re.compile(r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]+")
_META_NOISE_RE = re.compile(
    r"\b(?:REFERENCE\s+IMAGE|TEMPLATE|USER\s+PHOTO|CHARACTER\s+REFERENCE|IMAGE\s+PROMPT|OUTPUT\s+ONLY|PROMPT)\b\s*[:=\-]*",
    re.IGNORECASE,
)


def _sanitize_english_prompt(text: str) -> str:
    """清除混入的中文字元與參考圖模板雜訊，避免 SDXL CLIP Tokenizer 產生畸形臉或亂碼文字"""
    cleaned = _META_NOISE_RE.sub(" ", text or "")
    cleaned = _CJK_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[\r\n\"'`]+", " ", cleaned)
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.;:-=")
    return cleaned

CREATIVE_VOICES = [
    {"id": "zh-TW-HsiaoChenNeural", "label": "台灣女聲 · 曉臻 (自然溫暖)", "lang": "zh-TW"},
    {"id": "zh-TW-YunJheNeural", "label": "台灣男聲 · 雲哲 (沉穩旁白)", "lang": "zh-TW"},
    {"id": "zh-TW-HsiaoYuNeural", "label": "台灣女聲 · 曉雨 (清新知性)", "lang": "zh-TW"},
    {"id": "ja-JP-NanamiNeural", "label": "日文女聲 · Nanami (動漫感)", "lang": "ja-JP"},
    {"id": "en-US-AriaNeural", "label": "英文女聲 · Aria (Podcast)", "lang": "en-US"},
]

ASPECT_SIZES = {
    "1:1": (1024, 1024),
    "16:9": (1280, 720),
    "9:16": (720, 1280),
}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msjh.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/mingliu.ttc",
]


def _load_cjk_font(size: int) -> ImageFont.ImageFont:
    for p in FONT_CANDIDATES:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_cjk_text(text: str, max_chars: int = 16) -> List[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    lines: List[str] = []
    cur = ""
    cur_w = 0.0
    for ch in clean:
        w = 1.0 if ord(ch) > 127 else 0.56
        if cur_w + w > max_chars and cur:
            lines.append(cur)
            cur = ch
            cur_w = w
        else:
            cur += ch
            cur_w += w
    if cur:
        lines.append(cur)
    return lines


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    cands = []
    for m in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL):
        cands.append(m.group(1))
    i1, i2 = text.find("{"), text.rfind("}")
    if i1 != -1 and i2 > i1:
        cands.append(text[i1 : i2 + 1])
    cands.append(text)
    for c in cands:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _render_offline_artwork(prompt: str, visual_prompt: str, style: str, width: int, height: int, caption: str = "", seed_str: str = "") -> bytes:
    """100% 離線保底高質感視覺插畫渲染器（確保斷網或無 API Key 時仍產出精美構圖 PNG）"""
    h = int(hashlib.md5((seed_str or prompt or "rack").encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(h)
    palettes = {
        "anime": [((28, 38, 78), (94, 128, 214), (255, 198, 130)), ((45, 25, 76), (176, 84, 152), (255, 216, 155))],
        "manga": [((242, 242, 245), (195, 198, 208), (28, 30, 36)), ((235, 236, 240), (168, 174, 186), (20, 22, 28))],
        "cyberpunk": [((12, 16, 40), (62, 24, 108), (0, 240, 255)), ((16, 12, 34), (112, 18, 92), (255, 64, 170))],
        "photoreal": [((24, 34, 48), (68, 92, 118), (235, 182, 120)), ((26, 36, 32), (72, 106, 88), (242, 214, 156))],
        "watercolor": [((238, 226, 214), (186, 212, 226), (228, 146, 138)), ((232, 240, 228), (182, 214, 206), (236, 178, 124))],
        "pixel": [((22, 26, 54), (58, 86, 148), (120, 240, 180)), ((36, 22, 52), (124, 58, 128), (255, 208, 92))],
    }
    c_top, c_bot, accent = rng.choice(palettes.get(style, palettes["anime"]))
    img = Image.new("RGB", (width, height), c_top)
    draw = ImageDraw.Draw(img, "RGBA")

    # 1. 漸層天幕背景
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(c_top[0] * (1 - t) + c_bot[0] * t)
        g = int(c_top[1] * (1 - t) + c_bot[1] * t)
        b = int(c_top[2] * (1 - t) + c_bot[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # 2. 氛圍光暈與層次景深
    cx = int(width * rng.uniform(0.28, 0.72))
    cy = int(height * rng.uniform(0.22, 0.45))
    rad = int(min(width, height) * 0.28)
    for step in range(8, 0, -1):
        rr = int(rad * (step / 4.2))
        alpha = int(22 + (9 - step) * 14)
        draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(accent[0], accent[1], accent[2], alpha))

    # 3. 風格化幾何/建築/山巒前景剪影
    horizon = int(height * 0.62)
    if style == "cyberpunk":
        for i in range(14):
            bw = rng.randint(width // 18, width // 8)
            bh = rng.randint(height // 6, int(height * 0.48))
            bx = int((i / 14.0) * width) + rng.randint(-15, 15)
            draw.rectangle([bx, height - bh, bx + bw, height], fill=(10, 14, 28, 225), outline=(accent[0], accent[1], accent[2], 130), width=2)
            for wy in range(height - bh + 14, height - 20, 22):
                for wx in range(bx + 10, bx + bw - 12, 18):
                    if rng.random() < 0.55:
                        draw.rectangle([wx, wy, wx + 8, wy + 10], fill=(accent[0], accent[1], accent[2], 180))
    elif style == "manga":
        # 漫畫速度線與網點
        for deg in range(0, 360, 6):
            ang = math.radians(deg)
            x1 = cx + math.cos(ang) * (min(width, height) * 0.24)
            y1 = cy + math.sin(ang) * (min(width, height) * 0.24)
            x2 = cx + math.cos(ang) * (max(width, height) * 0.85)
            y2 = cy + math.sin(ang) * (max(width, height) * 0.85)
            draw.line([(x1, y1), (x2, y2)], fill=(30, 32, 40, 95), width=2)
        for y in range(horizon, height, 12):
            for x in range(0, width, 12):
                draw.ellipse([x, y, x + 4, y + 4], fill=(40, 44, 52, 65))
    else:
        # 遠山與層疊弧形地景
        for layer in range(3):
            pts = [(0, height)]
            base_y = horizon + layer * int(height * 0.09)
            for x in range(0, width + 40, 40):
                yy = base_y + int(math.sin(x * 0.008 + layer * 1.7 + h % 7) * (height * 0.055))
                pts.append((x, yy))
            pts.append((width, height))
            shade = 28 + layer * 14
            fill_c = (max(10, c_top[0] - shade), max(10, c_top[1] - shade), max(14, c_top[2] - shade), 190 + layer * 20)
            draw.polygon(pts, fill=fill_c)

    # 4. 風格化星點 / 粒子
    for _ in range(45):
        px, py = rng.randint(10, width - 10), rng.randint(10, horizon)
        pr = rng.randint(1, 3)
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(255, 255, 255, rng.randint(110, 230)))

    # 5. 若有簡短視覺標記（僅於獨立圖片時顯示精簡浮水印，漫畫格由排版器畫對話氣泡）
    if caption:
        f_cap = _load_cjk_font(max(18, width // 36))
        lines = _wrap_cjk_text(caption, max_chars=24)[:2]
        bar_h = len(lines) * (f_cap.size + 8) + 20
        draw.rectangle([0, height - bar_h, width, height], fill=(10, 12, 22, 185))
        yy = height - bar_h + 10
        for ln in lines:
            draw.text((24, yy), ln, font=f_cap, fill=(245, 248, 255, 245))
            yy += f_cap.size + 8

    if style == "pixel":
        small = img.resize((max(64, width // 6), max(64, height // 6)), Image.Resampling.NEAREST)
        img = small.resize((width, height), Image.Resampling.NEAREST)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class CreativeStudioService:
    """多模態 AI 創作工廠（分鏡腳本 / AI 繪圖 / 四格漫畫 / 神經語音 / 有聲短片）"""

    def __init__(self, db: DatabaseManager, listener=None):
        self.db = db
        self.listener = listener
        self.output_root = os.path.join(self.db.data_dir, "creative_outputs")
        os.makedirs(self.output_root, exist_ok=True)
        self._tasks: Dict[str, asyncio.Task] = {}
        self._sd_nodes_cache: List[Dict[str, Any]] = []
        self._sd_nodes_ts: float = 0.0
        self._load_or_init_config()

    def _load_or_init_config(self):
        cfg = self.db.get_service_config("creative_studio", include_secrets=True)
        if not cfg:
            self.db.set_service_config(
                "creative_studio",
                True,
                {
                    "sd_webui_url": "",
                    "sd_fallback_url": "",
                    "default_sd_model": "auto",
                    "image_api_base": "",
                    "image_model": "dall-e-3",
                    "allow_free_pollinations": False,
                    "default_voice": "zh-TW-HsiaoChenNeural",
                },
                {"image_api_key": ""},
            )

    def get_config(self, include_secrets: bool = False) -> Dict[str, Any]:
        cfg = self.db.get_service_config("creative_studio", include_secrets=include_secrets) or {}
        return {
            "sd_webui_url": cfg.get("sd_webui_url", ""),
            "sd_fallback_url": cfg.get("sd_fallback_url", ""),
            "default_sd_model": cfg.get("default_sd_model", "auto") or "auto",
            "image_api_base": cfg.get("image_api_base", ""),
            "image_model": cfg.get("image_model", "dall-e-3"),
            "allow_free_pollinations": bool(cfg.get("allow_free_pollinations", False)),
            "default_voice": cfg.get("default_voice", "zh-TW-HsiaoChenNeural"),
            "has_image_api_key": bool(self.db.get_service_config("creative_studio", include_secrets=True).get("image_api_key")),
            **({"image_api_key": cfg.get("image_api_key", "")} if include_secrets else {}),
        }

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cur = self.get_config(include_secrets=True)
        pub = {
            "sd_webui_url": str(payload.get("sd_webui_url", cur["sd_webui_url"]) or "").strip().rstrip("/"),
            "sd_fallback_url": str(payload.get("sd_fallback_url", cur["sd_fallback_url"]) or "").strip().rstrip("/"),
            "default_sd_model": str(payload.get("default_sd_model", cur["default_sd_model"]) or "auto").strip(),
            "image_api_base": str(payload.get("image_api_base", cur["image_api_base"]) or "").strip().rstrip("/"),
            "image_model": str(payload.get("image_model", cur["image_model"]) or "dall-e-3").strip(),
            "allow_free_pollinations": bool(payload.get("allow_free_pollinations", cur["allow_free_pollinations"])),
            "default_voice": str(payload.get("default_voice", cur["default_voice"]) or "zh-TW-HsiaoChenNeural").strip(),
        }
        sec = {}
        if "image_api_key" in payload and payload["image_api_key"] and payload["image_api_key"] != "********":
            sec["image_api_key"] = str(payload["image_api_key"]).strip()
        self.db.set_service_config("creative_studio", True, pub, sec)
        self._sd_nodes_ts = 0.0
        return self.get_config(include_secrets=False)

    def _sd_node_targets(self, cfg: Optional[Dict[str, Any]] = None) -> List[Tuple[str, str, str]]:
        c = cfg or self.get_config(include_secrets=False)
        targets: List[Tuple[str, str, str]] = []
        primary = (c.get("sd_webui_url") or "").strip().rstrip("/")
        fallback = (c.get("sd_fallback_url") or "").strip().rstrip("/")
        if primary:
            targets.append(("RTX 4070", "local_rtx4070", primary))
        if fallback and fallback != primary:
            targets.append(("AGX Xavier", "local_xavier", fallback))
        return targets

    async def _probe_sd_nodes(self, force: bool = False) -> List[Dict[str, Any]]:
        if not force and self._sd_nodes_cache and (time.time() - self._sd_nodes_ts) < 8.0:
            return self._sd_nodes_cache
        targets = self._sd_node_targets()
        if not targets:
            self._sd_nodes_cache = []
            self._sd_nodes_ts = time.time()
            return []

        async def _check_one(label: str, tag: str, url: str) -> Dict[str, Any]:
            info: Dict[str, Any] = {"label": label, "tag": tag, "url": url, "online": False, "device": "", "version": "", "loaded_preset": None}
            try:
                async with httpx.AsyncClient(timeout=1.5) as client:
                    r = await client.get(f"{url}/api/health")
                    if r.status_code == 200:
                        d = r.json()
                        info["online"] = bool(d.get("ok", True))
                        info["device"] = str(d.get("device") or "")
                        info["version"] = str(d.get("version") or "")
                        info["loaded_preset"] = d.get("loaded_preset")
                        info["low_mem_mode"] = bool(d.get("low_mem_mode", False))
            except Exception:
                pass
            return info

        results = await asyncio.gather(*(_check_one(lbl, tag, url) for lbl, tag, url in targets))
        self._sd_nodes_cache = list(results)
        self._sd_nodes_ts = time.time()
        return self._sd_nodes_cache

    def _resolve_sd_model_preset(self, requested: str, style: str) -> str:
        req = (requested or "auto").strip().lower()
        if req in ("realvis_v5", "dreamshaper_xl", "sdxl_turbo"):
            return req
        if style == "photoreal":
            return "realvis_v5"
        return "dreamshaper_xl"

    def _check_capabilities(self) -> Dict[str, Any]:
        has_ffmpeg = bool(shutil.which("ffmpeg"))
        try:
            import edge_tts  # noqa
            has_edge_tts = True
        except Exception:
            has_edge_tts = False
        has_font = any(os.path.isfile(p) for p in FONT_CANDIDATES)
        return {
            "ffmpeg": has_ffmpeg,
            "edge_tts": has_edge_tts,
            "cjk_font": has_font,
            "pillow": True,
        }

    def get_overview(self) -> Dict[str, Any]:
        return {
            "capabilities": self._check_capabilities(),
            "config": self.get_config(include_secrets=False),
            "sd_nodes": self._sd_nodes_cache,
            "sd_models": SD_MODEL_OPTIONS,
            "styles": [{"id": k, "name": v["name"]} for k, v in CREATIVE_STYLES.items()],
            "voices": CREATIVE_VOICES,
            "jobs": self.db.list_creative_jobs(limit=24),
        }

    async def get_overview_async(self) -> Dict[str, Any]:
        await self._probe_sd_nodes(force=False)
        return self.get_overview()

    def _job_dir(self, job_id: str) -> str:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
        d = os.path.join(self.output_root, safe_id)
        os.makedirs(d, exist_ok=True)
        return d

    def get_output_file_path(self, job_id: str, filename: str) -> Optional[str]:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
        safe_fn = os.path.basename(filename)
        if not safe_id or not safe_fn or safe_fn in (".", ".."):
            return None
        full = os.path.abspath(os.path.join(self.output_root, safe_id, safe_fn))
        if not full.startswith(os.path.abspath(self.output_root) + os.sep):
            return None
        return full if os.path.isfile(full) else None

    def delete_job(self, job_id: str):
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
        d = os.path.join(self.output_root, safe_id)
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        self.db.delete_creative_job(job_id)

    # ------------------------------------------------------------------
    # LLM 劇本／提示詞引擎（自動走彈性算力池 RTX 4070 14B -> Xavier 7B）
    # ------------------------------------------------------------------
    async def _release_local_sd_vram(self):
        targets = self._sd_node_targets()
        if not targets:
            return
        async with httpx.AsyncClient(timeout=2.5) as client:
            for _, _, sd_url in targets:
                try:
                    await client.post(f"{sd_url}/api/unload")
                except Exception:
                    pass

    async def _call_llm(self, system_prompt: str, user_prompt: str, max_tokens: int = 900) -> Tuple[str, str]:
        await self._release_local_sd_vram()
        backends: List[Tuple[str, str]] = []
        seen_urls = set()
        if self.listener and getattr(self.listener, "compute_pool", None):
            try:
                snap = await self.listener.get_latest_snapshot()
                ov = self.listener.compute_pool.get_pool_overview(snapshot=snap)
                for b in ov.get("active_backends") or []:
                    u = (b.get("ollama_url") or b.get("url") or "").strip().rstrip("/")
                    if not u:
                        continue
                    models = b.get("models") or []
                    chosen_m = next((m for m in ("qwen2.5:14b", "qwen2.5:7b", "qwen2.5-coder:7b", "qwen2.5:1.5b") if m in models), models[0] if models else "qwen2.5:7b")
                    backends.append((u, chosen_m))
                    seen_urls.add(u)
            except Exception:
                pass
        # 補齊資料庫已註冊 GPU / Jetson 節點 Ollama 備援（避免 snapshot 尚未刷新時只試單一節點）
        for dev in (self.db.list_devices(include_secrets=False) if getattr(self, "db", None) else []):
            dip = (dev.get("ip") or "").strip()
            if not dip:
                continue
            oport = int(dev.get("ollama_port") or (11435 if dev.get("id") == "jetson_agx" else 11434))
            fb_url = f"http://{dip}:{oport}"
            if fb_url not in seen_urls and (dev.get("type") in ("jetson", "windows", "gpu") or dev.get("ollama_port")):
                backends.append((fb_url, "qwen2.5:7b"))
                seen_urls.add(fb_url)
        if not backends:
            backends.append((os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"), "qwen2.5:7b"))

        full_prompt = f"{system_prompt}\n\n使用者需求：{user_prompt}"
        for base_url, model in backends:
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    r = await client.post(
                        f"{base_url.rstrip('/')}/api/generate",
                        json={"model": model, "prompt": full_prompt, "stream": False, "options": {"num_predict": max_tokens, "temperature": 0.7}},
                    )
                    if r.status_code == 200:
                        txt = (r.json().get("response") or "").strip()
                        if txt:
                            return txt, f"ollama:{model}"
            except Exception as e:
                logger.debug("Creative LLM backend %s (%s) failed: %s", base_url, model, e)

        return "", "offline_template"

    # ------------------------------------------------------------------
    # 多後端繪圖引擎（Local SD -> Cloud Image API -> Free Flux -> Local Offline）
    # ------------------------------------------------------------------
    async def _generate_image_bytes(
        self,
        prompt_zh: str,
        visual_en: str,
        style: str,
        width: int,
        height: int,
        caption: str = "",
        seed: Optional[int] = None,
        sd_model: str = "auto",
    ) -> Tuple[bytes, str]:
        cfg = self.get_config(include_secrets=True)
        suffix = CREATIVE_STYLES.get(style, CREATIVE_STYLES["anime"])["prompt_suffix"]
        clean_en = _sanitize_english_prompt(visual_en)
        if not clean_en:
            clean_en = _sanitize_english_prompt(prompt_zh) or "detailed cinematic scene, expressive lighting"
        full_en = f"{clean_en}, {suffix}".strip(", ")
        neg_prompt = STYLE_NEGATIVE_PROMPTS.get(style, STYLE_NEGATIVE_PROMPTS["default"])
        preset = self._resolve_sd_model_preset(sd_model or cfg.get("default_sd_model", "auto"), style)
        sd_seed = seed if seed is not None else random.randint(1, 999999)

        # 1. 本地雙節點高畫質 SDXL 生圖池（RTX 4070 主力 -> AGX Xavier 24/7 常駐備援）
        for label, tag, sd_url in self._sd_node_targets(cfg):
            try:
                node_timeout = 240.0 if tag == "local_xavier" else 120.0
                async with httpx.AsyncClient(timeout=node_timeout) as client:
                    r = await client.post(
                        f"{sd_url}/sdapi/v1/txt2img",
                        json={
                            "prompt": full_en,
                            "negative_prompt": neg_prompt,
                            "model_preset": preset,
                            "model": preset,
                            "style": style,
                            "width": min(1280, width),
                            "height": min(1280, height),
                            "seed": sd_seed,
                        },
                    )
                    if r.status_code == 200 and r.json().get("images"):
                        import base64
                        data = r.json()
                        raw = base64.b64decode(data["images"][0])
                        im = Image.open(io.BytesIO(raw)).convert("RGB")
                        if im.size != (width, height):
                            im = im.resize((width, height), Image.Resampling.LANCZOS)
                        out = io.BytesIO()
                        im.save(out, format="PNG")
                        used_preset = preset
                        info_raw = data.get("info")
                        if isinstance(info_raw, str):
                            try:
                                used_preset = json.loads(info_raw).get("preset") or preset
                            except Exception:
                                pass
                        elif isinstance(info_raw, dict):
                            used_preset = info_raw.get("preset") or preset
                        return out.getvalue(), f"{tag}:{used_preset}"
            except Exception as e:
                logger.warning("Local SD Worker %s (%s) failed, trying next: %s", label, sd_url, e)

        # 2. 雲端 OpenAI 相容繪圖 API
        if cfg.get("image_api_base") and cfg.get("image_api_key"):
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    r = await client.post(
                        f"{cfg['image_api_base']}/images/generations",
                        headers={"Authorization": f"Bearer {cfg['image_api_key']}", "Content-Type": "application/json"},
                        json={"model": cfg.get("image_model") or "dall-e-3", "prompt": full_en, "size": "1024x1024", "response_format": "b64_json"},
                    )
                    if r.status_code == 200:
                        import base64
                        item = (r.json().get("data") or [{}])[0]
                        if item.get("b64_json"):
                            raw = base64.b64decode(item["b64_json"])
                            im = Image.open(io.BytesIO(raw)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                            out = io.BytesIO()
                            im.save(out, format="PNG")
                            return out.getvalue(), f"cloud:{cfg.get('image_model')}"
            except Exception as e:
                logger.debug("Cloud Image API failed: %s", e)

        # 3. 免金鑰免費 AI Diffusion (Pollinations Flux) — 若未斷網且未關閉外連
        wan_outage = bool(self.listener and getattr(self.listener, "consent", None) and self.listener.consent.get_policy().get("simulate_wan_outage"))
        if cfg.get("allow_free_pollinations", True) and not wan_outage:
            try:
                q = urllib.parse.quote(full_en[:420], safe="")
                pw, ph = min(1024, width), min(1024, height)
                url = f"https://image.pollinations.ai/prompt/{q}?width={pw}&height={ph}&seed={sd_seed}&nologo=true&model=flux"
                async with httpx.AsyncClient(timeout=28.0, follow_redirects=True) as client:
                    r = await client.get(url, headers={"User-Agent": "RackMaster-CreativeStudio/6.2"})
                    if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and len(r.content) > 4000:
                        im = Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                        out = io.BytesIO()
                        im.save(out, format="PNG")
                        return out.getvalue(), "ai_diffusion_flux"
            except Exception as e:
                logger.debug("Pollinations Flux fallback to local illustrator: %s", e)

        # 4. 100% 離線保底本地高質感繪圖引擎（永不失敗）
        return _render_offline_artwork(prompt_zh, visual_en, style, width, height, caption=caption, seed_str=f"{prompt_zh}-{sd_seed}"), "local_offline_illustrator"

    # ------------------------------------------------------------------
    # 四格漫畫專業排版器 (2x2 高解析度漫畫頁 + 繁中對話氣泡 + 標題欄)
    # ------------------------------------------------------------------
    def _compose_comic_page(self, title: str, panel_imgs: List[bytes], panels_meta: List[Dict[str, Any]]) -> bytes:
        page_w, page_h = 1280, 1500
        margin = 36
        header_h = 104
        gutter = 26
        pw = (page_w - margin * 2 - gutter) // 2
        ph = (page_h - header_h - margin * 2 - gutter) // 2

        canvas = Image.new("RGB", (page_w, page_h), (250, 250, 248))
        draw = ImageDraw.Draw(canvas, "RGBA")

        # 標題橫幅
        draw.rectangle([margin, margin, page_w - margin, margin + header_h - 14], fill=(20, 24, 34))
        f_title = _load_cjk_font(40)
        f_sub = _load_cjk_font(18)
        draw.text((margin + 24, margin + 16), (title or "AI 四格漫畫")[:24], font=f_title, fill=(255, 255, 255))
        draw.text((page_w - margin - 240, margin + 56), "RACK CREATIVE STUDIO", font=f_sub, fill=(148, 163, 184))

        f_num = _load_cjk_font(20)
        f_dlg = _load_cjk_font(22)
        f_sfx = _load_cjk_font(24)

        for idx in range(min(4, len(panel_imgs))):
            col = idx % 2
            row = idx // 2
            x0 = margin + col * (pw + gutter)
            y0 = margin + header_h + row * (ph + gutter)
            meta = panels_meta[idx] if idx < len(panels_meta) else {}

            im = Image.open(io.BytesIO(panel_imgs[idx])).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
            canvas.paste(im, (x0, y0))

            # 漫畫格粗黑邊框
            draw.rectangle([x0, y0, x0 + pw, y0 + ph], outline=(15, 18, 24), width=5)

            # 左上角格號章
            draw.rectangle([x0 + 8, y0 + 8, x0 + 48, y0 + 42], fill=(15, 18, 24, 220))
            draw.text((x0 + 18, y0 + 11), f"{idx + 1}", font=f_num, fill=(255, 255, 255))

            # 右上角狀聲詞 SFX
            sfx = (meta.get("sfx") or "").strip()
            if sfx:
                draw.rounded_rectangle([x0 + pw - 150, y0 + 10, x0 + pw - 10, y0 + 48], radius=10, fill=(250, 204, 21, 230), outline=(15, 18, 24), width=2)
                draw.text((x0 + pw - 140, y0 + 14), sfx[:6], font=f_sfx, fill=(15, 18, 24))

            # 底部對話氣泡（白底黑框圓角）
            dialogue = (meta.get("dialogue") or meta.get("caption") or "").strip()
            if dialogue:
                lines = _wrap_cjk_text(dialogue, max_chars=21)[:3]
                bh = len(lines) * 30 + 22
                bx0, by0, bx1, by1 = x0 + 14, y0 + ph - bh - 12, x0 + pw - 14, y0 + ph - 12
                draw.rounded_rectangle([bx0, by0, bx1, by1], radius=16, fill=(255, 255, 255, 242), outline=(15, 18, 24), width=3)
                ty = by0 + 10
                for ln in lines:
                    draw.text((bx0 + 16, ty), ln, font=f_dlg, fill=(15, 20, 30))
                    ty += 30

        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return buf.getvalue()

    # ------------------------------------------------------------------
    # 神經語音配音合成 (Edge Neural TTS -> 離線備援 WAV/MP3)
    # ------------------------------------------------------------------
    async def _synthesize_voice(self, text: str, out_mp3_path: str, voice: str = "zh-TW-HsiaoChenNeural", rate: str = "+0%") -> Tuple[str, float, str]:
        clean = re.sub(r"[#*_`>]+", " ", (text or "").strip())[:1800]
        if not clean:
            clean = "歡迎使用 Rack Master AI 創作工廠。"

        wan_outage = bool(self.listener and getattr(self.listener, "consent", None) and self.listener.consent.get_policy().get("simulate_wan_outage"))
        if not wan_outage:
            try:
                import edge_tts
                comm = edge_tts.Communicate(clean, voice=voice, rate=rate)
                await comm.save(out_mp3_path)
                if os.path.isfile(out_mp3_path) and os.path.getsize(out_mp3_path) > 500:
                    dur = self._probe_audio_duration(out_mp3_path)
                    return out_mp3_path, dur, f"edge_tts:{voice}"
            except Exception as e:
                logger.warning("edge-tts synthesis fallback: %s", e)

        # 離線保底：以純 Python 產生柔和提示音 WAV（若系統有 ffmpeg 自動轉 mp3）
        wav_path = out_mp3_path.replace(".mp3", ".wav")
        sr = 22050
        dur = max(2.5, min(8.0, len(clean) * 0.14))
        n_frames = int(sr * dur)
        with wave.open(wav_path, "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            buf = bytearray()
            for i in range(n_frames):
                t = i / sr
                env = min(1.0, t * 4.0) * min(1.0, (dur - t) * 4.0)
                val = int(4200 * env * (0.6 * math.sin(2 * math.pi * 440 * t) + 0.4 * math.sin(2 * math.pi * 554.37 * t)))
                buf.extend(struct.pack("<h", val))
            wf.writeframes(bytes(buf))
        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-y", "-i", wav_path, "-codec:a", "libmp3lame", "-qscale:a", "4", out_mp3_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            if os.path.isfile(out_mp3_path) and os.path.getsize(out_mp3_path) > 200:
                os.remove(wav_path)
                return out_mp3_path, round(dur, 2), "offline_synth_mp3"
        return wav_path, round(dur, 2), "offline_synth_wav"

    def _probe_audio_duration(self, path: str) -> float:
        if shutil.which("ffprobe"):
            try:
                out = subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path],
                    timeout=10,
                ).decode("utf-8", "ignore").strip()
                v = float(out)
                if 0.3 < v < 600:
                    return round(v, 2)
            except Exception:
                pass
        return 4.5

    # ------------------------------------------------------------------
    # 影片合成器 (Pillow 燒錄繁中字幕 + ffmpeg Ken Burns 緩推運鏡 + 混音 H.264 MP4)
    # ------------------------------------------------------------------
    def _burn_subtitle_frame(self, img_bytes: bytes, title: str, subtitle: str, scene_idx: int, total_scenes: int, width: int, height: int) -> bytes:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(im, "RGBA")
        # 頂部場景角標
        f_tag = _load_cjk_font(20)
        draw.rounded_rectangle([24, 20, 260, 56], radius=8, fill=(10, 14, 24, 180))
        draw.text((38, 26), f"SCENE {scene_idx}/{total_scenes} · {(title or '')[:8]}", font=f_tag, fill=(226, 232, 240))

        # 底部繁中字幕條
        if subtitle:
            f_sub = _load_cjk_font(30 if width >= 1000 else 26)
            lines = _wrap_cjk_text(subtitle, max_chars=26 if width >= 1000 else 16)[:2]
            bh = len(lines) * (f_sub.size + 10) + 28
            draw.rectangle([0, height - bh - 16, width, height - 16], fill=(8, 12, 22, 195))
            yy = height - bh - 4
            for ln in lines:
                bbox = draw.textbbox((0, 0), ln, font=f_sub)
                tw = bbox[2] - bbox[0]
                draw.text(((width - tw) // 2, yy), ln, font=f_sub, fill=(255, 255, 255))
                yy += f_sub.size + 10
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    def _assemble_video_mp4(self, job_dir: str, scene_frames: List[str], scene_audios: List[Tuple[str, float]], width: int, height: int) -> str:
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("系統未安裝 ffmpeg，無法封裝 MP4 影片")

        clip_paths = []
        for idx, (img_p, (aud_p, dur)) in enumerate(zip(scene_frames, scene_audios)):
            clip_p = os.path.join(job_dir, f"clip_{idx+1}.mp4")
            clip_dur = max(3.0, float(dur) + 0.4)
            frames = int(clip_dur * 24)
            # 溫和 Ken Burns 緩慢放大運鏡 + H.264 相容瀏覽器播放 (yuv420p)
            vf = f"scale={width*2}:{height*2},zoompan=z='min(zoom+0.0008,1.12)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps=24,format=yuv420p"
            cmd = [
                ffmpeg_bin, "-y",
                "-loop", "1", "-t", f"{clip_dur:.2f}", "-i", img_p,
                "-i", aud_p,
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-c:a", "aac", "-b:a", "128k",
                "-shortest", "-movflags", "+faststart",
                clip_p,
            ]
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            if r.returncode != 0:
                # 若 zoompan 在極低資源失敗，退回穩健靜態幀 + 音訊封裝
                cmd_simple = [
                    ffmpeg_bin, "-y",
                    "-loop", "1", "-t", f"{clip_dur:.2f}", "-i", img_p,
                    "-i", aud_p,
                    "-vf", f"scale={width}:{height},format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
                    "-c:a", "aac", "-b:a", "128k",
                    "-shortest", "-movflags", "+faststart",
                    clip_p,
                ]
                r2 = subprocess.run(cmd_simple, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                if r2.returncode != 0:
                    raise RuntimeError(f"ffmpeg 場景合成失敗: {r2.stderr.decode('utf-8', 'ignore')[-200:]}")
            clip_paths.append(clip_p)

        concat_txt = os.path.join(job_dir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")

        final_mp4 = os.path.join(job_dir, "final_video.mp4")
        r_cat = subprocess.run(
            [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", "-movflags", "+faststart", final_mp4],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
        )
        if r_cat.returncode != 0:
            raise RuntimeError(f"ffmpeg 合併片段失敗: {r_cat.stderr.decode('utf-8', 'ignore')[-200:]}")
        return final_mp4

    # ------------------------------------------------------------------
    # 啟動與執行創作任務 (script / image / comic / voice / video)
    # ------------------------------------------------------------------
    def start_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(payload.get("kind") or "image").strip().lower()
        if kind not in ("script", "image", "comic", "voice", "video"):
            raise ValueError("kind 必須為 script / image / comic / voice / video")
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("請輸入創作主題、描述或配音文案")

        style = str(payload.get("style") or "anime").strip()
        if style not in CREATIVE_STYLES:
            style = "anime"
        aspect = str(payload.get("aspect") or ("16:9" if kind == "video" else "1:1")).strip()
        voice = str(payload.get("voice") or self.get_config()["default_voice"]).strip()
        rate = str(payload.get("rate") or "+0%").strip()
        script_format = str(payload.get("script_format") or "short_video").strip()

        job_id = f"cr_{uuid.uuid4().hex[:10]}"
        job = {
            "job_id": job_id,
            "kind": kind,
            "title": prompt[:28],
            "prompt": prompt,
            "style": style,
            "engine": "",
            "status": "running",
            "progress_pct": 8,
            "stage_text": "已排入多模態創作佇列，初始化 AI 引擎...",
            "script": {"aspect": aspect, "voice": voice, "rate": rate, "script_format": script_format},
            "outputs": {},
            "error_text": "",
            "created_at": time.time(),
        }
        self.db.upsert_creative_job(job)
        task = asyncio.create_task(self._run_job(job_id, payload))
        self._tasks[job_id] = task
        return job

    def _update_job(self, job_id: str, **fields):
        cur = self.db.get_creative_job(job_id)
        if not cur:
            return
        cur.update(fields)
        self.db.upsert_creative_job(cur)

    async def _plan_storyboard(self, prompt: str, count: int, kind_label: str) -> Tuple[Dict[str, Any], str]:
        sys_p = (
            f"你是專業的繁體中文{kind_label}導演與分鏡編劇。"
            f"請嚴格回傳純 JSON（不要其他多餘解說），格式如下：\n"
            "{\n"
            '  "title": "簡短吸睛的台灣繁體中文標題(12字內)",\n'
            '  "logline": "一句話故事大綱",\n'
            '  "characters": ["角色A設定", "角色B設定"],\n'
            '  "panels": [\n'
            '    {"index": 1, "shot": "特寫/中景/遠景", "visual_en": "vivid English prompt for AI image generator describing subject, action, lighting, camera", "dialogue": "台灣繁體中文對話或旁白(28字內)", "sfx": "2-4字漫畫狀聲詞或音效"}\n'
            "  ]\n"
            "}\n"
            f"panels 陣列必須剛好包含 {count} 格起承轉合完整內容。"
        )
        raw, eng = await self._call_llm(sys_p, prompt, max_tokens=950)
        parsed = _extract_json_object(raw)
        if parsed and isinstance(parsed.get("panels"), list) and len(parsed["panels"]) >= count:
            parsed["panels"] = parsed["panels"][:count]
            return parsed, eng

        # 結構化保底分鏡（確保離線或小模型未輸出合法 JSON 時仍可完整執行）
        stages = [
            ("起 · 遠景建立", "establishing wide shot, dramatic lighting", f"故事展開：{prompt[:22]}", "嗡嗡"),
            ("承 · 關鍵推進", "medium shot, dynamic action pose, expressive character", "突發關鍵轉折，系統與主角全力投入！", "刷！"),
            ("轉 · 高潮衝突", "dramatic close-up, intense glow, cinematic energy", "面對極限挑戰，最關鍵的一刻來臨！", "轟隆"),
            ("合 · 精彩收尾", "warm triumphant ending scene, soft sunset light", "任務圓滿達成，開啟全新篇章！", "叮噹"),
        ]
        return {
            "title": prompt[:14],
            "logline": prompt,
            "characters": ["主角", "智慧機櫃 AI 助手"],
            "panels": [
                {"index": i + 1, "shot": stages[i % 4][0], "visual_en": f"{prompt}, {stages[i % 4][1]}", "dialogue": stages[i % 4][2], "sfx": stages[i % 4][3]}
                for i in range(count)
            ],
        }, eng

    async def _run_job(self, job_id: str, payload: Dict[str, Any]):
        job = self.db.get_creative_job(job_id)
        if not job:
            return
        kind = job["kind"]
        prompt = job["prompt"]
        style = job["style"]
        aspect = str(payload.get("aspect") or ("16:9" if kind == "video" else "1:1"))
        sd_model = str(payload.get("sd_model") or self.get_config().get("default_sd_model") or "auto").strip()
        voice = str(payload.get("voice") or self.get_config()["default_voice"])
        rate = str(payload.get("rate") or "+0%")
        w, h = ASPECT_SIZES.get(aspect, (1024, 1024))
        jdir = self._job_dir(job_id)

        try:
            if kind == "script":
                self._update_job(job_id, progress_pct=25, stage_text="正在呼叫本地算力池（RTX 4070 / Xavier）撰寫完整分鏡腳本...")
                fmt = str(payload.get("script_format") or "short_video")
                panel_cnt = 4 if fmt in ("comic_4", "short_video") else 6
                lbl = "四格漫畫" if fmt == "comic_4" else ("YouTube / Reels 短片" if fmt == "short_video" else "動畫影集")
                sb, eng = await self._plan_storyboard(prompt, count=panel_cnt, kind_label=lbl)
                md_lines = [
                    f"# 🎬 {sb.get('title', prompt[:16])}",
                    f"\n> **故事大綱**：{sb.get('logline', prompt)}\n",
                    f"**角色設定**：{' · '.join(sb.get('characters') or [])}\n",
                    "## 分鏡表 (Storyboard)\n",
                ]
                for idx, p in enumerate(sb.get("panels") or [], 1):
                    md_lines.append(
                        f"### Scene {idx}（{p.get('shot', '中景')}）\n"
                        f"- **畫面 Prompt (EN)**：`{p.get('visual_en', '')}`\n"
                        f"- **對白／旁白**：{p.get('dialogue', '')}\n"
                        f"- **音效／狀聲詞**：{p.get('sfx', '')}\n"
                    )
                md_text = "\n".join(md_lines)
                with open(os.path.join(jdir, "script.md"), "w", encoding="utf-8") as f:
                    f.write(md_text)
                self._update_job(
                    job_id,
                    title=sb.get("title") or prompt[:20],
                    engine=eng,
                    status="completed",
                    progress_pct=100,
                    stage_text="分鏡腳本生成完成（可一鍵轉成四格漫畫、語音或有聲短片）",
                    script=sb,
                    outputs={"script_md": md_text, "download_file": "script.md"},
                )

            elif kind == "image":
                self._update_job(job_id, progress_pct=20, stage_text="正在將繁中靈感轉譯為高細節純英文攝影/繪圖提示詞...")
                raw_en, llm_eng = await self._call_llm(
                    (
                        "Convert the user's description into ONE vivid, natural English prompt for SDXL image generation "
                        "(30-60 words). Describe subject, expression, clothing, pose, setting, lighting, and camera framing. "
                        "STRICT RULES: Output ONLY plain English words; NEVER include Chinese/Japanese characters, "
                        "NEVER include meta words like 'REFERENCE IMAGE', 'TEMPLATE', 'USER PHOTO', or quotes."
                    ),
                    prompt,
                    max_tokens=130,
                )
                visual_en = _sanitize_english_prompt(raw_en) or _sanitize_english_prompt(prompt) or "cinematic portrait with natural soft lighting"
                preset_preview = self._resolve_sd_model_preset(sd_model, style)
                self._update_job(job_id, progress_pct=50, stage_text=f"正在透過本地高畫質生圖池（{preset_preview}）生成圖片...")
                img_bytes, img_eng = await self._generate_image_bytes(
                    prompt, visual_en, style, w, h, caption=prompt[:36], sd_model=sd_model
                )
                fn = "artwork.png"
                with open(os.path.join(jdir, fn), "wb") as f:
                    f.write(img_bytes)
                self._update_job(
                    job_id,
                    engine=f"{llm_eng} + {img_eng}",
                    status="completed",
                    progress_pct=100,
                    stage_text=f"圖片生成完成（{w}×{h} PNG）",
                    script={"visual_en": visual_en, "width": w, "height": h, "sd_model": sd_model},
                    outputs={"image_file": fn, "width": w, "height": h, "visual_en": visual_en},
                )
                await self._release_local_sd_vram()

            elif kind == "comic":
                self._update_job(job_id, progress_pct=15, stage_text="Step 1/3：AI 編劇正在規劃起承轉合四格漫畫分鏡與對白...")
                sb, llm_eng = await self._plan_storyboard(prompt, count=4, kind_label="四格漫畫")
                panels = sb.get("panels") or []
                panel_bytes_list: List[bytes] = []
                panel_files: List[str] = []
                img_eng_used = ""
                for idx, p in enumerate(panels[:4]):
                    self._update_job(job_id, progress_pct=25 + idx * 15, stage_text=f"Step 2/3：正在繪製第 {idx + 1} / 4 格漫畫畫面...")
                    pb, img_eng_used = await self._generate_image_bytes(
                        prompt,
                        p.get("visual_en") or prompt,
                        style,
                        768,
                        768,
                        caption="",
                        seed=random.randint(100, 999999),
                        sd_model=sd_model,
                    )
                    pfn = f"panel_{idx + 1}.png"
                    with open(os.path.join(jdir, pfn), "wb") as f:
                        f.write(pb)
                    panel_bytes_list.append(pb)
                    panel_files.append(pfn)

                self._update_job(job_id, progress_pct=88, stage_text="Step 3/3：正在進行漫畫分格框線、SFX 與繁中對話氣泡排版...")
                comic_png = self._compose_comic_page(sb.get("title") or prompt[:16], panel_bytes_list, panels)
                with open(os.path.join(jdir, "comic_page.png"), "wb") as f:
                    f.write(comic_png)
                self._update_job(
                    job_id,
                    title=sb.get("title") or prompt[:20],
                    engine=f"{llm_eng} + {img_eng_used}",
                    status="completed",
                    progress_pct=100,
                    stage_text="四格漫畫生成與對話排版完成（1280×1500 PNG）",
                    script=sb,
                    outputs={"comic_file": "comic_page.png", "panel_files": panel_files},
                )
                await self._release_local_sd_vram()

            elif kind == "voice":
                expand = bool(payload.get("expand_script", False))
                spoken_text = prompt
                llm_eng = "direct"
                if expand:
                    self._update_job(job_id, progress_pct=25, stage_text="正在以 AI 潤飾並撰寫口播旁白文稿...")
                    txt, llm_eng = await self._call_llm(
                        "你是專業台灣配音播報稿編劇。請將使用者主題寫成一段自然流暢、約 80-150 字的台灣繁體中文口播旁白，僅輸出可朗讀正文，不要加標題或括號註解。",
                        prompt,
                        max_tokens=300,
                    )
                    if txt:
                        spoken_text = txt
                self._update_job(job_id, progress_pct=55, stage_text=f"正在以神經語音引擎（{voice}）合成高音質配音...")
                out_path, dur, tts_eng = await self._synthesize_voice(spoken_text, os.path.join(jdir, "voiceover.mp3"), voice=voice, rate=rate)
                fn = os.path.basename(out_path)
                self._update_job(
                    job_id,
                    engine=f"{llm_eng} + {tts_eng}",
                    status="completed",
                    progress_pct=100,
                    stage_text=f"語音配音合成完成（約 {dur} 秒）",
                    script={"spoken_text": spoken_text, "voice": voice, "rate": rate},
                    outputs={"audio_file": fn, "duration_secs": dur, "spoken_text": spoken_text},
                )

            elif kind == "video":
                vw, vh = ASPECT_SIZES.get(aspect, (1280, 720))
                scene_cnt = 3
                self._update_job(job_id, progress_pct=12, stage_text="Step 1/4：AI 導演正在規劃 3 幕短片分鏡與繁中旁白...")
                sb, llm_eng = await self._plan_storyboard(prompt, count=scene_cnt, kind_label="有聲短影片")
                panels = sb.get("panels") or []

                frame_paths: List[str] = []
                audio_specs: List[Tuple[str, float]] = []
                img_eng_used = ""
                tts_eng_used = ""

                for idx, p in enumerate(panels[:scene_cnt]):
                    self._update_job(job_id, progress_pct=22 + idx * 18, stage_text=f"Step 2/4：繪製第 {idx + 1}/{scene_cnt} 幕畫面並合成旁白語音...")
                    raw_img, img_eng_used = await self._generate_image_bytes(
                        prompt,
                        p.get("visual_en") or prompt,
                        style,
                        vw,
                        vh,
                        caption="",
                        seed=random.randint(100, 999999),
                        sd_model=sd_model,
                    )
                    sub_img = self._burn_subtitle_frame(raw_img, sb.get("title") or "", p.get("dialogue") or "", idx + 1, scene_cnt, vw, vh)
                    fp = os.path.join(jdir, f"scene_{idx + 1}.png")
                    with open(fp, "wb") as f:
                        f.write(sub_img)
                    frame_paths.append(fp)

                    ap, dur, tts_eng_used = await self._synthesize_voice(
                        p.get("dialogue") or prompt[:40],
                        os.path.join(jdir, f"scene_{idx + 1}.mp3"),
                        voice=voice,
                        rate=rate,
                    )
                    audio_specs.append((ap, dur))

                self._update_job(job_id, progress_pct=82, stage_text="Step 3/4：正在使用 Pi 4 ffmpeg 執行 Ken Burns 運鏡與 H.264 音畫封裝...")
                loop = asyncio.get_running_loop()
                final_mp4 = await loop.run_in_executor(None, self._assemble_video_mp4, jdir, frame_paths, audio_specs, vw, vh)
                total_dur = round(sum(d + 0.4 for _, d in audio_specs), 1)

                self._update_job(
                    job_id,
                    title=sb.get("title") or prompt[:20],
                    engine=f"{llm_eng} + {img_eng_used} + {tts_eng_used} + ffmpeg",
                    status="completed",
                    progress_pct=100,
                    stage_text=f"有聲短片製作完成（{vw}×{vh} H.264 MP4 · 約 {total_dur} 秒）",
                    script=sb,
                    outputs={
                        "video_file": os.path.basename(final_mp4),
                        "poster_file": "scene_1.png",
                        "duration_secs": total_dur,
                        "width": vw,
                        "height": vh,
                    },
                )
                await self._release_local_sd_vram()
        except Exception as e:
            logger.exception("Creative job %s failed", job_id)
            self._update_job(job_id, status="failed", error_text=str(e), stage_text=f"生成失敗：{e}")
        finally:
            self._tasks.pop(job_id, None)
