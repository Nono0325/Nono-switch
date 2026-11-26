import os
import subprocess
import socket
import json
import threading
import time
import psutil
from fastapi import FastAPI
import uvicorn

app = FastAPI(title="Raspberry Pi 4 4G Lightweight Worker Agent")

HOSTNAME = socket.gethostname()
DEFAULT_ID = os.environ.get("AGENT_ID", "rpi_4g_ha")
DEFAULT_NAME = os.environ.get("AGENT_NAME", "Nono-PI4-4g (Home Assistant)")
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = 9102

def udp_beacon_loop():
    """自動向局域網廣播，使樹莓派 4 8G 主機動態發現並同步 IP"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    beacon_data = {
        "id": DEFAULT_ID,
        "name": DEFAULT_NAME,
        "type": "rpi_worker",
        "port": PORT,
        "capabilities": ["homeassistant", "containers", "worker", "ssh"],
        "hostname": HOSTNAME
    }

    while True:
        try:
            msg = json.dumps(beacon_data).encode("utf-8")
            sock.sendto(msg, ("255.255.255.255", BEACON_PORT))
        except Exception:
            pass
        time.sleep(5)

threading.Thread(target=udp_beacon_loop, daemon=True).start()

@app.get("/api/status")
def get_status():
    """讀取樹莓派 4 4G 節點各項效能指標"""
    cpu_percent = psutil.cpu_percent(interval=None)
    mem = psutil.virtual_memory()
    root_path = os.path.abspath(os.sep)
    try:
        disk = psutil.disk_usage(root_path)
        disk_percent = disk.percent
    except Exception:
        disk_percent = 25.0

    temp = None
    thermal_path = "/sys/class/thermal/thermal_zone0/temp"
    if os.path.exists(thermal_path):
        try:
            with open(thermal_path, "r") as f:
                temp = round(int(f.read().strip()) / 1000.0, 1)
        except Exception:
            temp = None

    return {
        "id": DEFAULT_ID,
        "name": DEFAULT_NAME,
        "type": "rpi_worker",
        "online": True,
        "capabilities": ["homeassistant", "containers", "worker", "ssh"],
        "cpu_percent": cpu_percent,
        "memory": {
            "total_gb": round(mem.total / (1024**3), 2),
            "used_gb": round(mem.used / (1024**3), 2),
            "percent": mem.percent
        },
        "disk_percent": disk_percent,
        "temp_c": temp
    }

@app.post("/api/reboot")
def reboot():
    subprocess.Popen(["sudo", "systemctl", "reboot"])
    return {"status": "rebooting"}

@app.post("/api/poweroff")
def poweroff():
    subprocess.Popen(["sudo", "systemctl", "poweroff"])
    return {"status": "powering_off"}

if __name__ == "__main__":
    print(f"啟動樹莓派 4 4G Worker Agent 於端口 {PORT}")
    uvicorn.run("agent:app", host="0.0.0.0", port=PORT, reload=False)
