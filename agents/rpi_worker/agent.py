import os
import sys
import subprocess
import socket
import json
import threading
import time
import urllib.parse
import http.server
import socketserver

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

try:
    from fastapi import FastAPI
    import uvicorn
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

HOSTNAME = socket.gethostname()
DEFAULT_ID = os.environ.get("AGENT_ID", "rpi_worker")
DEFAULT_NAME = os.environ.get("AGENT_NAME", HOSTNAME)
PORT = int(os.environ.get("AGENT_PORT", 9100))
BEACON_PORT = 9102

def get_cpu_load():
    """無 psutil 時讀取系統負載百分比"""
    try:
        with open("/proc/loadavg", "r") as f:
            parts = f.read().split()
            load1 = float(parts[0])
            cores = os.cpu_count() or 4
            return min(100.0, round((load1 / cores) * 100, 1))
    except Exception:
        return 0.0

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
    """讀取通用運算節點各項效能指標"""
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
            cpu_percent = 0.0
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
        "type": "rpi_worker",
        "online": True,
        "capabilities": ["homeassistant", "containers", "worker", "ssh"],
        "cpu_percent": cpu_percent,
        "memory": memory_data,
        "disk_percent": disk_percent,
        "temp_c": temp
    }

def trigger_reboot():
    subprocess.Popen(["sudo", "systemctl", "reboot"])
    return {"status": "rebooting"}

def trigger_poweroff():
    subprocess.Popen(["sudo", "systemctl", "poweroff"])
    return {"status": "powering_off"}

# -------------------------------------------------------------
# 模式 A: FastAPI 原生模式
# -------------------------------------------------------------
if HAS_FASTAPI:
    app = FastAPI(title="Worker Agent")

    @app.get("/api/status")
    def api_get_status():
        return get_status()

    @app.post("/api/reboot")
    def api_reboot():
        return trigger_reboot()

    @app.post("/api/poweroff")
    def api_poweroff():
        return trigger_poweroff()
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
        else:
            self.send_json({"error": "Not Found", "path": parsed.path}, status_code=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/reboot":
            self.send_json(trigger_reboot())
        elif parsed.path == "/api/poweroff":
            self.send_json(trigger_poweroff())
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
