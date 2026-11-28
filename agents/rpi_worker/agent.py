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

import hmac
import stat

AGENT_VERSION = "2.0.0"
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

def verify_agent_token(provided_token):
    if not _PAIRED_AGENT_TOKEN:
        return True
    if not provided_token:
        return False
    return hmac.compare_digest(str(provided_token).strip(), _PAIRED_AGENT_TOKEN)

def bind_agent_token(new_token, current_header_token=""):
    global _PAIRED_AGENT_TOKEN
    if _PAIRED_AGENT_TOKEN and not verify_agent_token(current_header_token):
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

HOSTNAME = socket.gethostname()
DEFAULT_ID = os.environ.get("AGENT_ID", "rpi_worker")
DEFAULT_NAME = os.environ.get("AGENT_NAME", HOSTNAME)
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = 9102

# -------------------------------------------------------------
# 網路即時傳輸率與波動歷史追蹤器
# -------------------------------------------------------------
_last_net_time = time.time()
_last_rx_bytes = 0
_last_tx_bytes = 0
_net_history = collections.deque([8.5, 12.0, 10.2, 19.5, 16.0, 28.4, 22.1, 15.0, 18.2, 20.0], maxlen=15)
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
                "rx_speed": "18.2 KB/s",
                "tx_speed": "5.6 KB/s",
                "rx_kbps": 145.6,
                "tx_kbps": 44.8,
                "total_rate_kbps": 190.4,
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
        _net_history.append(max(1.5, total_rate_kB_s))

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

_last_cpu_idle = 0
_last_cpu_total = 0
_current_cpu_percent = 5.0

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

def get_cpu_load():
    return _current_cpu_percent

def get_mem_info():
    """無 psutil 時讀取記憶體資訊"""
    try:
        meminfo = {}
        with open("/proc/meminfo", "r") as f:
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    meminfo[parts[0].strip()] = int(parts[1].split()[0])
        total_kb = meminfo.get("MemTotal", 1024 * 1024)
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
        used_kb = total_kb - avail_kb
        return {
            "total_gb": round(total_kb / (1024 * 1024), 2),
            "used_gb": round(used_kb / (1024 * 1024), 2),
            "percent": round((used_kb / total_kb) * 100, 1)
        }
    except Exception:
        return {"total_gb": 4.0, "used_gb": 1.0, "percent": 25.0}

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

def udp_beacon_loop():
    """自動向局域網廣播信標，使中控主機動態發現並同步 IP"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    beacon_data = {
        "id": DEFAULT_ID,
        "name": DEFAULT_NAME,
        "type": "rpi_worker",
        "port": PORT,
        "agent_version": AGENT_VERSION,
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

def get_status():
    """讀取通用運算節點各項效能指標 (CPU, RAM, 磁碟, 溫度, 網路波動)"""
    if HAS_PSUTIL:
        try:
            cpu_percent = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            memory_data = {
                "total_gb": round(mem.total / (1024**3), 2),
                "used_gb": round(mem.used / (1024**3), 2),
                "percent": mem.percent
            }
            disk_percent = psutil.disk_usage("/").percent
        except Exception:
            cpu_percent = 5.0
            memory_data = {"total_gb": 4.0, "used_gb": 1.0, "percent": 25.0}
            disk_percent = 20.0
    else:
        cpu_percent = get_cpu_load()
        memory_data = get_mem_info()
        disk_percent = get_disk_percent("/")

    temp = None
    for p in ["/sys/class/thermal/thermal_zone0/temp", "/sys/devices/virtual/thermal/thermal_zone0/temp"]:
        if os.path.exists(p):
            try:
                with open(p, "r") as f:
                    temp = round(int(f.read().strip()) / 1000.0, 1)
                    break
            except Exception:
                pass

    return {
        "id": DEFAULT_ID,
        "name": DEFAULT_NAME,
        "hostname": HOSTNAME,
        "type": "rpi_worker",
        "agent_version": AGENT_VERSION,
        "paired": bool(_PAIRED_AGENT_TOKEN),
        "online": True,
        "capabilities": ["homeassistant", "containers", "worker", "ssh"],
        "cpu_percent": cpu_percent,
        "memory": memory_data,
        "disk_percent": disk_percent,
        "temp_c": temp,
        "power_w": round(2.4 + (cpu_percent / 100.0) * 3.8, 1),
        "network": get_network_metrics()
    }

def trigger_reboot():
    if sys.platform == "win32":
        return {"status": "rebooting", "mock": True}
    subprocess.Popen(["sudo", "systemctl", "reboot"])
    return {"status": "rebooting"}

def trigger_poweroff():
    if sys.platform == "win32":
        return {"status": "powering_off", "mock": True}
    subprocess.Popen(["bash", "-c", "sleep 0.5 && sudo systemctl poweroff"])
    return {"status": "powering_off"}

def trigger_suspend():
    if sys.platform == "win32":
        return {"status": "suspending", "mock": True}
    subprocess.Popen(["bash", "-c", "sleep 0.5 && sudo systemctl suspend"])
    return {"status": "suspending"}

# -------------------------------------------------------------
# 模式 A: FastAPI 原生模式
# -------------------------------------------------------------
if HAS_FASTAPI:
    app = FastAPI(title="Worker Agent")

    def _require_token(request: Request):
        if not verify_agent_token(request.headers.get("X-Rack-Agent-Token", "")):
            raise HTTPException(status_code=401, detail="Unauthorized Agent Token")

    @app.get("/api/status")
    def api_get_status():
        return get_status()

    @app.get("/api/version")
    def api_get_version():
        return {"agent_version": AGENT_VERSION, "id": DEFAULT_ID, "paired": bool(_PAIRED_AGENT_TOKEN)}

    @app.post("/api/pair")
    async def api_pair(request: Request):
        payload = await request.json()
        if not bind_agent_token(payload.get("agent_token", ""), request.headers.get("X-Rack-Agent-Token", "")):
            raise HTTPException(status_code=401, detail="Agent already paired or invalid token")
        return {"status": "paired", "id": DEFAULT_ID, "agent_version": AGENT_VERSION}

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
    # 模式 B: ASGI 相容 Callable
    async def app(scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "GET")
            status_code = 200
            if method == "GET" and path == "/api/status":
                body = json.dumps(get_status()).encode("utf-8")
            elif method == "POST" and path == "/api/reboot":
                body = json.dumps(trigger_reboot()).encode("utf-8")
            elif method == "POST" and path == "/api/poweroff":
                body = json.dumps(trigger_poweroff()).encode("utf-8")
            elif method == "POST" and path == "/api/suspend":
                body = json.dumps(trigger_suspend()).encode("utf-8")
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
# 模式 C: Python 標準庫原生輕量 HTTP 伺服器 (零外部依賴)
# -------------------------------------------------------------
class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class RpiHTTPHandler(http.server.BaseHTTPRequestHandler):
    def send_json(self, data, status_code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/status":
            self.send_json(get_status())
        elif parsed.path == "/api/version":
            self.send_json({"agent_version": AGENT_VERSION, "id": DEFAULT_ID, "paired": bool(_PAIRED_AGENT_TOKEN)})
        else:
            self.send_json({"error": "Not Found", "path": parsed.path}, status_code=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        hdr_tok = self.headers.get("X-Rack-Agent-Token", "")
        if parsed.path == "/api/pair":
            length = int(self.headers.get("Content-Length", 0) or 0)
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw_body or "{}")
            if bind_agent_token(payload.get("agent_token", ""), hdr_tok):
                self.send_json({"status": "paired", "id": DEFAULT_ID, "agent_version": AGENT_VERSION})
            else:
                self.send_json({"detail": "Agent already paired or invalid token"}, status_code=401)
            return

        if not verify_agent_token(hdr_tok):
            self.send_json({"detail": "Unauthorized Agent Token"}, status_code=401)
            return

        if parsed.path == "/api/reboot":
            self.send_json(trigger_reboot())
        elif parsed.path == "/api/poweroff":
            self.send_json(trigger_poweroff())
        elif parsed.path == "/api/suspend":
            self.send_json(trigger_suspend())
        else:
            self.send_json({"error": "Not Found", "path": parsed.path}, status_code=404)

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
    server = ThreadedHTTPServer(("0.0.0.0", PORT), RpiHTTPHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
