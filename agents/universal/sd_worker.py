# ==============================================================================
#  Rack Master v6.3 - 跨平台高畫質本地無浮水印 AI 繪圖引擎 (RTX 4070 + Jetson AGX Xavier)
#  支援多模型自動熱切換、原生 1024px 高解析度、DPM++ SDE Karras 與負面提示詞 (Negative Prompt)：
#    - realvis_v5     : SG161222/RealVisXL_V5.0_Lightning (寫實人像/攝影旗艦, 6步, CFG 2.0)
#    - dreamshaper_xl : Lykon/dreamshaper-xl-v2-turbo     (動漫/漫畫/賽博龐克旗艦, 7步, CFG 2.0)
#    - sdxl_turbo     : stabilityai/sdxl-turbo            (極速草圖模式, 4步, CFG 0.0)
#  特性：
#    - 自動偵測 Windows RTX 4070 / Linux ARM64 Jetson AGX Xavier (16GB Unified RAM)
#    - 智慧顯存協調：出圖前向本機 Ollama 借出顯存；完圖／閒置自動直接釋放 CUDA 參照 (無死鎖)
# ==============================================================================

import io
import os
import gc
import sys
import json
import time
import base64
import platform
import threading
import urllib.request
from typing import Optional, Dict, Any

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import torch
import uvicorn
from PIL import Image
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

IS_ARM64 = platform.machine().lower() in ("aarch64", "arm64")
LOW_MEM_MODE = os.environ.get("SD_LOW_MEM", "1" if IS_ARM64 else "0") == "1"

PORT = int(os.environ.get("SD_WORKER_PORT", "7860"))
IDLE_UNLOAD_SECS = int(os.environ.get("SD_IDLE_UNLOAD_SECS", "60"))
OLLAMA_LOCAL = os.environ.get("OLLAMA_LOCAL_URL", "http://127.0.0.1:11435" if IS_ARM64 else "http://127.0.0.1:11434")
DEFAULT_PRESET = os.environ.get("SD_DEFAULT_PRESET", "realvis_v5")

MODEL_PRESETS: Dict[str, Dict[str, Any]] = {
    "realvis_v5": {
        "repo": "SG161222/RealVisXL_V5.0_Lightning",
        "label": "RealVisXL V5.0 Lightning (寫實人像旗艦)",
        "steps": 6,
        "cfg": 2.0,
        "scheduler": "dpm_sde_karras",
        "native_sq": (896, 896) if LOW_MEM_MODE else (1024, 1024),
        "native_land": (1024, 640) if LOW_MEM_MODE else (1152, 768),
        "native_port": (640, 1024) if LOW_MEM_MODE else (768, 1152),
    },
    "dreamshaper_xl": {
        "repo": "Lykon/dreamshaper-xl-v2-turbo",
        "label": "DreamShaper XL v2 Turbo (動漫插畫旗艦)",
        "steps": 7,
        "cfg": 2.0,
        "scheduler": "dpm_sde_karras",
        "native_sq": (896, 896) if LOW_MEM_MODE else (1024, 1024),
        "native_land": (1024, 640) if LOW_MEM_MODE else (1152, 768),
        "native_port": (640, 1024) if LOW_MEM_MODE else (768, 1152),
    },
    "sdxl_turbo": {
        "repo": "stabilityai/sdxl-turbo",
        "label": "SDXL-Turbo (極速模式)",
        "steps": 4,
        "cfg": 0.0,
        "scheduler": "default",
        "native_sq": (512, 512),
        "native_land": (768, 512),
        "native_port": (512, 768),
    },
}

DEFAULT_NEGATIVE_PROMPT = (
    "lowres, worst quality, low quality, bad anatomy, bad hands, extra fingers, missing fingers, "
    "deformed face, distorted eyes, ugly, blurry, plastic skin, doll-like, watermark, text, logo, signature, cropped"
)

app = FastAPI(title="Rack Master HD Local SDXL Worker", version="6.3.0")

_lock = threading.Lock()
_pipe = None
_loaded_preset = ""
_last_used_ts = 0.0
_total_generated = 0


def _free_vram_mb() -> int:
    if not torch.cuda.is_available():
        return 0
    try:
        free_b, _ = torch.cuda.mem_get_info()
        return int(free_b // (1024 * 1024))
    except Exception:
        return 0


def _ask_ollama_yield_vram():
    """若顯存不足以載入 SDXL (~6.8GB)，通知本機 Ollama 暫時釋放顯存"""
    if _free_vram_mb() >= 7200:
        return
    try:
        req = urllib.request.Request(f"{OLLAMA_LOCAL}/api/ps", method="GET")
        with urllib.request.urlopen(req, timeout=2.5) as r:
            models = json.loads(r.read().decode("utf-8")).get("models") or []
        for m in models:
            mname = m.get("name") or m.get("model")
            if not mname:
                continue
            body = json.dumps({"model": mname, "keep_alive": 0}).encode("utf-8")
            u_req = urllib.request.Request(
                f"{OLLAMA_LOCAL}/api/generate",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(u_req, timeout=5.0):
                    pass
            except Exception:
                pass
        time.sleep(0.8)
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _unload_pipe_locked():
    global _pipe, _loaded_preset
    if _pipe is not None:
        ref = _pipe
        _pipe = None
        _loaded_preset = ""
        del ref
        gc.collect()
        if torch.cuda.is_available():
            try:
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
            except Exception:
                pass


def _resolve_preset(preset_req: Optional[str]) -> str:
    p = (preset_req or "").strip().lower()
    if p in MODEL_PRESETS:
        return p
    return DEFAULT_PRESET if DEFAULT_PRESET in MODEL_PRESETS else "realvis_v5"


def _ensure_pipe_locked(preset_key: str):
    global _pipe, _loaded_preset, _last_used_ts
    if _pipe is not None and _loaded_preset == preset_key:
        _last_used_ts = time.time()
        return _pipe

    # 切換模型前先徹底釋放舊模型 CUDA 記憶體
    if _pipe is not None:
        _unload_pipe_locked()

    from diffusers import StableDiffusionXLPipeline, DPMSolverSinglestepScheduler

    spec = MODEL_PRESETS[preset_key]
    _ask_ollama_yield_vram()
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    kwargs: Dict[str, Any] = {"torch_dtype": dtype, "use_safetensors": True}
    if dtype == torch.float16:
        kwargs["variant"] = "fp16"

    try:
        pipe = StableDiffusionXLPipeline.from_pretrained(spec["repo"], local_files_only=True, **kwargs)
    except Exception:
        pipe = StableDiffusionXLPipeline.from_pretrained(spec["repo"], **kwargs)

    if spec.get("scheduler") == "dpm_sde_karras":
        try:
            pipe.scheduler = DPMSolverSinglestepScheduler.from_config(
                pipe.scheduler.config,
                use_karras_sigmas=True,
            )
        except Exception:
            pass

    if torch.cuda.is_available():
        pipe.to("cuda")
        try:
            pipe.enable_vae_slicing()
            if LOW_MEM_MODE:
                pipe.enable_attention_slicing("auto")
                pipe.enable_vae_tiling()
        except Exception:
            pass

    _pipe = pipe
    _loaded_preset = preset_key
    _last_used_ts = time.time()
    return _pipe


def _idle_watchdog():
    while True:
        time.sleep(10)
        try:
            with _lock:
                if _pipe is not None and (time.time() - _last_used_ts) > IDLE_UNLOAD_SECS:
                    _unload_pipe_locked()
        except Exception:
            pass


class Txt2ImgRequest(BaseModel):
    prompt: str
    negative_prompt: str = ""
    width: int = 1024
    height: int = 1024
    steps: Optional[int] = None
    cfg_scale: Optional[float] = None
    seed: Optional[int] = None
    model_preset: Optional[str] = None
    model: Optional[str] = None


def _pick_native_size(spec: Dict[str, Any], req_w: int, req_h: int):
    ratio = req_w / max(1, req_h)
    if ratio >= 1.25:
        return spec["native_land"]
    if ratio <= 0.80:
        return spec["native_port"]
    return spec["native_sq"]


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "version": "6.3.0",
        "arch": platform.machine(),
        "low_mem_mode": LOW_MEM_MODE,
        "default_preset": DEFAULT_PRESET,
        "loaded_preset": _loaded_preset or None,
        "available_presets": {k: v["label"] for k, v in MODEL_PRESETS.items()},
        "cuda": torch.cuda.is_available(),
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        "loaded": _pipe is not None,
        "vram_free_mb": _free_vram_mb(),
        "total_generated": _total_generated,
    }


@app.post("/api/unload")
def unload_now():
    with _lock:
        _unload_pipe_locked()
    return {"ok": True, "loaded": False, "vram_free_mb": _free_vram_mb()}


@app.post("/sdapi/v1/txt2img")
def txt2img(req: Txt2ImgRequest):
    global _last_used_ts, _total_generated
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt required")

    t0 = time.time()
    preset_key = _resolve_preset(req.model_preset or req.model)
    spec = MODEL_PRESETS[preset_key]
    gen_w, gen_h = _pick_native_size(spec, req.width, req.height)
    steps = int(req.steps) if (req.steps and 1 <= int(req.steps) <= 30) else int(spec["steps"])
    cfg = float(req.cfg_scale) if (req.cfg_scale is not None) else float(spec["cfg"])
    neg = (req.negative_prompt or "").strip() or (DEFAULT_NEGATIVE_PROMPT if cfg > 0.1 else "")
    seed = int(req.seed) if (req.seed is not None and int(req.seed) >= 0) else int(time.time() * 1000) % 2147483647

    with _lock:
        pipe = _ensure_pipe_locked(preset_key)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        generator = torch.Generator(device=device).manual_seed(seed)
        call_kwargs: Dict[str, Any] = {
            "prompt": prompt,
            "num_inference_steps": steps,
            "guidance_scale": cfg,
            "width": gen_w,
            "height": gen_h,
            "generator": generator,
        }
        if cfg > 0.1 and neg:
            call_kwargs["negative_prompt"] = neg
        with torch.inference_mode():
            out = pipe(**call_kwargs)
        img: Image.Image = out.images[0].convert("RGB")
        if req.width > 0 and req.height > 0 and (img.width != req.width or img.height != req.height):
            img = img.resize((min(1536, req.width), min(1536, req.height)), Image.Resampling.LANCZOS)
        _last_used_ts = time.time()
        _total_generated += 1

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    dt = round(time.time() - t0, 2)
    return {
        "images": [b64],
        "info": json.dumps({
            "preset": preset_key,
            "model": spec["repo"],
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "native_size": f"{gen_w}x{gen_h}",
            "output_size": f"{img.width}x{img.height}",
            "elapsed_secs": dt,
        }),
    }


if __name__ == "__main__":
    threading.Thread(target=_idle_watchdog, daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=PORT, reload=False, log_config=None)
