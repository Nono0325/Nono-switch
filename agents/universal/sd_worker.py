# ==============================================================================
#  Rack Master v6.2 - RTX 4070 100% 本地無浮水印 AI 繪圖引擎 (SDXL-Turbo Worker)
#  特性：
#    - 100% 本地開源 SDXL-Turbo (fp16)，零浮水印、零外洩、不限次數、單張 ~1.2s
#    - 相容 Automatic1111 POST /sdapi/v1/txt2img 介面，Pi 4 創作工廠原生直連
#    - 智慧顯存協調：出圖前若顯存不足自動向本機 Ollama 借出顯存；閒置 60s 自動釋放回 0MB
#    - 支援 Windows pythonw.exe 無黑窗背景常駐與開機自啟
# ==============================================================================

import io
import os
import gc
import sys
import time
import base64
import threading
import urllib.request
import json
from typing import Optional

# Windows pythonw.exe 無主控台保護
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import torch
import uvicorn
from PIL import Image
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

MODEL_ID = os.environ.get("SD_MODEL_ID", "stabilityai/sdxl-turbo")
PORT = int(os.environ.get("SD_WORKER_PORT", "7860"))
IDLE_UNLOAD_SECS = int(os.environ.get("SD_IDLE_UNLOAD_SECS", "60"))
OLLAMA_LOCAL = os.environ.get("OLLAMA_LOCAL_URL", "http://127.0.0.1:11434")

app = FastAPI(title="Rack Master Local SDXL-Turbo Worker", version="6.2.0")

_lock = threading.Lock()
_pipe = None
_last_used_ts = 0.0
_total_generated = 0


def _free_vram_mb() -> int:
    if not torch.cuda.is_available():
        return 0
    free_b, _ = torch.cuda.mem_get_info()
    return int(free_b // (1024 * 1024))


def _ask_ollama_yield_vram():
    """若目前顯存不足以載入 SDXL-Turbo (~6.5GB)，先禮貌通知本機 Ollama 暫時釋放顯存"""
    if _free_vram_mb() >= 6800:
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
        time.sleep(0.6)
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _unload_pipe_locked():
    global _pipe
    if _pipe is not None:
        ref = _pipe
        _pipe = None
        del ref
        gc.collect()
        if torch.cuda.is_available():
            try:
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
            except Exception:
                pass


def _ensure_pipe_locked():
    global _pipe, _last_used_ts
    if _pipe is not None:
        _last_used_ts = time.time()
        return _pipe

    from diffusers import AutoPipelineForText2Image

    _ask_ollama_yield_vram()
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    pipe = AutoPipelineForText2Image.from_pretrained(
        MODEL_ID,
        torch_dtype=dtype,
        variant="fp16" if dtype == torch.float16 else None,
        use_safetensors=True,
    )
    if torch.cuda.is_available():
        pipe.to("cuda")
        try:
            pipe.enable_vae_slicing()
        except Exception:
            pass
    _pipe = pipe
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
    steps: int = 4
    seed: Optional[int] = None


def _pick_turbo_native_size(req_w: int, req_h: int):
    """SDXL-Turbo 最佳原生出圖比例（避免多頭畸變並保持 1.2s 極速），再高品質等比放大"""
    ratio = req_w / max(1, req_h)
    if ratio >= 1.35:
        return 768, 512
    if ratio <= 0.75:
        return 512, 768
    return 512, 512


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "model": MODEL_ID,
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
    gen_w, gen_h = _pick_turbo_native_size(req.width, req.height)
    # SDXL-Turbo 專為 1~4 步 distillation 訓練，4 步畫質最佳且 guidance_scale=0.0
    steps = max(1, min(6, int(req.steps) if req.steps <= 6 else 4))
    seed = int(req.seed) if (req.seed is not None and int(req.seed) >= 0) else int(time.time() * 1000) % 2147483647

    with _lock:
        pipe = _ensure_pipe_locked()
        device = "cuda" if torch.cuda.is_available() else "cpu"
        generator = torch.Generator(device=device).manual_seed(seed)
        with torch.inference_mode():
            out = pipe(
                prompt=prompt,
                num_inference_steps=steps,
                guidance_scale=0.0,
                width=gen_w,
                height=gen_h,
                generator=generator,
            )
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
            "model": MODEL_ID,
            "seed": seed,
            "steps": steps,
            "native_size": f"{gen_w}x{gen_h}",
            "output_size": f"{img.width}x{img.height}",
            "elapsed_secs": dt,
        }),
    }


if __name__ == "__main__":
    threading.Thread(target=_idle_watchdog, daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=PORT, reload=False, log_config=None)
