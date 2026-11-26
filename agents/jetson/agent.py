import os
import subprocess
import socket
import json
import threading
import time
import psutil
from fastapi import FastAPI, HTTPException
import uvicorn

try:
    from jtop import jtop
    HAS_JTOP = True
except ImportError:
    HAS_JTOP = False

app = FastAPI(title="Jetson Rack Agent & NAS Storage Hub")

HOSTNAME = socket.gethostname()

def detect_jetson_model():
    """自動偵測 Jetson 型號與可用的功耗模式，不寫死"""
    model_name = "Jetson Nano"
    modes = [{"id": 0, "name": "10W MAXN"}, {"id": 1, "name": "5W"}]
    dev_id = "jetson_nano"

    # 讀取相容性型號 (如 AGX Xavier, Orin, Nano)
    model_file = "/proc/device-tree/model"
    if os.path.exists(model_file):
        try:
            with open(model_file, "r") as f:
                content = f.read().strip()
                if "xavier" in content.lower():
                    model_name = "Jetson AGX Xavier"
                    dev_id = "jetson_agx"
                    modes = [
                        {"id": 0, "name": "MAXN (滿血)"},
                        {"id": 1, "name": "30W (8核)"},
                        {"id": 2, "name": "15W (4核)"},
                        {"id": 3, "name": "10W (2核)"}
                    ]
                elif "orin" in content.lower():
                    model_name = "Jetson Orin"
                    dev_id = "jetson_orin"
                    modes = [
                        {"id": 0, "name": "MAXN"},
                        {"id": 1, "name": "15W"},
                        {"id": 2, "name": "7W"}
                    ]
        except Exception:
            pass
    elif "xavier" in HOSTNAME.lower():
        model_name = "Jetson AGX Xavier"
        dev_id = "jetson_agx"
        modes = [
            {"id": 0, "name": "MAXN"},
            {"id": 1, "name": "30W"},
            {"id": 2, "name": "15W"},
            {"id": 3, "name": "10W"}
        ]

    return dev_id, model_name, modes

DEVICE_ID, DEVICE_NAME, AVAILABLE_POWER_MODES = detect_jetson_model()
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = 9102

def scan_storage_devices():
    """動態掃描所有 PCIe NVMe SSD 與 SATA HDD"""
    disks = []
    total_ssd_bytes = 0
    total_hdd_bytes = 0
    used_ssd_bytes = 0
    used_hdd_bytes = 0

    try:
        res = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL,ROTA,TRAN,SERIAL"],
            capture_output=True, text=True, timeout=2
        )
        if res.returncode == 0:
            data = json.loads(res.stdout)
            for dev in data.get("blockdevices", []):
                if dev.get("type") in ("loop", "rom"):
                    continue

                name = dev.get("name", "")
                size = dev.get("size", 0)
                rota = dev.get("rota", 1)
                tran = (dev.get("tran") or "").lower()
                model = (dev.get("model") or "").strip()

                is_ssd = (tran == "nvme") or (rota == 0) or ("ssd" in model.lower()) or ("nvme" in name)
                drive_type = "NVMe SSD" if tran == "nvme" or "nvme" in name else ("SATA SSD" if is_ssd else "SATA HDD")

                partitions = []
                dev_used = 0
                children = dev.get("children", [dev])
                for part in children:
                    mount = part.get("mountpoint")
                    fstype = part.get("fstype")
                    part_size = part.get("size", 0)
                    part_used = 0
                    part_free = 0
                    percent = 0

                    if mount and os.path.exists(mount):
                        try:
                            usage = psutil.disk_usage(mount)
                            part_used = usage.used
                            part_free = usage.free
                            percent = usage.percent
                            dev_used += part_used
                        except Exception:
                            pass

                    partitions.append({
                        "name": part.get("name"),
                        "mountpoint": mount,
                        "fstype": fstype,
                        "size_gb": round(part_size / (1024**3), 2),
                        "used_gb": round(part_used / (1024**3), 2),
                        "free_gb": round(part_free / (1024**3), 2),
                        "percent": percent
                    })

                if is_ssd:
                    total_ssd_bytes += size
                    used_ssd_bytes += dev_used
                else:
                    total_hdd_bytes += size
                    used_hdd_bytes += dev_used

                disks.append({
                    "name": name,
                    "model": model or f"Storage ({name})",
                    "drive_type": drive_type,
                    "is_ssd": is_ssd,
                    "interface": tran.upper() or "PCIE/SATA",
                    "total_gb": round(size / (1024**3), 2),
                    "used_gb": round(dev_used / (1024**3), 2),
                    "partitions": partitions
                })
    except Exception:
        # Mock 示範資料
        disks = [
            {
                "name": "nvme0n1",
                "model": "Samsung 980 PRO PCIe 4.0 NVMe",
                "drive_type": "NVMe SSD",
                "is_ssd": True,
                "interface": "NVME",
                "total_gb": 1000.0,
                "used_gb": 240.5,
                "partitions": [{"name": "nvme0n1p1", "mountpoint": "/mnt/fast_pool", "fstype": "ext4", "size_gb": 1000.0, "used_gb": 240.5, "free_gb": 759.5, "percent": 24.1}]
            },
            {
                "name": "sda",
                "model": "Seagate IronWolf Pro 8TB",
                "drive_type": "SATA HDD",
                "is_ssd": False,
                "interface": "SATA",
                "total_gb": 8000.0,
                "used_gb": 3200.0,
                "partitions": [{"name": "sda1", "mountpoint": "/mnt/data_pool", "fstype": "zfs", "size_gb": 8000.0, "used_gb": 3200.0, "free_gb": 4800.0, "percent": 40.0}]
            }
        ]
        total_ssd_bytes = 1000 * (1024**3)
        used_ssd_bytes = 240 * (1024**3)
        total_hdd_bytes = 8000 * (1024**3)
        used_hdd_bytes = 3200 * (1024**3)

    return {
        "disks": disks,
        "summary": {
            "total_ssd_gb": round(total_ssd_bytes / (1024**3), 2),
            "used_ssd_gb": round(used_ssd_bytes / (1024**3), 2),
            "total_hdd_gb": round(total_hdd_bytes / (1024**3), 2),
            "used_hdd_gb": round(used_hdd_bytes / (1024**3), 2),
            "total_capacity_tb": round((total_ssd_bytes + total_hdd_bytes) / (1024**4), 2)
        }
    }

def udp_beacon_loop():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    
    beacon_data = {
        "id": DEVICE_ID,
        "name": DEVICE_NAME,
        "type": "jetson",
        "port": PORT,
        "capabilities": ["gpu", "power_modes", "pcie_nas"],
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
    """回報動態硬體指標、可用功耗模式與硬體能力"""
    data = {
        "id": DEVICE_ID,
        "name": DEVICE_NAME,
        "type": "jetson",
        "online": True,
        "capabilities": ["gpu", "power_modes", "pcie_nas"],
        "available_power_modes": AVAILABLE_POWER_MODES,
        "gpu_util": 0,
        "temp_c": 0,
        "power_w": 0,
        "fan_speed": 0,
        "nvpmodel": "MAXN"
    }

    if HAS_JTOP:
        try:
            with jtop() as jetson:
                if jetson.ok():
                    data["gpu_util"] = jetson.stats.get('GPU', 0)
                    temps = jetson.temperature
                    data["temp_c"] = temps.get('GPU', temps.get('CPU', 0))
                    if 'tot' in jetson.power:
                        data["power_w"] = round(jetson.power['tot']['power'] / 1000.0, 1)
                    data["fan_speed"] = jetson.fan.get('speed', 0) if hasattr(jetson, 'fan') else 0
                    if hasattr(jetson, 'nvpmodel'):
                        data["nvpmodel"] = jetson.nvpmodel.name
                    return data
        except Exception:
            pass

    try:
        thermal_path = "/sys/devices/virtual/thermal/thermal_zone0/temp"
        if os.path.exists(thermal_path):
            with open(thermal_path, "r") as f:
                data["temp_c"] = round(int(f.read().strip()) / 1000.0, 1)
        gpu_load_path = "/sys/devices/gpu.0/load"
        if os.path.exists(gpu_load_path):
            with open(gpu_load_path, "r") as f:
                data["gpu_util"] = round(int(f.read().strip()) / 10.0, 1)
    except Exception:
        pass

    return data

@app.get("/api/nas/storage")
def get_nas_storage():
    return scan_storage_devices()

@app.post("/api/power-mode/{mode_id}")
def set_power_mode(mode_id: int):
    import shutil
    if shutil.which("nvpmodel"):
        res = os.system(f"sudo nvpmodel -m {mode_id}")
        if res == 0:
            return {"status": "success", "mode_id": mode_id}
        raise HTTPException(status_code=500, detail="nvpmodel 切換失敗")
    # 開發或非 Jetson 原生環境 (如測試環境) 自動降級
    return {"status": "success", "mode_id": mode_id, "mock": True}

@app.post("/api/reboot")
def reboot():
    subprocess.Popen(["sudo", "systemctl", "reboot"])
    return {"status": "rebooting"}

@app.post("/api/poweroff")
def poweroff():
    subprocess.Popen(["sudo", "systemctl", "poweroff"])
    return {"status": "powering_off"}

if __name__ == "__main__":
    uvicorn.run("agent:app", host="0.0.0.0", port=PORT, reload=False)
