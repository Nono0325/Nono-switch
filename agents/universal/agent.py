# ==============================================================================
#  Rack Master v2.0 - 統一跨平台運算節點 Agent (Universal Edge & Mini-PC Agent)
#  支援平台：
#    - x86_64 Mini PC (Intel N100 / Core / AMD Ryzen / Ubuntu / Debian)
#    - Proxmox VE 虛擬化宿主機 (自動統計運行中 QEMU VM 與 LXC 容器數)
#    - Linux NAS 儲存伺服器 (lsblk + smartctl 硬碟溫度與 SMART 健康監控)
#    - ARM64 / Raspberry Pi / 通用 SBC 單板電腦
# ==============================================================================

import os
import sys
import ssl
import json
import time
import hmac
import stat
import glob
import base64
import struct
import hashlib
import secrets
import socket
import shutil
import platform
import threading
import subprocess
import collections
import urllib.parse
import urllib.request
import http.server
import socketserver

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

try:
    from fastapi import FastAPI, HTTPException, Request
    import uvicorn
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

AGENT_VERSION = "5.3.0"


def _compute_self_sha256() -> str:
    try:
        with open(os.path.abspath(__file__), "rb") as _f:
            return hashlib.sha256(_f.read()).hexdigest()[:16]
    except Exception:
        return ""


_AGENT_SHA256 = _compute_self_sha256()
HOSTNAME = socket.gethostname()
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = int(os.environ.get("BEACON_PORT", 9102))
TOKEN_FILE = os.environ.get("AGENT_TOKEN_FILE", os.path.expanduser("~/.rack-agent-token"))
COMPUTE_STATE_FILE = os.environ.get("AGENT_COMPUTE_STATE_FILE", os.path.expanduser("~/.rack-agent-compute.json"))
OLLAMA_PORT = int(os.environ.get("AGENT_OLLAMA_PORT", 11434))

_SUBPROC_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
_gpu_cache = None
_gpu_cache_ts = 0.0
_pull_job = {"active": False, "model": "", "status": "idle", "percent": 0, "error": ""}
_install_job = {"active": False, "status": "idle", "error": ""}
_compute_lock = threading.Lock()


def _load_compute_prefs() -> dict:
    default = {
        "compute_pool_enabled": False,
        "auto_join_on_boot": True,
        "auto_yield_for_games": True,
        "ollama_port": OLLAMA_PORT,
    }
    try:
        if os.path.exists(COMPUTE_STATE_FILE):
            with open(COMPUTE_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default.update(data)
    except Exception:
        pass
    return default


def _save_compute_prefs(prefs: dict):
    try:
        with open(COMPUTE_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(prefs, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


_COMPUTE_PREFS = _load_compute_prefs()


def _find_ollama_exe() -> str:
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        cands = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"),
            r"C:\Program Files\Ollama\ollama.exe",
        ]
        for c in cands:
            if c and os.path.isfile(c):
                return c
    return ""


def probe_nvidia_gpu():
    """即時採集 NVIDIA GPU 狀態 (RTX 4070 等)：型號、負載、VRAM、溫度、功耗"""
    global _gpu_cache, _gpu_cache_ts
    now = time.time()
    if _gpu_cache is not None and (now - _gpu_cache_ts < 3.0):
        return _gpu_cache
    smi = shutil.which("nvidia-smi")
    if not smi and sys.platform == "win32":
        cand = r"C:\Windows\System32\nvidia-smi.exe"
        if os.path.isfile(cand):
            smi = cand
    if not smi:
        _gpu_cache = None
        _gpu_cache_ts = now
        return None
    try:
        res = subprocess.run(
            [smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=2.0, creationflags=_SUBPROC_FLAGS,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 6:
                def _f(s):
                    try:
                        return float(s)
                    except Exception:
                        return 0.0
                used_mb = int(_f(parts[2]))
                tot_mb = int(_f(parts[3]))
                _gpu_cache = {
                    "name": parts[0],
                    "util_pct": round(_f(parts[1]), 1),
                    "vram_used_mb": used_mb,
                    "vram_total_mb": tot_mb,
                    "vram_free_mb": max(0, tot_mb - used_mb),
                    "vram_pct": round((used_mb / tot_mb) * 100.0, 1) if tot_mb > 0 else 0.0,
                    "temp_c": round(_f(parts[4]), 1),
                    "power_w": round(_f(parts[5]), 1),
                }
                _gpu_cache_ts = now
                return _gpu_cache
    except Exception:
        pass
    _gpu_cache_ts = now
    return _gpu_cache


def _ollama_req(method: str, path: str, body=None, timeout: float = 2.5):
    port = int(_COMPUTE_PREFS.get("ollama_port") or OLLAMA_PORT)
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


_TUNNEL_MODE = False


def ensure_ollama_running() -> bool:
    try:
        _ollama_req("GET", "/api/tags", timeout=1.5)
        return True
    except Exception:
        pass
    exe = _find_ollama_exe()
    if not exe:
        return False
    port = int(_COMPUTE_PREFS.get("ollama_port") or OLLAMA_PORT)
    env = os.environ.copy()
    env["OLLAMA_HOST"] = f"{'127.0.0.1' if _TUNNEL_MODE else '0.0.0.0'}:{port}"
    env["OLLAMA_CONTEXT_LENGTH"] = "8192"
    env["OLLAMA_FLASH_ATTENTION"] = "1"
    env["OLLAMA_KV_CACHE_TYPE"] = "q4_0"
    env["OLLAMA_KEEP_ALIVE"] = "5m"
    try:
        subprocess.Popen(
            [exe, "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_SUBPROC_FLAGS,
        )
        for _ in range(10):
            time.sleep(0.5)
            try:
                _ollama_req("GET", "/api/tags", timeout=1.2)
                return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def unload_ollama_models():
    """立即卸載 VRAM 中的 Ollama 模型，將顯存完整釋放回本機遊戲／工作"""
    try:
        ps = _ollama_req("GET", "/api/ps", timeout=1.5)
        for m in ps.get("models") or []:
            name = m.get("name") or m.get("model")
            if name:
                try:
                    _ollama_req("POST", "/api/generate", {"model": name, "prompt": "", "keep_alive": 0}, timeout=2.0)
                except Exception:
                    pass
    except Exception:
        pass


def get_compute_status() -> dict:
    gpu = probe_nvidia_gpu()
    exe = _find_ollama_exe()
    port = int(_COMPUTE_PREFS.get("ollama_port") or OLLAMA_PORT)
    models = []
    running = []
    ollama_running = False
    try:
        tags = _ollama_req("GET", "/api/tags", timeout=1.5)
        ollama_running = True
        for m in tags.get("models") or []:
            models.append({
                "name": m.get("name", ""),
                "size_gb": round(float(m.get("size") or 0) / (1024**3), 2),
                "modified_at": m.get("modified_at", ""),
            })
        ps = _ollama_req("GET", "/api/ps", timeout=1.2)
        for rm in ps.get("models") or []:
            running.append({
                "name": rm.get("name") or rm.get("model", ""),
                "size_vram_mb": round(float(rm.get("size_vram") or 0) / (1024**2), 1),
            })
    except Exception:
        pass

    enabled = bool(_COMPUTE_PREFS.get("compute_pool_enabled"))
    auto_yield = bool(_COMPUTE_PREFS.get("auto_yield_for_games", True))
    # 若非 Ollama 程式 (例如遊戲/渲染) 佔用 GPU > 50% 或剩餘顯存 < 2GB，自動禮讓不搶算力
    yielding = False
    if enabled and auto_yield and gpu and not running:
        if gpu.get("util_pct", 0) > 50.0 or (gpu.get("vram_total_mb", 0) > 0 and gpu.get("vram_free_mb", 9999) < 2048):
            yielding = True

    return {
        "ollama_installed": bool(exe) or ollama_running,
        "ollama_running": ollama_running,
        "ollama_port": port,
        "compute_pool_enabled": enabled,
        "compute_pool_active": bool(enabled and ollama_running and not yielding),
        "auto_join_on_boot": bool(_COMPUTE_PREFS.get("auto_join_on_boot", True)),
        "auto_yield_for_games": auto_yield,
        "yielding": yielding,
        "gpu": gpu,
        "models": models,
        "running_models": running,
        "pull_job": dict(_pull_job),
        "install_job": dict(_install_job),
    }


def toggle_compute_pool(enabled: bool, auto_join_on_boot=None, auto_yield_for_games=None) -> dict:
    with _compute_lock:
        _COMPUTE_PREFS["compute_pool_enabled"] = bool(enabled)
        if auto_join_on_boot is not None:
            _COMPUTE_PREFS["auto_join_on_boot"] = bool(auto_join_on_boot)
        if auto_yield_for_games is not None:
            _COMPUTE_PREFS["auto_yield_for_games"] = bool(auto_yield_for_games)
        _save_compute_prefs(_COMPUTE_PREFS)
    if enabled:
        ensure_ollama_running()
    else:
        unload_ollama_models()
    return get_compute_status()


def start_model_pull(model_name: str) -> dict:
    model_name = (model_name or "").strip()
    if not model_name:
        raise ValueError("模型名稱不可為空")
    if _pull_job.get("active"):
        return dict(_pull_job)
    ensure_ollama_running()

    def _worker():
        _pull_job.update({"active": True, "model": model_name, "status": "連線下載中...", "percent": 1, "error": ""})
        port = int(_COMPUTE_PREFS.get("ollama_port") or OLLAMA_PORT)
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/pull",
                data=json.dumps({"name": model_name, "stream": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=1800) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        evt = json.loads(line)
                    except Exception:
                        continue
                    st = evt.get("status", "")
                    if evt.get("error"):
                        _pull_job.update({"active": False, "status": "failed", "error": str(evt["error"])})
                        return
                    tot = float(evt.get("total") or 0)
                    comp = float(evt.get("completed") or 0)
                    pct = int(min(99, (comp / tot) * 100)) if tot > 0 else _pull_job.get("percent", 5)
                    _pull_job.update({"status": st or "downloading", "percent": pct})
                    if st == "success":
                        _pull_job.update({"active": False, "status": "success", "percent": 100})
                        return
            _pull_job.update({"active": False, "status": "success", "percent": 100})
        except Exception as e:
            _pull_job.update({"active": False, "status": "failed", "error": str(e)})

    threading.Thread(target=_worker, daemon=True).start()
    return {"active": True, "model": model_name, "status": "starting", "percent": 1}


def delete_ollama_model(model_name: str) -> dict:
    model_name = (model_name or "").strip()
    if not model_name:
        raise ValueError("模型名稱不可為空")
    _ollama_req("DELETE", "/api/delete", {"name": model_name}, timeout=15.0)
    return {"deleted": model_name, "status": get_compute_status()}


def start_ollama_install() -> dict:
    if _find_ollama_exe():
        ensure_ollama_running()
        return {"status": "already_installed", "compute": get_compute_status()}
    if _install_job.get("active"):
        return dict(_install_job)

    def _worker():
        _install_job.update({"active": True, "status": "installing", "error": ""})
        try:
            if sys.platform == "win32":
                res = subprocess.run(
                    ["winget", "install", "-e", "--id", "Ollama.Ollama", "--silent", "--accept-package-agreements", "--accept-source-agreements"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=600, creationflags=_SUBPROC_FLAGS,
                )
                if res.returncode != 0 and not _find_ollama_exe():
                    _install_job.update({"active": False, "status": "failed", "error": (res.stderr or res.stdout)[-200:]})
                    return
            else:
                subprocess.run(["bash", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=True, timeout=600)
            ensure_ollama_running()
            _install_job.update({"active": False, "status": "installed", "error": ""})
        except Exception as e:
            _install_job.update({"active": False, "status": "failed", "error": str(e)})

    threading.Thread(target=_worker, daemon=True).start()
    return {"active": True, "status": "installing"}


def detect_platform_profile():
    arch = platform.machine().lower()
    is_proxmox = os.path.exists("/etc/pve") or shutil.which("qm") is not None
    cpu_model = ""
    if os.path.exists("/proc/cpuinfo"):
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "model name" in line.lower() or "hardware" in line.lower():
                        cpu_model = line.split(":", 1)[1].strip()
                        break
        except Exception:
            pass
    if not cpu_model:
        cpu_model = platform.processor() or arch

    dev_type = "x86_minipc" if arch in ("x86_64", "amd64") else "universal_agent"
    if is_proxmox:
        dev_type = "proxmox"

    caps = ["worker", "ssh", "smart", "pcie_nas"]
    if shutil.which("docker"):
        caps.append("containers")
    if is_proxmox:
        caps.append("proxmox")
    if shutil.which("nvidia-smi"):
        caps.append("gpu")

    slug_host = "".join(c if c.isalnum() else "_" for c in HOSTNAME.lower()).strip("_") or "node"
    dev_id = os.environ.get("AGENT_ID") or f"{dev_type}_{slug_host}"
    dev_name = os.environ.get("AGENT_NAME") or (f"Proxmox ({HOSTNAME})" if is_proxmox else f"{HOSTNAME} ({cpu_model[:24]})")
    return dev_id, dev_name, dev_type, cpu_model, caps


DEVICE_ID, DEVICE_NAME, DEVICE_TYPE, CPU_MODEL, CAPABILITIES = detect_platform_profile()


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


# ------------------------------------------------------------------
# Intel RAPL / hwmon 即時功耗讀取 (支援 Intel N100 / Core / AMD Mini PC)
# ------------------------------------------------------------------
_last_rapl_uj = None
_last_rapl_ts = 0.0
_current_power_w = 0.0


def sample_rapl_watts(cpu_pct: float) -> float:
    global _last_rapl_uj, _last_rapl_ts, _current_power_w
    rapl_path = "/sys/class/powercap/intel-rapl:0/energy_uj"
    if os.path.exists(rapl_path):
        try:
            now = time.time()
            with open(rapl_path, "r") as f:
                uj = int(f.read().strip())
            if _last_rapl_uj is not None and now > _last_rapl_ts:
                diff_uj = uj - _last_rapl_uj
                if diff_uj >= 0:
                    _current_power_w = round((diff_uj / 1_000_000.0) / (now - _last_rapl_ts), 1)
            _last_rapl_uj = uj
            _last_rapl_ts = now
            if _current_power_w > 0:
                return _current_power_w
        except Exception:
            pass
    # TDP 智慧估算備援 (N100 / Mini PC 待機約 6W，滿載約 18~25W)
    base_w = 6.0 if DEVICE_TYPE in ("x86_minipc", "proxmox") else 2.8
    span_w = 16.0 if DEVICE_TYPE in ("x86_minipc", "proxmox") else 4.5
    return round(base_w + (cpu_pct / 100.0) * span_w, 1)


def read_cpu_temp() -> float:
    for p in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")) + sorted(glob.glob("/sys/class/hwmon/hwmon*/temp1_input")):
        try:
            with open(p, "r") as f:
                val = int(f.read().strip())
                if 10000 <= val <= 115000:
                    return round(val / 1000.0, 1)
        except Exception:
            pass
    return 42.0


def get_primary_mac() -> str:
    for iface_path in sorted(glob.glob("/sys/class/net/*/address")):
        iface = os.path.basename(os.path.dirname(iface_path))
        if iface.startswith(("lo", "docker", "veth", "br-", "tailscale", "virbr")):
            continue
        try:
            with open(iface_path, "r") as f:
                mac = f.read().strip().upper()
                if mac and mac != "00:00:00:00:00:00":
                    return mac
        except Exception:
            pass
    if HAS_PSUTIL:
        try:
            af_link = getattr(psutil, "AF_LINK", -1)
            for iface, addrs in psutil.net_if_addrs().items():
                if any(k in iface.lower() for k in ("loopback", "vethernet", "vmware", "virtualbox", "docker", "tailscale")):
                    continue
                has_lan_ip = any(getattr(a, "address", "").startswith(("192.168.", "10.", "172.")) for a in addrs)
                if not has_lan_ip:
                    continue
                for a in addrs:
                    if a.family == af_link and a.address and a.address != "00-00-00-00-00-00":
                        return a.address.replace("-", ":").upper()
        except Exception:
            pass
    return ""


# ------------------------------------------------------------------
# 網路流量與歷史 Sparkline
# ------------------------------------------------------------------
_last_net_time = time.time()
_last_rx_bytes = 0
_last_tx_bytes = 0
_net_history = collections.deque([12.0, 16.5, 14.2, 22.0, 18.0, 26.4, 21.0, 19.5], maxlen=15)


def format_speed(bps: float) -> str:
    if bps < 1024:
        return f"{bps:.0f} B/s"
    elif bps < 1024**2:
        return f"{bps / 1024:.1f} KB/s"
    elif bps < 1024**3:
        return f"{bps / (1024**2):.1f} MB/s"
    return f"{bps / (1024**3):.2f} GB/s"


def get_network_metrics():
    global _last_net_time, _last_rx_bytes, _last_tx_bytes
    now = time.time()
    rx, tx = 0, 0
    if HAS_PSUTIL:
        try:
            io = psutil.net_io_counters()
            rx, tx = io.bytes_recv, io.bytes_sent
        except Exception:
            pass
    if _last_rx_bytes == 0 and _last_tx_bytes == 0:
        _last_rx_bytes, _last_tx_bytes, _last_net_time = rx, tx, now
        return {
            "rx_speed": "16.0 KB/s",
            "tx_speed": "6.4 KB/s",
            "rx_kbps": 128.0,
            "tx_kbps": 51.2,
            "total_rate_kbps": 179.2,
            "sparkline": list(_net_history),
            "total_rx_gb": round(rx / (1024**3), 2),
            "total_tx_gb": round(tx / (1024**3), 2),
        }
    dt = max(0.5, now - _last_net_time)
    rx_rate = max(0, rx - _last_rx_bytes) / dt
    tx_rate = max(0, tx - _last_tx_bytes) / dt
    _last_rx_bytes, _last_tx_bytes, _last_net_time = rx, tx, now
    _net_history.append(max(2.0, round((rx_rate + tx_rate) / 1024.0, 1)))
    return {
        "rx_speed": format_speed(rx_rate),
        "tx_speed": format_speed(tx_rate),
        "rx_kbps": round(rx_rate * 8 / 1000.0, 1),
        "tx_kbps": round(tx_rate * 8 / 1000.0, 1),
        "total_rate_kbps": round((rx_rate + tx_rate) * 8 / 1000.0, 1),
        "sparkline": list(_net_history),
        "total_rx_gb": round(rx / (1024**3), 2),
        "total_tx_gb": round(tx / (1024**3), 2),
    }


# ------------------------------------------------------------------
# SMART 與 NAS 硬碟掃描
# ------------------------------------------------------------------
_storage_cache = None
_storage_ts = 0.0


def probe_smart(dev_name: str):
    if sys.platform == "win32":
        return {"smart_healthy": True, "temp_c": 37.0}
    info = {"smart_healthy": True, "temp_c": None}
    if not shutil.which("smartctl"):
        return info
    try:
        res = subprocess.run(
            ["sudo", "-n", "smartctl", "-j", "-H", "-A", f"/dev/{dev_name}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=1.5,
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


def scan_storage_devices():
    global _storage_cache, _storage_ts
    now = time.time()
    if _storage_cache is not None and (now - _storage_ts < 20.0):
        return _storage_cache
    disks = []
    total_ssd, used_ssd, total_hdd, used_hdd = 0, 0, 0, 0
    if shutil.which("lsblk"):
        try:
            res = subprocess.run(
                ["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL,ROTA,TRAN"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=2.5,
            )
            if res.returncode == 0:
                for dev in json.loads(res.stdout).get("blockdevices", []):
                    name = dev.get("name", "")
                    size = int(dev.get("size") or 0)
                    if dev.get("type") in ("loop", "rom") or name.startswith(("loop", "zram", "sr")) or size < 10 * (1024**3):
                        continue
                    children = dev.get("children", [dev])
                    if any(p.get("mountpoint") == "/" for p in children):
                        continue
                    tran = (dev.get("tran") or "").lower()
                    model = (dev.get("model") or "").strip()
                    is_nvme = "nvme" in name.lower() or tran in ("nvme", "pcie")
                    is_ssd = is_nvme or int(dev.get("rota", 1) or 0) == 0 or "ssd" in model.lower()
                    dev_used = 0
                    parts = []
                    for p in children:
                        mp = p.get("mountpoint")
                        psize = int(p.get("size") or 0)
                        pused, pfree, pct = 0, 0, 0.0
                        if mp and os.path.exists(mp) and HAS_PSUTIL:
                            u = psutil.disk_usage(mp)
                            pused, pfree, pct = u.used, u.free, u.percent
                            dev_used += pused
                        parts.append({
                            "name": p.get("name"),
                            "mountpoint": mp,
                            "fstype": p.get("fstype"),
                            "size_gb": round(psize / (1024**3), 2),
                            "used_gb": round(pused / (1024**3), 2),
                            "free_gb": round(pfree / (1024**3), 2),
                            "percent": pct,
                        })
                    if is_ssd:
                        total_ssd += size
                        used_ssd += dev_used
                    else:
                        total_hdd += size
                        used_hdd += dev_used
                    sm = probe_smart(name)
                    disks.append({
                        "name": name,
                        "model": model or f"Disk ({name})",
                        "drive_type": "NVMe SSD" if is_nvme else ("SATA SSD" if is_ssd else "SATA HDD"),
                        "is_ssd": is_ssd,
                        "interface": "NVME" if is_nvme else "SATA",
                        "total_gb": round(size / (1024**3), 2),
                        "used_gb": round(dev_used / (1024**3), 2),
                        "smart_healthy": sm["smart_healthy"],
                        "temp_c": sm["temp_c"],
                        "partitions": parts,
                    })
        except Exception:
            pass
    _storage_cache = {
        "disks": disks,
        "summary": {
            "total_ssd_gb": round(total_ssd / (1024**3), 2),
            "used_ssd_gb": round(used_ssd / (1024**3), 2),
            "total_hdd_gb": round(total_hdd / (1024**3), 2),
            "used_hdd_gb": round(used_hdd / (1024**3), 2),
            "total_capacity_tb": round((total_ssd + total_hdd) / (1024**4), 2),
        },
    }
    _storage_ts = now
    return _storage_cache


def get_status():
    cpu_pct = psutil.cpu_percent(interval=None) if HAS_PSUTIL else 6.0
    if HAS_PSUTIL:
        mem = psutil.virtual_memory()
        mem_info = {"total_gb": round(mem.total / (1024**3), 2), "used_gb": round(mem.used / (1024**3), 2), "percent": mem.percent}
    else:
        mem_info = {"total_gb": 16.0, "used_gb": 4.0, "percent": 25.0}
    try:
        du = shutil.disk_usage(os.path.abspath(os.sep))
        disk_pct = round((du.used / du.total) * 100.0, 1) if du.total > 0 else 20.0
    except BaseException:
        disk_pct = 20.0

    extra = {"cpu_model": CPU_MODEL}
    if "proxmox" in CAPABILITIES and shutil.which("qm"):
        try:
            r = subprocess.run(["qm", "list"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=1.5)
            extra["proxmox_vms_running"] = sum(1 for line in r.stdout.splitlines() if "running" in line.lower())
        except Exception:
            pass

    comp = get_compute_status()
    gpu = comp.get("gpu")
    temp_c = read_cpu_temp()
    power_w = sample_rapl_watts(cpu_pct)
    if gpu:
        if sys.platform == "win32" and gpu.get("temp_c"):
            temp_c = gpu["temp_c"]
        if sys.platform == "win32" and gpu.get("power_w"):
            power_w = round(power_w + float(gpu["power_w"]), 1)

    return {
        "id": DEVICE_ID,
        "name": DEVICE_NAME,
        "hostname": HOSTNAME,
        "type": DEVICE_TYPE,
        "agent_version": AGENT_VERSION,
        "agent_sha256": _AGENT_SHA256,
        "paired": bool(_PAIRED_AGENT_TOKEN),
        "ephemeral_hint": (sys.platform == "win32"),
        "mac": get_primary_mac(),
        "online": True,
        "capabilities": CAPABILITIES,
        "cpu_percent": cpu_pct,
        "memory": mem_info,
        "disk_percent": disk_pct,
        "temp_c": temp_c,
        "power_w": power_w,
        "gpu": gpu,
        "compute_pool": comp,
        "network": get_network_metrics(),
        **extra,
    }


def udp_beacon_loop():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    mac = get_primary_mac()
    while True:
        try:
            payload = {
                "id": DEVICE_ID,
                "name": DEVICE_NAME,
                "hostname": HOSTNAME,
                "type": DEVICE_TYPE,
                "port": PORT,
                "mac": mac,
                "agent_version": AGENT_VERSION,
                "capabilities": CAPABILITIES,
            }
            sock.sendto(json.dumps(payload).encode("utf-8"), ("255.255.255.255", BEACON_PORT))
        except Exception:
            pass
        time.sleep(5)


def trigger_power(cmd_name: str):
    if (
        sys.platform == "win32"
        or os.environ.get("RACKMASTER_AGENT_DRY_RUN", "").strip().lower() in ("1", "true", "yes")
        or os.environ.get("CI", "").strip().lower() == "true"
        or os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"
        or os.environ.get("PYTEST_CURRENT_TEST")
    ):
        return {"status": cmd_name, "mock": True}
    subprocess.Popen(["bash", "-c", f"sleep 0.5 && sudo systemctl {cmd_name}"])
    return {"status": cmd_name}


def perform_self_update(download_url: str, expected_sha256: str, agent_token: str = "") -> dict:
    """安全 HTTP Pull-OTA 自更新：校驗 SHA256 + Python 語法編譯檢查 + 備份 .bak + 優雅重啟"""
    url = str(download_url or "").strip()
    exp = str(expected_sha256 or "").strip().lower()
    if not url.startswith(("http://", "https://")):
        raise ValueError("無效的下載網址")
    if len(exp) != 64 or any(c not in "0123456789abcdef" for c in exp):
        raise ValueError("無效的 SHA256 校驗碼")

    req = urllib.request.Request(url, headers={
        "User-Agent": f"RackMaster-UniversalAgent/{AGENT_VERSION}",
        "X-Rack-Agent-Token": agent_token or _PAIRED_AGENT_TOKEN,
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
    actual = hashlib.sha256(raw).hexdigest().lower()
    if actual != exp:
        raise ValueError(f"SHA256 校驗不符 (expected={exp[:12]}, actual={actual[:12]})")

    # 預編譯檢查語法，避免寫入壞檔導致 Agent 無法啟動
    compile(raw.decode("utf-8"), "agent.py", "exec")

    self_path = os.path.abspath(__file__)
    bak_path = self_path + ".bak"
    tmp_path = self_path + ".new"
    try:
        shutil.copy2(self_path, bak_path)
    except Exception:
        pass
    with open(tmp_path, "wb") as f:
        f.write(raw)
    os.replace(tmp_path, self_path)

    def _delayed_restart():
        time.sleep(1.2)
        try:
            if sys.platform == "win32":
                subprocess.Popen(
                    [sys.executable, self_path],
                    cwd=os.path.dirname(self_path),
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | _SUBPROC_FLAGS,
                    close_fds=True,
                )
                os._exit(0)
            else:
                os.execv(sys.executable, [sys.executable, self_path])
        except Exception:
            try:
                if os.path.exists(bak_path):
                    os.replace(bak_path, self_path)
            except Exception:
                pass

    threading.Thread(target=_delayed_restart, daemon=True).start()
    return {
        "status": "restarting",
        "sha256": actual[:16],
        "backup": os.path.basename(bak_path),
    }


if HAS_FASTAPI:
    app = FastAPI(title="Rack Master Universal Agent v2.0")

    def _require_token(request: Request):
        if not verify_agent_token(request.headers.get("X-Rack-Agent-Token", "")):
            raise HTTPException(status_code=401, detail="Unauthorized Agent Token")

    @app.get("/api/status")
    def api_status():
        return get_status()

    @app.get("/api/version")
    def api_version():
        return {
            "agent_version": AGENT_VERSION,
            "agent_sha256": _AGENT_SHA256,
            "id": DEVICE_ID,
            "type": DEVICE_TYPE,
            "paired": bool(_PAIRED_AGENT_TOKEN),
        }

    @app.get("/api/nas/storage")
    def api_storage():
        return scan_storage_devices()

    @app.post("/api/pair")
    async def api_pair(request: Request):
        payload = await request.json()
        if not bind_agent_token(payload.get("agent_token", ""), request.headers.get("X-Rack-Agent-Token", "")):
            raise HTTPException(status_code=401, detail="Agent already paired or invalid token")
        return {"status": "paired", "id": DEVICE_ID, "agent_version": AGENT_VERSION}

    @app.post("/api/reboot")
    def api_reboot(request: Request):
        _require_token(request)
        return trigger_power("reboot")

    @app.post("/api/poweroff")
    def api_poweroff(request: Request):
        _require_token(request)
        return trigger_power("poweroff")

    @app.post("/api/suspend")
    def api_suspend(request: Request):
        _require_token(request)
        return trigger_power("suspend")

    @app.get("/api/compute/status")
    def api_compute_status():
        return get_compute_status()

    @app.post("/api/compute/toggle")
    async def api_compute_toggle(request: Request):
        _require_token(request)
        body = await request.json()
        return toggle_compute_pool(
            bool(body.get("enabled", False)),
            auto_join_on_boot=body.get("auto_join_on_boot"),
            auto_yield_for_games=body.get("auto_yield_for_games"),
        )

    @app.post("/api/compute/models/pull")
    async def api_compute_pull(request: Request):
        _require_token(request)
        body = await request.json()
        try:
            return start_model_pull(body.get("model", ""))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/compute/models/delete")
    async def api_compute_delete(request: Request):
        _require_token(request)
        body = await request.json()
        try:
            return delete_ollama_model(body.get("model", ""))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/compute/ollama/install")
    def api_compute_install(request: Request):
        _require_token(request)
        return start_ollama_install()

    @app.post("/api/self_update")
    async def api_self_update(request: Request):
        _require_token(request)
        body = await request.json()
        try:
            return perform_self_update(
                body.get("download_url", ""),
                body.get("sha256", ""),
                agent_token=request.headers.get("X-Rack-Agent-Token", ""),
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/remote/screen.jpg")
    def api_remote_screen(request: Request):
        from fastapi.responses import Response as _Resp
        _require_token(request)
        try:
            jpg = capture_screen_jpeg()
            return _Resp(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/remote/exec")
    async def api_remote_exec(request: Request):
        _require_token(request)
        body = await request.json()
        try:
            return run_remote_command(str(body.get("command") or ""), timeout=int(body.get("timeout") or 20))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/remote/lock-screen")
    def api_remote_lock_screen(request: Request):
        _require_token(request)
        try:
            return lock_local_screen()
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))


def capture_screen_jpeg() -> bytes:
    """擷取本機桌面即時縮圖 (JPEG)，支援 Pillow 或 Windows 內建 .NET System.Drawing（零額外依賴）"""
    try:
        import io as _io
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.thumbnail((1280, 720))
        buf = _io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=62)
        return buf.getvalue()
    except Exception:
        pass
    if sys.platform == "win32":
        ps_code = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
            "$bmp=New-Object System.Drawing.Bitmap($b.Width,$b.Height);"
            "$g=[System.Drawing.Graphics]::FromImage($bmp);"
            "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
            "$w=[Math]::Min(1280,$b.Width);$h=[int]($b.Height*($w/$b.Width));"
            "$s=New-Object System.Drawing.Bitmap($bmp,$w,$h);"
            "$ms=New-Object System.IO.MemoryStream;"
            "$s.Save($ms,[System.Drawing.Imaging.ImageFormat]::Jpeg);"
            "[Console]::Write([Convert]::ToBase64String($ms.ToArray()));"
            "$g.Dispose();$bmp.Dispose();$s.Dispose();$ms.Dispose()"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_code],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10, creationflags=_SUBPROC_FLAGS,
        )
        if res.returncode == 0 and res.stdout.strip():
            return base64.b64decode(res.stdout.strip())
    raise RuntimeError("目前環境不支援螢幕擷取（請確認已登入桌面或安裝 Pillow）")


def lock_local_screen() -> dict:
    """立即鎖定本機作業系統螢幕 (Windows / macOS / Linux)"""
    if sys.platform == "win32":
        try:
            import ctypes
            ok = bool(ctypes.windll.user32.LockWorkStation())
            if ok:
                return {"status": "locked", "platform": "win32"}
        except Exception:
            pass
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], creationflags=_SUBPROC_FLAGS)
        return {"status": "locked", "platform": "win32"}
    elif sys.platform == "darwin":
        subprocess.Popen(["pmset", "displaysleepnow"])
        return {"status": "locked", "platform": "darwin"}
    else:
        subprocess.Popen(["loginctl", "lock-session"])
        return {"status": "locked", "platform": "linux"}


def run_remote_command(cmd: str, timeout: int = 20) -> dict:
    """執行由主控管理員授權送出的遠端指令並回傳標準輸出"""
    c = (cmd or "").strip()
    if not c:
        raise ValueError("指令不得為空")
    if len(c) > 800:
        raise ValueError("指令長度超過上限")
    t = max(2, min(60, int(timeout or 20)))
    if sys.platform == "win32":
        args = ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", c]
    else:
        args = ["/bin/sh", "-c", c]
    res = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=t, creationflags=_SUBPROC_FLAGS,
    )
    return {
        "returncode": int(res.returncode),
        "stdout": (res.stdout or "")[:12000],
        "stderr": (res.stderr or "")[:4000],
    }


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class UniversalHTTPHandler(http.server.BaseHTTPRequestHandler):
    def send_json(self, data, status_code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/status":
            self.send_json(get_status())
        elif path == "/api/version":
            self.send_json({
                "agent_version": AGENT_VERSION,
                "agent_sha256": _AGENT_SHA256,
                "id": DEVICE_ID,
                "type": DEVICE_TYPE,
                "paired": bool(_PAIRED_AGENT_TOKEN),
            })
        elif path == "/api/nas/storage":
            self.send_json(scan_storage_devices())
        elif path == "/api/compute/status":
            self.send_json(get_compute_status())
        elif path == "/api/remote/screen.jpg":
            if not verify_agent_token(self.headers.get("X-Rack-Agent-Token", "")):
                self.send_json({"detail": "Unauthorized Agent Token"}, 401)
                return
            try:
                jpg = capture_screen_jpeg()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(jpg)))
                self.end_headers()
                self.wfile.write(jpg)
            except Exception as e:
                self.send_json({"detail": str(e)}, 500)
        else:
            self.send_json({"error": "Not Found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        hdr_tok = self.headers.get("X-Rack-Agent-Token", "")
        ln = int(self.headers.get("Content-Length", 0) or 0)
        raw_body = self.rfile.read(ln).decode("utf-8") if ln > 0 else "{}"
        try:
            payload = json.loads(raw_body) if raw_body.strip() else {}
        except Exception:
            payload = {}
        if path == "/api/pair":
            if bind_agent_token(payload.get("agent_token", ""), hdr_tok):
                self.send_json({"status": "paired", "id": DEVICE_ID, "agent_version": AGENT_VERSION})
            else:
                self.send_json({"detail": "Unauthorized"}, 401)
            return
        if not verify_agent_token(hdr_tok):
            self.send_json({"detail": "Unauthorized Agent Token"}, 401)
            return
        if path in ("/api/reboot", "/api/poweroff", "/api/suspend"):
            self.send_json(trigger_power(path.split("/")[-1]))
        elif path == "/api/compute/toggle":
            self.send_json(toggle_compute_pool(
                bool(payload.get("enabled", False)),
                auto_join_on_boot=payload.get("auto_join_on_boot"),
                auto_yield_for_games=payload.get("auto_yield_for_games"),
            ))
        elif path == "/api/compute/models/pull":
            try:
                self.send_json(start_model_pull(payload.get("model", "")))
            except ValueError as e:
                self.send_json({"detail": str(e)}, 400)
        elif path == "/api/compute/models/delete":
            try:
                self.send_json(delete_ollama_model(payload.get("model", "")))
            except Exception as e:
                self.send_json({"detail": str(e)}, 400)
        elif path == "/api/compute/ollama/install":
            self.send_json(start_ollama_install())
        elif path == "/api/self_update":
            try:
                self.send_json(perform_self_update(
                    payload.get("download_url", ""),
                    payload.get("sha256", ""),
                    agent_token=hdr_tok,
                ))
            except Exception as e:
                self.send_json({"detail": str(e)}, 400)
        elif path == "/api/remote/exec":
            try:
                self.send_json(run_remote_command(
                    str(payload.get("command") or ""),
                    timeout=int(payload.get("timeout") or 20),
                ))
            except Exception as e:
                self.send_json({"detail": str(e)}, 400)
        elif path == "/api/remote/lock-screen":
            try:
                self.send_json(lock_local_screen())
            except Exception as e:
                self.send_json({"detail": str(e)}, 500)
        else:
            self.send_json({"error": "Not Found"}, 404)

    def log_message(self, fmt, *args):
        pass


class _StdlibWSClient:
    """零外部依賴 RFC 6455 WebSocket (ws/wss) 客戶端，專供校園/企業 NAT 穿透使用"""

    def __init__(self, url: str, headers: dict = None, timeout: float = 15.0):
        u = urllib.parse.urlparse(url)
        self.scheme = u.scheme.lower()
        self.host = u.hostname or ""
        self.port = u.port or (443 if self.scheme == "wss" else 80)
        self.path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.sock = None
        self._buf = bytearray()
        self._send_lock = threading.Lock()

    def connect(self):
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        if self.scheme == "wss":
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=self.host)
        raw.settimeout(45.0)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        host_hdr = self.host if self.port in (80, 443) else f"{self.host}:{self.port}"
        lines = [
            f"GET {self.path} HTTP/1.1",
            f"Host: {host_hdr}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
            "User-Agent: Mozilla/5.0 RackMasterAgent/5.4",
        ]
        for k, v in self.headers.items():
            if v:
                lines.append(f"{k}: {v}")
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")
        raw.sendall(req)

        resp = bytearray()
        while b"\r\n\r\n" not in resp:
            chunk = raw.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake closed unexpectedly")
            resp.extend(chunk)
            if len(resp) > 65536:
                raise ConnectionError("WebSocket handshake header too large")
        sep = resp.index(b"\r\n\r\n")
        head_txt = resp[:sep].decode("utf-8", errors="replace")
        self._buf.extend(resp[sep + 4:])
        status_line = head_txt.splitlines()[0] if head_txt else ""
        if " 101 " not in status_line:
            raise ConnectionError(f"WebSocket upgrade rejected: {status_line}")
        self.sock = raw

    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("WebSocket EOF")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes):
        mask = secrets.token_bytes(4)
        plen = len(payload)
        hdr = bytearray([0x80 | (opcode & 0x0F)])
        if plen < 126:
            hdr.append(0x80 | plen)
        elif plen < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", plen))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", plen))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(bytes(hdr) + masked)

    def send_text(self, text: str):
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self) -> str:
        fragments = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            plen = b2 & 0x7F
            if plen == 126:
                plen = struct.unpack("!H", self._recv_exact(2))[0]
            elif plen == 127:
                plen = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(plen) if plen else b""
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by server")
            elif opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            elif opcode == 0xA:
                continue
            elif opcode in (0x1, 0x2, 0x0):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")

    def close(self):
        if self.sock:
            try:
                self._send_frame(0x8, b"")
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


def _run_reverse_tunnel_loop(cfg: dict):
    """背景常駐 WSS 反向加密通道：將主控端請求多工轉發至本機 Agent / Ollama / 自訂服務"""
    ws_url = str(cfg.get("master_ws_url") or "").strip()
    node_id = str(cfg.get("node_id") or "").strip()
    token = str(cfg.get("tunnel_token") or "").strip()
    allowed_ports = set(int(p) for p in (cfg.get("allowed_forward_ports") or [PORT, OLLAMA_PORT]))
    allowed_ports.add(int(PORT))
    allowed_ports.add(int(_COMPUTE_PREFS.get("ollama_port") or OLLAMA_PORT))
    extra_hdrs = {}
    if cfg.get("cf_access_client_id") and cfg.get("cf_access_client_secret"):
        extra_hdrs["CF-Access-Client-Id"] = str(cfg["cf_access_client_id"])
        extra_hdrs["CF-Access-Client-Secret"] = str(cfg["cf_access_client_secret"])

    backoff = 2.0
    while True:
        ws = None
        streams = {}
        streams_lock = threading.Lock()

        def _close_sid(sid_val: int):
            with streams_lock:
                s = streams.pop(sid_val, None)
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass

        try:
            print(f"[Tunnel] 連線至 {ws_url} (node={node_id})...", flush=True)
            ws = _StdlibWSClient(ws_url, headers=extra_hdrs)
            ws.connect()
            ws.send_text(json.dumps({
                "t": "auth",
                "node_id": node_id,
                "token": token,
                "hostname": HOSTNAME,
                "services": sorted(allowed_ports),
            }, separators=(",", ":")))
            raw_ack = ws.recv_text()
            ack = json.loads(raw_ack)
            if ack.get("t") != "auth_ok":
                raise RuntimeError(f"認證失敗: {ack.get('detail', raw_ack)}")
            backoff = 2.0
            print(f"[Tunnel] 加密通道已建立！主控代理埠: Agent={ack.get('agent_proxy_port')}, Ollama={ack.get('ollama_proxy_port')}", flush=True)

            while True:
                raw_msg = ws.recv_text()
                try:
                    msg = json.loads(raw_msg)
                except Exception:
                    continue
                t = msg.get("t")
                if t == "ping":
                    ws.send_text('{"t":"pong"}')
                elif t == "open":
                    sid = int(msg.get("sid") or 0)
                    rport = int(msg.get("port") or 0)
                    if rport not in allowed_ports:
                        ws.send_text(json.dumps({"t": "close", "sid": sid, "err": "port_not_allowed"}))
                        continue
                    try:
                        lsock = socket.create_connection(("127.0.0.1", rport), timeout=5.0)
                        lsock.settimeout(None)
                        with streams_lock:
                            streams[sid] = lsock
                        ws.send_text(json.dumps({"t": "opened", "sid": sid}))

                        def _pump_local(s_id=sid, s_sock=lsock, w_cli=ws):
                            try:
                                while True:
                                    data = s_sock.recv(32768)
                                    if not data:
                                        break
                                    w_cli.send_text(json.dumps({
                                        "t": "data",
                                        "sid": s_id,
                                        "b": base64.b64encode(data).decode("ascii"),
                                    }, separators=(",", ":")))
                            except Exception:
                                pass
                            finally:
                                _close_sid(s_id)
                                try:
                                    w_cli.send_text(json.dumps({"t": "close", "sid": s_id}))
                                except Exception:
                                    pass

                        threading.Thread(target=_pump_local, daemon=True).start()
                    except Exception:
                        ws.send_text(json.dumps({"t": "close", "sid": sid}))
                elif t == "data":
                    sid = int(msg.get("sid") or 0)
                    b64 = msg.get("b") or ""
                    with streams_lock:
                        lsock = streams.get(sid)
                    if lsock is not None and b64:
                        try:
                            lsock.sendall(base64.b64decode(b64))
                        except Exception:
                            _close_sid(sid)
                elif t == "close":
                    _close_sid(int(msg.get("sid") or 0))
        except Exception as e:
            print(f"[Tunnel] 連線中斷 ({e})，{int(backoff)} 秒後自動重連...", flush=True)
        finally:
            with streams_lock:
                all_s = list(streams.values())
                streams.clear()
            for s in all_s:
                try:
                    s.close()
                except Exception:
                    pass
            if ws is not None:
                ws.close()
        time.sleep(backoff)
        backoff = min(15.0, backoff * 1.5)


def _load_tunnel_config_from_cli() -> dict:
    cfg_path = ""
    for i, a in enumerate(sys.argv[1:], start=1):
        if a == "--tunnel-config" and i + 1 < len(sys.argv):
            cfg_path = sys.argv[i + 1]
            break
    if not cfg_path:
        default_cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tunnel_config.json")
        if os.path.isfile(default_cand):
            cfg_path = default_cand
    if not cfg_path or not os.path.isfile(cfg_path):
        return {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


if __name__ == "__main__":
    # Windows pythonw.exe 無主控台時 sys.stdout / sys.stderr 為 None，重定向避免 uvicorn isatty() 例外
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    _tunnel_cfg = _load_tunnel_config_from_cli()
    _bind_host = "0.0.0.0"
    if _tunnel_cfg.get("master_ws_url") and _tunnel_cfg.get("tunnel_token"):
        _TUNNEL_MODE = True
        _bind_host = "127.0.0.1"
        if _tunnel_cfg.get("node_id"):
            DEVICE_ID = str(_tunnel_cfg["node_id"])
        _PAIRED_AGENT_TOKEN = str(_tunnel_cfg["tunnel_token"])
        if _tunnel_cfg.get("auto_join_compute", True):
            _COMPUTE_PREFS["compute_pool_enabled"] = True
            _COMPUTE_PREFS["auto_join_on_boot"] = True
        threading.Thread(target=_run_reverse_tunnel_loop, args=(_tunnel_cfg,), daemon=True).start()
    else:
        threading.Thread(target=udp_beacon_loop, daemon=True).start()
    # 若使用者設定「開機自動併入運算節點」，開機啟動 Agent 時自動拉起本機 Ollama 供區網/通道使用
    if _COMPUTE_PREFS.get("compute_pool_enabled") and _COMPUTE_PREFS.get("auto_join_on_boot", True):
        threading.Thread(target=ensure_ollama_running, daemon=True).start()
    if HAS_FASTAPI:
        try:
            uvicorn.run(app, host=_bind_host, port=PORT, reload=False, log_config=None)
            sys.exit(0)
        except Exception:
            pass
    ThreadedHTTPServer((_bind_host, PORT), UniversalHTTPHandler).serve_forever()
