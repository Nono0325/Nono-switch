# ==============================================================================
#  Rack Master v6.0 - 隔離式 YOLOv8 電腦視覺邊緣代理 (CV Micro-Agent)
#  可於安裝 ultralytics 後直接載入 yolov8n.pt，無套件時提供標準健康與模擬推論接口
# ==============================================================================

import os
import time
from fastapi import FastAPI

app = FastAPI(title="Rack Master Isolated CV Agent (YOLOv8)")
MODEL_NAME = os.environ.get("YOLO_MODEL", "yolov8n.pt")


@app.get("/health")
def health():
    has_yolo = False
    try:
        import ultralytics  # noqa: F401
        has_yolo = True
    except Exception:
        pass
    return {"ok": True, "service": "cv_yolov8", "model": MODEL_NAME, "ultralytics_ready": has_yolo, "ts": time.time()}
