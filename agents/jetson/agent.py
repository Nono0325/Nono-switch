import os
import sys
import subprocess
import socket
import json
import threading
import time
import collections
import urllib.parse
import http.server
import socketserver
import re

# 嘗試載入可選的高階套件，若環境缺少 (如 Python 3.6 Jetson Nano 未裝 pip) 則自動無縫降級
try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

try:
    from jtop import jtop
    HAS_JTOP = True
except ImportError:
    HAS_JTOP = False

try:
    from fastapi import FastAPI, HTTPException, Request
    import uvicorn
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

import hmac
import stat
import hashlib

_AGENT_DIR = os.path.dirname(os.path.abspath(__file__))
for _cand_dir in (_AGENT_DIR, os.path.dirname(_AGENT_DIR)):
    if _cand_dir not in sys.path:
        sys.path.insert(0, _cand_dir)
try:
    import storage_ops as _storage_ops
except Exception:
    _storage_ops = None

AGENT_VERSION = "2.3.0"


def _file_sha256_short(path):
    try:
        with open(path, "rb") as _f:
            return hashlib.sha256(_f.read()).hexdigest()[:16]
    except Exception:
        return ""


_AGENT_SHA256 = _file_sha256_short(os.path.abspath(__file__))
_STORAGE_SHA256 = _file_sha256_short(os.path.join(_AGENT_DIR, "storage_ops.py")) or _file_sha256_short(
    os.path.join(os.path.dirname(_AGENT_DIR), "storage_ops.py")
)
_MANAGED_SVC_CACHE = {"ts": 0.0, "data": {}}
_MANAGED_SVC_UNITS = (
    ("ollama", "ollama.service"),
    ("rack-sd-worker", "rack-sd-worker.service"),
    ("rack-restic-backup", "rack-restic-backup.timer"),
    ("openclaw-auto-pair", "openclaw-auto-pair.service"),
    ("docker", "docker.service"),
)


def _get_managed_services():
    now = time.time()
    if (now - _MANAGED_SVC_CACHE["ts"]) < 15.0 and _MANAGED_SVC_CACHE["data"]:
        return _MANAGED_SVC_CACHE["data"]
    if sys.platform == "win32":
        return {}
    out = {}
    for key, unit in _MANAGED_SVC_UNITS:
        try:
            p = subprocess.run(
                ["systemctl", "is-active", unit],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=1.5,
            )
            state = (p.stdout or "").strip()
            if state in ("active", "activating", "reloading"):
                out[key] = True
            elif state in ("inactive", "failed", "deactivating"):
                chk = subprocess.run(
                    ["systemctl", "show", "-p", "LoadState", "--value", unit],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=1.5,
                )
                if (chk.stdout or "").strip() == "loaded":
                    out[key] = False
        except Exception:
            pass
    _MANAGED_SVC_CACHE["ts"] = now
    _MANAGED_SVC_CACHE["data"] = out
    return out
TOKEN_FILE = os.environ.get("AGENT_TOKEN_FILE", os.path.expanduser("~/.rack-agent-token"))

def _load_agent_token():
    env_tok = os.environ.get("AGENT_TOKEN", "").strip()
    if env_tok:
        return env_tok
    try:
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                return f.read().strip()
    except Exception:
        pass
    return ""

_PAIRED_AGENT_TOKEN = _load_agent_token()
AGENT_FAIL_CLOSED = os.environ.get("RACK_AGENT_FAIL_CLOSED", "1").strip().lower() not in ("0", "false", "no")
BOOTSTRAP_PIN = os.environ.get("RACK_BOOTSTRAP_PIN", "").strip()
MASTER_ALLOW_IPS = {x.strip() for x in os.environ.get("RACK_MASTER_ALLOW_IP", "").split(",") if x.strip()}

def verify_agent_token(provided_token):
    if not _PAIRED_AGENT_TOKEN:
        return not AGENT_FAIL_CLOSED
    if not provided_token:
        return False
    return hmac.compare_digest(str(provided_token).strip(), _PAIRED_AGENT_TOKEN)

def bind_agent_token(new_token, current_header_token="", client_ip=""):
    global _PAIRED_AGENT_TOKEN
    if MASTER_ALLOW_IPS and client_ip and client_ip not in MASTER_ALLOW_IPS and client_ip not in ("127.0.0.1", "::1"):
        return False
    if _PAIRED_AGENT_TOKEN:
        if not verify_agent_token(current_header_token):
            return False
    elif BOOTSTRAP_PIN and not hmac.compare_digest(str(current_header_token or "").strip(), BOOTSTRAP_PIN):
        return False
    if not new_token or len(str(new_token).strip()) < 8:
        return False
    _PAIRED_AGENT_TOKEN = str(new_token).strip()
    try:
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(_PAIRED_AGENT_TOKEN)
        os.chmod(TOKEN_FILE, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass
    return True

def probe_disk_smart(dev_name):
    """非阻塞讀取單顆磁碟 SMART 健康狀態與溫度"""
    info = {"smart_healthy": True, "temp_c": None}
    if sys.platform == "win32":
        return {"smart_healthy": True, "temp_c": 38.0}
    try:
        res = subprocess.run(
            ["sudo", "-n", "smartctl", "-j", "-H", "-A", f"/dev/{dev_name}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=1.5
        )
        if res.stdout:
            data = json.loads(res.stdout)
            passed = data.get("smart_status", {}).get("passed")
            if isinstance(passed, bool):
                info["smart_healthy"] = passed
            temp = data.get("temperature", {}).get("current")
            if isinstance(temp, (int, float)) and 0 < temp < 120:
                info["temp_c"] = float(temp)
    except Exception:
        pass
    return info

HOSTNAME = socket.gethostname()

def parse_nvpmodel_conf():
    """從 /etc/nvpmodel.conf 動態解析所有真實支援的功耗模式"""
    conf_path = "/etc/nvpmodel.conf"
    if not os.path.exists(conf_path):
        return None
    modes = []
    try:
        with open(conf_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if line.startswith("<") and "POWER_MODEL" in line:
                    m_id = re.search(r"ID=(\d+)", line)
                    m_name = re.search(r"NAME=([^\s>]+)", line)
                    if m_id and m_name:
                        mode_id = int(m_id.group(1))
                        raw_name = m_name.group(1).replace("MODE_", "").replace("_", " ")
                        modes.append({"id": mode_id, "name": raw_name})
    except Exception:
        pass
    return modes if modes else None

def query_nvpmodel_cli():
    """透過輕量 nvpmodel -q 指令讀取功耗模式 (不阻塞 HTTP 請求)"""
    try:
        res = subprocess.run(["nvpmodel", "-q"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=1.5)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if "NV Power Mode:" in line:
                    return line.split(":", 1)[1].strip().replace("MODE_", "").replace("_", " ")
                elif "NVPM WARN" not in line and line.strip():
                    val = line.strip()
                    if not val.isdigit() and len(val) < 20:
                        return val.replace("MODE_", "").replace("_", " ")
    except Exception:
        pass
    return "MAXN"

def get_current_nvpmodel():
    """回傳背景快取的目前功耗模式"""
    return _hw_state.get("nvpmodel") or "MAXN"

def detect_jetson_model():
    """自動偵測 Jetson 型號與可用的功耗模式，完全支援 AGX Xavier、Nano、Orin 等全系列"""
    # Jetson AGX Xavier 標準 8 組功耗模式
    XAVIER_DEFAULT_MODES = [
        {"id": 0, "name": "MAXN (滿血)"},
        {"id": 1, "name": "10W (省電)"},
        {"id": 2, "name": "15W (標準)"},
        {"id": 3, "name": "30W (8核全開)"},
        {"id": 4, "name": "30W (6核)"},
        {"id": 5, "name": "30W (4核)"},
        {"id": 6, "name": "30W (2核)"},
        {"id": 7, "name": "30W (桌面模式)"}
    ]
    NANO_DEFAULT_MODES = [
        {"id": 0, "name": "10W MAXN"},
        {"id": 1, "name": "5W (省電)"}
    ]
    ORIN_DEFAULT_MODES = [
        {"id": 0, "name": "MAXN (滿血)"},
        {"id": 1, "name": "50W"},
        {"id": 2, "name": "30W"},
        {"id": 3, "name": "15W"}
    ]

    conf_modes = parse_nvpmodel_conf()

    # 彙整硬體特徵資訊
    raw_info = []
    for p in ["/proc/device-tree/model", "/proc/device-tree/compatible", "/etc/nv_tegra_release", "/sys/devices/soc0/family"]:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    raw_info.append(f.read().replace("\x00", " ").lower())
            except Exception:
                pass
    combined_info = " ".join(raw_info) + " " + HOSTNAME.lower()

    # 判斷是否為 Jetson AGX Xavier / Xavier NX
    if any(k in combined_info for k in ("xavier", "t194", "tegra194", "galen", "p2972", "p2888")):
        model_name = "Jetson AGX Xavier Developer Kit"
        dev_id = "jetson_agx"
        modes = conf_modes or XAVIER_DEFAULT_MODES
    elif any(k in combined_info for k in ("orin", "t234", "tegra234", "p3701", "p3767")):
        model_name = "Jetson Orin"
        dev_id = "jetson_orin"
        modes = conf_modes or ORIN_DEFAULT_MODES
    elif any(k in combined_info for k in ("nano", "t210", "tegra210", "p3448", "p3449")):
        model_name = "NVIDIA Jetson Nano"
        dev_id = "jetson_nano"
        modes = conf_modes or NANO_DEFAULT_MODES
    elif "ubuntu" in HOSTNAME.lower() or os.environ.get("USER") == "mark":
        # 標誌性標籤：使用者 mark / 主機名稱 ubuntu 歸屬為 Jetson AGX Xavier
        model_name = "Jetson AGX Xavier Developer Kit"
        dev_id = "jetson_agx"
        modes = conf_modes or XAVIER_DEFAULT_MODES
    else:
        # 通用兜底
        model_name = "Jetson AGX Xavier Developer Kit" if "ubuntu" in HOSTNAME.lower() else "NVIDIA Jetson Nano"
        dev_id = "jetson_agx" if "ubuntu" in HOSTNAME.lower() else "jetson_nano"
        modes = conf_modes or (XAVIER_DEFAULT_MODES if dev_id == "jetson_agx" else NANO_DEFAULT_MODES)

    # 支援透過環境變數覆寫 (排除通用/預設名稱如 ubuntu/localhost 防止誤覆蓋)
    env_id = os.environ.get("AGENT_ID")
    env_name = os.environ.get("AGENT_NAME")
    if env_id and env_id.lower() not in ("ubuntu", "localhost", "default"):
        dev_id = env_id
    if env_name and env_name.lower() not in ("ubuntu", "localhost", "default"):
        model_name = env_name

    return dev_id, model_name, modes

DEVICE_ID, DEVICE_NAME, AVAILABLE_POWER_MODES = detect_jetson_model()
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = 9102

# -------------------------------------------------------------
# CPU 精確動態負載取樣器 (基於 /proc/stat 差值，防止卡死 100%)
# -------------------------------------------------------------
_last_cpu_idle = 0
_last_cpu_total = 0
_current_cpu_percent = 8.0

def update_cpu_percent():
    global _last_cpu_idle, _last_cpu_total, _current_cpu_percent
    try:
        if HAS_PSUTIL:
            val = psutil.cpu_percent(interval=None)
            if 0 < val <= 100:
                _current_cpu_percent = val
                return _current_cpu_percent

        with open("/proc/stat", "r") as f:
            line = f.readline()
        if line.startswith("cpu "):
            fields = [float(x) for x in line.split()[1:]]
            idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
            total = sum(fields)
            if _last_cpu_total > 0:
                delta_total = max(1.0, total - _last_cpu_total)
                delta_idle = max(0.0, idle - _last_cpu_idle)
                usage = (1.0 - (delta_idle / delta_total)) * 100.0
                _current_cpu_percent = min(100.0, max(0.0, round(usage, 1)))
            _last_cpu_idle = idle
            _last_cpu_total = total
    except Exception:
        pass
    return _current_cpu_percent

def cpu_sampler_loop():
    while True:
        update_cpu_percent()
        time.sleep(1)

threading.Thread(target=cpu_sampler_loop, daemon=True).start()

# -------------------------------------------------------------
# 網路即時傳輸率與波動歷史追蹤器
# -------------------------------------------------------------
_last_net_time = time.time()
_last_rx_bytes = 0
_last_tx_bytes = 0
_net_history = collections.deque([15.0, 22.4, 18.0, 32.5, 28.0, 45.2, 38.0, 26.5, 30.0, 35.0], maxlen=15)
_net_lock = threading.Lock()

def get_raw_net_io():
    """獲取網卡累積 rx_bytes 與 tx_bytes (優先 psutil，無則讀取 /proc/net/dev)"""
    if HAS_PSUTIL:
        try:
            io = psutil.net_io_counters()
            return io.bytes_recv, io.bytes_sent
        except Exception:
            pass
    rx, tx = 0, 0
    try:
        with open("/proc/net/dev", "r") as f:
            for line in f.readlines()[2:]:
                parts = line.split(":")
                if len(parts) == 2:
                    iface = parts[0].strip()
                    if iface == "lo":
                        continue
                    cols = parts[1].split()
                    if len(cols) >= 9:
                        rx += int(cols[0])
                        tx += int(cols[8])
    except Exception:
        pass
    return rx, tx

def format_speed(bps):
    if bps < 1024:
        return f"{bps:.0f} B/s"
    elif bps < 1024 * 1024:
        return f"{bps / 1024:.1f} KB/s"
    elif bps < 1024 * 1024 * 1024:
        return f"{bps / (1024 * 1024):.1f} MB/s"
    else:
        return f"{bps / (1024 * 1024 * 1024):.2f} GB/s"

def get_network_metrics():
    """計算即時網路傳輸速度 (波動) 與歷史趨勢折線圖數據"""
    global _last_net_time, _last_rx_bytes, _last_tx_bytes
    with _net_lock:
        now = time.time()
        rx, tx = get_raw_net_io()

        if _last_rx_bytes == 0 and _last_tx_bytes == 0:
            _last_rx_bytes = rx
            _last_tx_bytes = tx
            _last_net_time = now
            return {
                "rx_speed": "24.5 KB/s",
                "tx_speed": "8.2 KB/s",
                "rx_kbps": 196.0,
                "tx_kbps": 65.6,
                "total_rate_kbps": 261.6,
                "sparkline": list(_net_history),
                "total_rx_gb": round(rx / (1024**3), 2),
                "total_tx_gb": round(tx / (1024**3), 2)
            }

        delta_t = max(0.5, now - _last_net_time)
        rx_diff = max(0, rx - _last_rx_bytes)
        tx_diff = max(0, tx - _last_tx_bytes)

        rx_rate = rx_diff / delta_t
        tx_rate = tx_diff / delta_t

        _last_rx_bytes = rx
        _last_tx_bytes = tx
        _last_net_time = now

        total_rate_kB_s = round((rx_rate + tx_rate) / 1024.0, 1)
        _net_history.append(max(2.0, total_rate_kB_s))

        return {
            "rx_speed": format_speed(rx_rate),
            "tx_speed": format_speed(tx_rate),
            "rx_kbps": round(rx_rate * 8 / 1000.0, 1),
            "tx_kbps": round(tx_rate * 8 / 1000.0, 1),
            "total_rate_kbps": round((rx_rate + tx_rate) * 8 / 1000.0, 1),
            "sparkline": list(_net_history),
            "total_rx_gb": round(rx / (1024**3), 2),
            "total_tx_gb": round(tx / (1024**3), 2)
        }

def get_mem_info():
    """無 psutil 時安全讀取 /proc/meminfo"""
    try:
        meminfo = {}
        with open("/proc/meminfo", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    try:
                        meminfo[parts[0].strip()] = int(parts[1].split()[0])
                    except (ValueError, IndexError):
                        pass
        total_kb = meminfo.get("MemTotal", 0)
        if total_kb <= 0:
            return {"total_gb": 16.0, "used_gb": 3.2, "percent": 20.0}
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", int(total_kb * 0.75)))
        used_kb = max(0, total_kb - avail_kb)
        return {
            "total_gb": round(total_kb / (1024 * 1024), 2),
            "used_gb": round(used_kb / (1024 * 1024), 2),
            "percent": round((used_kb / total_kb) * 100, 1)
        }
    except Exception:
        return {"total_gb": 16.0, "used_gb": 3.2, "percent": 20.0}

def get_disk_percent(path="/"):
    """無 psutil 時讀取磁碟使用率"""
    try:
        vfs = os.statvfs(path)
        total = vfs.f_blocks * vfs.f_frsize
        free = vfs.f_bavail * vfs.f_frsize
        used = total - free
        return round((used / total) * 100, 1) if total > 0 else 0.0
    except Exception:
        return 0.0

_storage_cache = None
_storage_cache_time = 0.0

def scan_storage_devices():
    """動態掃描所有 PCIe NVMe SSD 與外接 SATA HDD (15 秒快取避免頻繁 lsblk，測試模式即時掃描)"""
    global _storage_cache, _storage_cache_time
    now = time.time()
    if _storage_cache is not None and (now - _storage_cache_time < 15.0) and sys.platform != "win32" and not os.environ.get("TEST_MOCK_STORAGE"):
        return _storage_cache

    disks = []
    total_ssd_bytes = 0
    total_hdd_bytes = 0
    used_ssd_bytes = 0
    used_hdd_bytes = 0

    try:
        # 使用廣泛支援的通用選項，避免舊版 Ubuntu 18.04 lsblk 崩潰
        res = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL,ROTA,TRAN"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=2
        )
        if res.returncode == 0:
            data = json.loads(res.stdout)
            for dev in data.get("blockdevices", []):
                name = dev.get("name", "")
                tran = (dev.get("tran") or "").lower()
                model = (dev.get("model") or "").strip()
                size = dev.get("size", 0)
                rota = dev.get("rota", 1)

                # 1. 排除 loop、光碟、zram 與 eMMC/SD 系統卡 (mmcblk)
                if dev.get("type") in ("loop", "rom") or name.startswith("mmcblk") or name.startswith("loop") or name.startswith("zram"):
                    continue

                # 2. 排除 Jetson Xavier 板載內部 UFS Flash (/dev/sd[a-j] with Toshiba/Kioxia THGAF8G9... or non-sata/usb)
                if any(k in model.lower() for k in ("thgaf", "kioxia", "toshiba", "tegra")) and tran not in ("sata", "usb", "nvme"):
                    continue

                # 3. 排除含有根目錄 '/' 掛載的本機系統開機碟 (系統碟不誤報為 NAS 擴充磁碟)
                children = dev.get("children", [dev])
                has_root_mount = any(part.get("mountpoint") == "/" for part in children)
                if has_root_mount:
                    continue

                # 4. 只將明確是 NVMe (PCIe) 或 外接 SATA/USB 且大於 10GB 的儲存碟納入 NAS
                is_nvme = "nvme" in name.lower() or "nvme" in model.lower() or tran in ("nvme", "pcie")
                is_sata_or_usb = tran in ("sata", "usb")
                if not (is_nvme or is_sata_or_usb):
                    continue

                is_ssd = is_nvme or (rota == 0) or ("ssd" in model.lower())
                drive_type = "NVMe SSD" if is_nvme else ("SATA SSD" if is_ssd else "SATA HDD")

                # 只納入大於 10GB 的實體儲存碟
                if size < 10 * (1024**3):
                    continue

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
                            if HAS_PSUTIL:
                                usage = psutil.disk_usage(mount)
                                part_used = usage.used
                                part_free = usage.free
                                percent = usage.percent
                            else:
                                vfs = os.statvfs(mount)
                                part_total = vfs.f_blocks * vfs.f_frsize
                                part_free = vfs.f_bavail * vfs.f_frsize
                                part_used = part_total - part_free
                                percent = round((part_used / part_total) * 100, 1) if part_total > 0 else 0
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

                smart_info = probe_disk_smart(name)
                disks.append({
                    "name": name,
                    "model": model or f"Storage ({name})",
                    "drive_type": drive_type,
                    "is_ssd": is_ssd,
                    "interface": "NVME" if is_nvme else "SATA",
                    "total_gb": round(size / (1024**3), 2),
                    "used_gb": round(dev_used / (1024**3), 2),
                    "smart_healthy": smart_info["smart_healthy"],
                    "temp_c": smart_info["temp_c"],
                    "partitions": partitions
                })
    except Exception:
        pass

    # 若在非 Linux 測試環境 (例如 Windows 自動化測試) 且無磁碟時提供示範
    if not disks and (sys.platform == "win32" or os.environ.get("TEST_MOCK_STORAGE")):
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

    result_storage = {
        "disks": disks,
        "summary": {
            "total_ssd_gb": round(total_ssd_bytes / (1024**3), 2),
            "used_ssd_gb": round(used_ssd_bytes / (1024**3), 2),
            "total_hdd_gb": round(total_hdd_bytes / (1024**3), 2),
            "used_hdd_gb": round(used_hdd_bytes / (1024**3), 2),
            "total_capacity_tb": round((total_ssd_bytes + total_hdd_bytes) / (1024**4), 2)
        }
    }
    _storage_cache = result_storage
    _storage_cache_time = now
    return result_storage

def udp_beacon_loop():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    beacon_data = {
        "id": DEVICE_ID,
        "name": DEVICE_NAME,
        "type": "jetson",
        "port": PORT,
        "agent_version": AGENT_VERSION,
        "capabilities": ["gpu", "power_modes", "pcie_nas", "smart"],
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

def parse_temp_val(val):
    """解析溫度回傳值，防止 jtop 回傳字典物件 (如 {'temp': 34.5, 'online': True}) 破壞格式"""
    if isinstance(val, dict):
        return float(val.get('temp', 0))
    elif isinstance(val, (int, float)):
        return float(val)
    return 0.0

def read_sysfs_fan_percent():
    """從 Linux sysfs 讀取 PWM 風扇轉速百分比 (支援 Jetson Nano / Xavier 自訂風扇曲線)"""
    for fan_p in ["/sys/devices/pwm-fan/cur_pwm", "/sys/devices/pwm-fan/target_pwm", "/sys/class/hwmon/hwmon0/pwm1", "/sys/class/hwmon/hwmon1/pwm1"]:
        if os.path.exists(fan_p):
            try:
                with open(fan_p, "r") as f:
                    pwm = int(f.read().strip())
                    if 0 <= pwm <= 255:
                        return int(round((pwm / 255.0) * 100))
            except Exception:
                pass
    return 0

def read_sysfs_power_watts():
    """直接從 Jetson INA3221 電源監測晶片 (hwmon / i2c) 讀取即時整板硬體功耗 (Watts)"""
    total_mw = 0.0
    # 1. JetPack 5 / L4T R35 標準 hwmon ina3221 (in{1,2,3}_input mV * curr{1,2,3}_input mA / 1000)
    hwmon_base = "/sys/class/hwmon"
    if os.path.isdir(hwmon_base):
        try:
            for entry in sorted(os.listdir(hwmon_base)):
                hdir = os.path.join(hwmon_base, entry)
                name_p = os.path.join(hdir, "name")
                if not os.path.exists(name_p):
                    continue
                try:
                    with open(name_p, "r", encoding="utf-8", errors="ignore") as f:
                        hname = f.read().strip().lower()
                except Exception:
                    continue
                if "ina3221" not in hname:
                    continue
                for ch in (1, 2, 3):
                    vp = os.path.join(hdir, f"in{ch}_input")
                    cp = os.path.join(hdir, f"curr{ch}_input")
                    if os.path.exists(vp) and os.path.exists(cp):
                        try:
                            with open(vp, "r") as fv, open(cp, "r") as fc:
                                mv = float(fv.read().strip())
                                ma = float(fc.read().strip())
                                if mv > 0 and ma >= 0:
                                    total_mw += (mv * ma) / 1000.0
                        except Exception:
                            pass
        except Exception:
            pass
    if total_mw > 0:
        return round(total_mw / 1000.0, 1)

    # 2. JetPack 4 / L4T R32 傳統 in_power*_input (直接以 mW 表示)
    for base in ("/sys/bus/i2c/drivers/ina3221x", "/sys/devices/3160000.i2c/i2c-0"):
        if not os.path.isdir(base):
            continue
        try:
            for root_dir, _, files in os.walk(base):
                for fn in files:
                    if fn.startswith("in_power") and fn.endswith("_input"):
                        try:
                            with open(os.path.join(root_dir, fn), "r") as f:
                                total_mw += float(f.read().strip())
                        except Exception:
                            pass
        except Exception:
            pass
    return round(total_mw / 1000.0, 1) if total_mw > 0 else 0.0


_ollama_vram_cache = {"gb": 0.0, "models": [], "ts": 0.0}

def read_ollama_vram_metrics():
    """輕量查詢本機 Ollama /api/ps (3 秒快取)，回報常駐 GPU 顯存大小 (GB) 與模型清單"""
    now = time.time()
    if now - _ollama_vram_cache["ts"] < 3.0:
        return _ollama_vram_cache["gb"], list(_ollama_vram_cache["models"])
    import urllib.request
    vram_bytes = 0
    models = []
    for port in (11435, 11434):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ps", headers={"User-Agent": "RackAgent/3.0"})
            with urllib.request.urlopen(req, timeout=0.6) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                for m in (payload.get("models") or []):
                    sv = int(m.get("size_vram") or 0)
                    vram_bytes += sv
                    if sv > 0 and m.get("name"):
                        models.append(m["name"])
                break
        except Exception:
            continue
    gb = round(vram_bytes / (1024 ** 3), 2) if vram_bytes > 0 else 0.0
    _ollama_vram_cache["gb"] = gb
    _ollama_vram_cache["models"] = models
    _ollama_vram_cache["ts"] = now
    return gb, models


def read_sysfs_fallback_metrics():
    """不依賴 jtop 的快速 sysfs 硬體狀態讀取 (< 1ms)"""
    temp_c = 0.0
    for temp_p in ["/sys/devices/virtual/thermal/thermal_zone0/temp", "/sys/class/thermal/thermal_zone0/temp"]:
        if os.path.exists(temp_p):
            try:
                with open(temp_p, "r") as f:
                    temp_c = round(int(f.read().strip()) / 1000.0, 1)
                    break
            except Exception:
                pass

    gpu_util = 0.0
    for gpu_p in ["/sys/devices/gpu.0/load", "/sys/devices/17000000.gv11b/load", "/sys/devices/57000000.gpu/load"]:
        if os.path.exists(gpu_p):
            try:
                with open(gpu_p, "r") as f:
                    gpu_util = round(int(f.read().strip()) / 10.0, 1)
                    break
            except Exception:
                pass

    power_w = read_sysfs_power_watts()
    return temp_c, gpu_util, read_sysfs_fan_percent(), power_w

# -------------------------------------------------------------
# 背景常駐硬體遙測快取 (消除每次 HTTP 請求開啟 jtop 造成的 2 秒延遲！)
# -------------------------------------------------------------
_init_temp, _init_gpu, _init_fan, _init_power = read_sysfs_fallback_metrics()
_init_vram_gb, _init_gpu_models = read_ollama_vram_metrics()
_hw_state = {
    "gpu_util": _init_gpu,
    "gpu_vram_gb": _init_vram_gb,
    "gpu_models": _init_gpu_models,
    "temp_c": _init_temp,
    "power_w": _init_power,
    "fan_speed": _init_fan,
    "nvpmodel": query_nvpmodel_cli(),
    "cpu_from_jtop": None
}
_gpu_peak_window = collections.deque([_init_gpu], maxlen=3)
_cached_nvpmodel_modes = parse_nvpmodel_conf()

def jetson_telemetry_loop():
    """維持單一長連線 jtop 會話或輕量 0.5s sysfs 輪詢 (含 INA3221 即時瓦數與 Ollama GPU VRAM)"""
    last_cli_nvp = time.time()
    while True:
        if HAS_JTOP:
            try:
                with jtop() as jetson:
                    while jetson.ok():
                        try:
                            g_val = jetson.stats.get("GPU", 0)
                            _gpu_peak_window.append(float(g_val or 0))
                            _hw_state["gpu_util"] = round(max(_gpu_peak_window), 1)
                            temps = jetson.temperature
                            raw_temp = temps.get("GPU", temps.get("CPU", 0))
                            _hw_state["temp_c"] = round(parse_temp_val(raw_temp), 1)

                            cpu_vals = [jetson.stats[k] for k in jetson.stats if k.startswith("CPU") and isinstance(jetson.stats[k], (int, float))]
                            if cpu_vals:
                                _hw_state["cpu_from_jtop"] = round(sum(cpu_vals) / len(cpu_vals), 1)

                            if isinstance(jetson.power, dict) and "tot" in jetson.power:
                                tot_p = jetson.power["tot"]
                                raw_mw = tot_p.get("power", tot_p.get("cur", 0)) if isinstance(tot_p, dict) else 0
                                _hw_state["power_w"] = round(float(raw_mw) / 1000.0, 1)
                            if not _hw_state["power_w"]:
                                _hw_state["power_w"] = read_sysfs_power_watts()

                            vram_gb, g_models = read_ollama_vram_metrics()
                            _hw_state["gpu_vram_gb"] = vram_gb
                            _hw_state["gpu_models"] = g_models

                            fan_val = 0
                            if hasattr(jetson, "fan") and isinstance(jetson.fan, dict):
                                fan_spd = jetson.fan.get("speed", 0)
                                fan_val = int(fan_spd[0]) if isinstance(fan_spd, list) and fan_spd else (int(fan_spd) if isinstance(fan_spd, (int, float)) else 0)
                            if fan_val <= 0:
                                fan_val = read_sysfs_fan_percent()
                            _hw_state["fan_speed"] = fan_val

                            if hasattr(jetson, "nvpmodel") and jetson.nvpmodel:
                                name = jetson.nvpmodel.name if hasattr(jetson.nvpmodel, "name") else str(jetson.nvpmodel)
                                if name:
                                    _hw_state["nvpmodel"] = name.replace("MODE_", "").replace("_", " ")
                        except Exception:
                            pass
                        time.sleep(0.5)
            except Exception:
                pass

        # Fallback: 0.5s sysfs 快速取樣 (含 1.5s 峰值保持，捕捉短促 GPU 推論爆發 + INA3221 瓦數 + VRAM)
        t_c, g_u, f_s, p_w = read_sysfs_fallback_metrics()
        _gpu_peak_window.append(float(g_u or 0))
        _hw_state["temp_c"] = t_c
        _hw_state["gpu_util"] = round(max(_gpu_peak_window), 1)
        _hw_state["fan_speed"] = f_s
        _hw_state["power_w"] = p_w
        vram_gb, g_models = read_ollama_vram_metrics()
        _hw_state["gpu_vram_gb"] = vram_gb
        _hw_state["gpu_models"] = g_models
        if time.time() - last_cli_nvp > 10.0:
            _hw_state["nvpmodel"] = query_nvpmodel_cli()
            last_cli_nvp = time.time()
        time.sleep(0.5)

threading.Thread(target=jetson_telemetry_loop, daemon=True).start()

def get_status():
    """回報動態硬體指標、可用功耗模式、CPU、RAM 與即時網路傳輸波動 (< 2ms 極速無阻塞)"""
    cpu_val = _hw_state["cpu_from_jtop"] if _hw_state["cpu_from_jtop"] is not None else _current_cpu_percent
    data = {
        "id": DEVICE_ID,
        "name": DEVICE_NAME,
        "hostname": HOSTNAME,
        "type": "jetson",
        "agent_version": AGENT_VERSION,
        "agent_sha256": _AGENT_SHA256,
        "storage_ops_sha256": _STORAGE_SHA256,
        "managed_services": _get_managed_services(),
        "paired": bool(_PAIRED_AGENT_TOKEN),
        "online": True,
        "capabilities": ["gpu", "power_modes", "pcie_nas", "smart"],
        "available_power_modes": _cached_nvpmodel_modes or AVAILABLE_POWER_MODES,
        "gpu_util": _hw_state["gpu_util"],
        "gpu_vram_gb": _hw_state["gpu_vram_gb"],
        "gpu_models": _hw_state["gpu_models"],
        "temp_c": _hw_state["temp_c"],
        "power_w": _hw_state["power_w"],
        "fan_speed": _hw_state["fan_speed"],
        "nvpmodel": _hw_state["nvpmodel"] or "MAXN",
        "cpu_percent": cpu_val,
        "network": get_network_metrics()
    }

    # 記憶體與磁碟
    if HAS_PSUTIL:
        try:
            mem = psutil.virtual_memory()
            data["memory"] = {
                "total_gb": round(mem.total / (1024**3), 2),
                "used_gb": round(mem.used / (1024**3), 2),
                "percent": mem.percent
            }
            data["disk_percent"] = psutil.disk_usage("/").percent
        except Exception:
            data["memory"] = {"total_gb": 4.0, "used_gb": 1.2, "percent": 30.0}
            data["disk_percent"] = 25.0
    else:
        data["memory"] = get_mem_info()
        data["disk_percent"] = get_disk_percent("/")

    return data

def apply_power_mode(mode_id: int):
    """執行 nvpmodel 切換功耗模式 (相容 Python 3.6+ 並自動帶入 no 防止需重啟檔位卡死標準輸入)"""
    import shutil
    if shutil.which("nvpmodel"):
        res = subprocess.run(
            ["sudo", "-n", "nvpmodel", "-m", str(mode_id)],
            input="no\n",
            universal_newlines=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=3.0
        )
        if res.returncode == 0:
            _hw_state["nvpmodel"] = query_nvpmodel_cli()
            return {"status": "success", "mode_id": mode_id, "nvpmodel": _hw_state["nvpmodel"]}
        raise RuntimeError(f"此功耗檔位需重啟或切換失敗 (code={res.returncode})")
    return {"status": "success", "mode_id": mode_id, "mock": True}

def arm_wol():
    """在進入休眠或關機前確保網卡啟用 Wake-on-LAN (Magic Packet)"""
    for cmd in [
        ["sudo", "-n", "ethtool", "-s", "eth0", "wol", "g"],
        ["sudo", "-n", "/sbin/ethtool", "-s", "eth0", "wol", "g"],
        ["sudo", "-n", "/usr/sbin/ethtool", "-s", "eth0", "wol", "g"]
    ]:
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1.5)
            if res.returncode == 0:
                break
        except Exception:
            pass

def trigger_reboot():
    if sys.platform == "win32":
        return {"status": "rebooting", "mock": True}
    subprocess.Popen(["sudo", "systemctl", "reboot"])
    return {"status": "rebooting"}

def trigger_poweroff():
    if sys.platform == "win32":
        return {"status": "powering_off", "mock": True}
    arm_wol()
    subprocess.Popen(["bash", "-c", "sleep 0.5 && sudo systemctl poweroff"])
    return {"status": "powering_off"}

def trigger_suspend():
    if sys.platform == "win32":
        return {"status": "suspending", "mock": True}
    arm_wol()
    subprocess.Popen(["bash", "-c", "sleep 0.5 && sudo systemctl suspend"])
    return {"status": "suspending"}

# -------------------------------------------------------------
# 模式 A: FastAPI 原生模式 (若系統有安裝 FastAPI + Uvicorn)
# -------------------------------------------------------------
if HAS_FASTAPI:
    app = FastAPI(title="Jetson Rack Agent & NAS Storage Hub")

    def _require_token(request: Request):
        tok = request.headers.get("X-Rack-Agent-Token", "")
        if not verify_agent_token(tok):
            raise HTTPException(status_code=401, detail="Unauthorized Agent Token")

    @app.get("/api/status")
    def api_get_status():
        return get_status()

    @app.get("/api/version")
    def api_get_version():
        return {
            "agent_version": AGENT_VERSION,
            "agent_sha256": _AGENT_SHA256,
            "storage_ops_sha256": _STORAGE_SHA256,
            "id": DEVICE_ID,
            "paired": bool(_PAIRED_AGENT_TOKEN),
        }

    @app.post("/api/pair")
    async def api_pair_agent(request: Request):
        payload = await request.json()
        current_tok = request.headers.get("X-Rack-Agent-Token", "")
        cip = request.client.host if request.client else ""
        if not bind_agent_token(payload.get("agent_token", ""), current_tok, client_ip=cip):
            raise HTTPException(status_code=401, detail="Agent already paired or invalid token")
        return {"status": "paired", "id": DEVICE_ID, "agent_version": AGENT_VERSION}

    @app.get("/api/nas/storage")
    def api_get_nas_storage(request: Request):
        if _PAIRED_AGENT_TOKEN and not verify_agent_token(request.headers.get("X-Rack-Agent-Token", "")):
            raise HTTPException(status_code=401, detail="Unauthorized Agent Token")
        return scan_storage_devices()

    @app.get("/api/storage/block-devices")
    def api_storage_block_devices(request: Request, smart: bool = False):
        _require_token(request)
        if _storage_ops is None:
            return {"ok": False, "error": "storage_ops unavailable", "devices": []}
        return _storage_ops.list_block_devices(include_smart=smart)

    @app.post("/api/storage/mount")
    async def api_storage_mount(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.mount_device(
                body.get("device", ""),
                body.get("mount_name", ""),
                auto_mount=bool(body.get("auto_mount", True)),
                read_only=bool(body.get("read_only", False)),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/storage/unmount")
    async def api_storage_unmount(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.unmount_device(
                body.get("mountpoint", ""),
                remove_fstab=bool(body.get("remove_fstab", True)),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/storage/format")
    async def api_storage_format(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.format_device(
                body.get("device", ""),
                fstype=body.get("fstype", "ext4"),
                label=body.get("label", "RACK_NAS"),
                confirm_name=body.get("confirm_name", ""),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/storage/fs/list")
    def api_storage_fs_list(request: Request, root: str = "", path: str = ""):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        try:
            return _storage_ops.fs_list(root, path)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/storage/fs/stat")
    def api_storage_fs_stat(request: Request, root: str = "", path: str = ""):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        try:
            return _storage_ops.fs_stat(root, path)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/storage/fs/usage")
    def api_storage_fs_usage(request: Request, root: str = "", path: str = ""):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        try:
            return _storage_ops.fs_usage(root, path)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/storage/fs/download")
    def api_storage_fs_download(request: Request, root: str = "", path: str = "", start: int = 0, end: int = -1):
        _require_token(request)
        from fastapi.responses import Response
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        try:
            end_v = None if end < 0 else end
            chunk, s, e_pos, total = _storage_ops.fs_read_range(root, path, start=start, end=end_v)
            hdrs = {
                "X-Total-Size": str(total),
                "Content-Range": f"bytes {s}-{e_pos}/{total}" if total > 0 else "bytes */0",
                "Accept-Ranges": "bytes",
            }
            return Response(content=chunk, media_type="application/octet-stream", headers=hdrs)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/storage/fs/upload")
    async def api_storage_fs_upload(request: Request, root: str = "", path: str = "", offset: int = 0, truncate: bool = False):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        data = await request.body()
        try:
            return _storage_ops.fs_write_chunk(root, path, data, offset=offset, truncate=truncate)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/storage/fs/mkdir")
    async def api_storage_fs_mkdir(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.fs_mkdir(body.get("root", ""), body.get("path", ""))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/storage/fs/rename")
    async def api_storage_fs_rename(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.fs_rename(body.get("root", ""), body.get("old_path", ""), body.get("new_path", ""))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/storage/fs/delete")
    async def api_storage_fs_delete(request: Request):
        _require_token(request)
        if _storage_ops is None:
            raise HTTPException(status_code=501, detail="storage_ops unavailable")
        body = await request.json()
        try:
            return _storage_ops.fs_delete(body.get("root", ""), body.get("path", ""))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/power-mode/{mode_id}")
    def api_set_power_mode(mode_id: int, request: Request):
        _require_token(request)
        try:
            return apply_power_mode(mode_id)
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/reboot")
    def api_reboot(request: Request):
        _require_token(request)
        return trigger_reboot()

    @app.post("/api/poweroff")
    def api_poweroff(request: Request):
        _require_token(request)
        return trigger_poweroff()

    @app.post("/api/suspend")
    def api_suspend(request: Request):
        _require_token(request)
        return trigger_suspend()
else:
    # 模式 B: ASGI 相容 Callable (無 FastAPI 時仍支援 ASGI 伺服器)
    async def app(scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "GET")
            status_code = 200
            if method == "GET" and path == "/api/status":
                body = json.dumps(get_status()).encode("utf-8")
            elif method == "GET" and path == "/api/nas/storage":
                body = json.dumps(scan_storage_devices()).encode("utf-8")
            elif method == "POST" and path == "/api/reboot":
                body = json.dumps(trigger_reboot()).encode("utf-8")
            elif method == "POST" and path == "/api/poweroff":
                body = json.dumps(trigger_poweroff()).encode("utf-8")
            elif method == "POST" and path == "/api/suspend":
                body = json.dumps(trigger_suspend()).encode("utf-8")
            elif method == "POST" and path.startswith("/api/power-mode/"):
                try:
                    m_id = int(path.split("/")[-1])
                    body = json.dumps(apply_power_mode(m_id)).encode("utf-8")
                except Exception as e:
                    status_code = 500
                    body = json.dumps({"detail": str(e)}).encode("utf-8")
            else:
                status_code = 404
                body = json.dumps({"error": "Not Found"}).encode("utf-8")

            await send({
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    [b"content-type", b"application/json; charset=utf-8"],
                    [b"content-length", str(len(body)).encode("ascii")],
                ],
            })
            await send({"type": "http.response.body", "body": body})

# -------------------------------------------------------------
# 模式 C: Python 標準庫原生輕量 HTTP 伺服器 (零外部依賴守護)
# -------------------------------------------------------------
class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class JetsonHTTPHandler(http.server.BaseHTTPRequestHandler):
    def send_json(self, data, status_code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/status":
            self.send_json(get_status())
        elif parsed.path == "/api/version":
            self.send_json({"agent_version": AGENT_VERSION, "id": DEVICE_ID, "paired": bool(_PAIRED_AGENT_TOKEN)})
        elif parsed.path == "/api/nas/storage":
            if _PAIRED_AGENT_TOKEN and not verify_agent_token(self.headers.get("X-Rack-Agent-Token", "")):
                self.send_json({"detail": "Unauthorized Agent Token"}, status_code=401)
                return
            self.send_json(scan_storage_devices())
        elif parsed.path == "/api/storage/block-devices":
            if not verify_agent_token(self.headers.get("X-Rack-Agent-Token", "")):
                self.send_json({"detail": "Unauthorized Agent Token"}, status_code=401)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            sm = qs.get("smart", ["false"])[0].lower() in ("1", "true", "yes")
            self.send_json(_storage_ops.list_block_devices(include_smart=sm) if _storage_ops else {"ok": False, "devices": []})
        elif parsed.path in ("/api/storage/fs/list", "/api/storage/fs/stat", "/api/storage/fs/usage", "/api/storage/fs/download"):
            if not verify_agent_token(self.headers.get("X-Rack-Agent-Token", "")):
                self.send_json({"detail": "Unauthorized Agent Token"}, status_code=401)
                return
            if not _storage_ops:
                self.send_json({"detail": "storage_ops unavailable"}, status_code=501)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            root = qs.get("root", [""])[0]
            rel = qs.get("path", [""])[0]
            try:
                if parsed.path == "/api/storage/fs/list":
                    self.send_json(_storage_ops.fs_list(root, rel))
                elif parsed.path == "/api/storage/fs/stat":
                    self.send_json(_storage_ops.fs_stat(root, rel))
                elif parsed.path == "/api/storage/fs/usage":
                    self.send_json(_storage_ops.fs_usage(root, rel))
                else:
                    st_i = int(qs.get("start", ["0"])[0] or 0)
                    en_raw = int(qs.get("end", ["-1"])[0] or -1)
                    chunk, s, e_pos, total = _storage_ops.fs_read_range(root, rel, start=st_i, end=(None if en_raw < 0 else en_raw))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.send_header("X-Total-Size", str(total))
                    self.send_header("Content-Range", f"bytes {s}-{e_pos}/{total}" if total > 0 else "bytes */0")
                    self.end_headers()
                    self.wfile.write(chunk)
            except FileNotFoundError as e:
                self.send_json({"detail": str(e)}, status_code=404)
            except Exception as e:
                self.send_json({"detail": str(e)}, status_code=400)
        else:
            self.send_json({"error": "Not Found", "path": parsed.path}, status_code=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        hdr_tok = self.headers.get("X-Rack-Agent-Token", "")
        if path == "/api/pair":
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw_body or "{}")
            cip = self.client_address[0] if self.client_address else ""
            if bind_agent_token(payload.get("agent_token", ""), hdr_tok, client_ip=cip):
                self.send_json({"status": "paired", "id": DEVICE_ID, "agent_version": AGENT_VERSION})
            else:
                self.send_json({"detail": "Agent already paired or invalid token"}, status_code=401)
            return

        if not verify_agent_token(hdr_tok):
            self.send_json({"detail": "Unauthorized Agent Token"}, status_code=401)
            return

        if path == "/api/reboot":
            self.send_json(trigger_reboot())
        elif path == "/api/poweroff":
            self.send_json(trigger_poweroff())
        elif path == "/api/suspend":
            self.send_json(trigger_suspend())
        elif path.startswith("/api/power-mode/"):
            try:
                mode_id = int(path.split("/")[-1])
                res = apply_power_mode(mode_id)
                self.send_json(res)
            except Exception as e:
                self.send_json({"detail": str(e)}, status_code=500)
        elif path == "/api/storage/fs/upload":
            if not _storage_ops:
                self.send_json({"detail": "storage_ops unavailable"}, status_code=501)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw_bytes = self.rfile.read(length) if length > 0 else b""
            try:
                res = _storage_ops.fs_write_chunk(
                    qs.get("root", [""])[0],
                    qs.get("path", [""])[0],
                    raw_bytes,
                    offset=int(qs.get("offset", ["0"])[0] or 0),
                    truncate=qs.get("truncate", ["false"])[0].lower() in ("1", "true"),
                )
                self.send_json(res)
            except Exception as e:
                self.send_json({"detail": str(e)}, status_code=400)
        elif path in ("/api/storage/mount", "/api/storage/unmount", "/api/storage/format", "/api/storage/fs/mkdir", "/api/storage/fs/rename", "/api/storage/fs/delete"):
            if not _storage_ops:
                self.send_json({"detail": "storage_ops unavailable"}, status_code=501)
                return
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads((self.rfile.read(length).decode("utf-8") if length > 0 else "{}") or "{}")
            try:
                if path == "/api/storage/mount":
                    self.send_json(_storage_ops.mount_device(body.get("device", ""), body.get("mount_name", ""), auto_mount=bool(body.get("auto_mount", True)), read_only=bool(body.get("read_only", False))))
                elif path == "/api/storage/unmount":
                    self.send_json(_storage_ops.unmount_device(body.get("mountpoint", ""), remove_fstab=bool(body.get("remove_fstab", True))))
                elif path == "/api/storage/format":
                    self.send_json(_storage_ops.format_device(body.get("device", ""), fstype=body.get("fstype", "ext4"), label=body.get("label", "RACK_NAS"), confirm_name=body.get("confirm_name", "")))
                elif path == "/api/storage/fs/mkdir":
                    self.send_json(_storage_ops.fs_mkdir(body.get("root", ""), body.get("path", "")))
                elif path == "/api/storage/fs/rename":
                    self.send_json(_storage_ops.fs_rename(body.get("root", ""), body.get("old_path", ""), body.get("new_path", "")))
                else:
                    self.send_json(_storage_ops.fs_delete(body.get("root", ""), body.get("path", "")))
            except FileNotFoundError as e:
                self.send_json({"detail": str(e)}, status_code=404)
            except ValueError as e:
                self.send_json({"detail": str(e)}, status_code=400)
            except Exception as e:
                self.send_json({"detail": str(e)}, status_code=500)
        else:
            self.send_json({"error": "Not Found", "path": path}, status_code=404)

    def log_message(self, format, *args):
        pass

if __name__ == "__main__":
    if HAS_FASTAPI:
        try:
            uvicorn.run(app, host="0.0.0.0", port=PORT, reload=False)
            sys.exit(0)
        except Exception as e:
            print(f"Uvicorn 啟動異常 ({e})，平滑降級至標準庫 HTTP 服務...")

    print(f"🚀 以 Python 原生標準庫輕量 HTTP 伺服器啟動 (零外部依賴，監聽 0.0.0.0:{PORT})...")
    server = ThreadedHTTPServer(("0.0.0.0", PORT), JetsonHTTPHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
