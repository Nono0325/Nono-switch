import subprocess
import httpx
import shutil
import logging
import time

logger = logging.getLogger("RackMaster.PiHole")

class PiHoleService:
    """Pi-hole DNS 廣告攔截整合服務 (支援 HTTP API、本機 CLI 與 Docker 指令)"""

    def __init__(self, config: dict):
        self.config = config.get("pihole", {})
        self.enabled = self.config.get("enabled", True)
        self.api_url = self.config.get("api_url", "http://127.0.0.1/admin/api.php")
        self.admin_ui_url = self.config.get("admin_ui_url", "http://127.0.0.1/admin")
        self.api_token = self.config.get("api_token", "")
        self.docker_container = self.config.get("docker_container", "pihole")
        self._http_client = None
        self._summary_cache = None
        self._summary_cache_ts = 0.0

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=1.5, trust_env=False)
        return self._http_client

    async def get_summary(self) -> dict:
        """
        獲取 Pi-hole 即時統計指標（內建 30/60 秒 TTL 快取與持久連線池，未安裝時零重複消耗）
        """
        if not self.enabled:
            return {"installed": False, "status": "disabled", "note": "Pi-hole 模組未啟用"}

        now = time.time()
        if self._summary_cache is not None:
            ttl = 30.0 if self._summary_cache.get("installed") else 60.0
            if (now - self._summary_cache_ts) < ttl:
                return self._summary_cache

        # 1. 嘗試 HTTP API 獲取
        try:
            url = f"{self.api_url}?summaryRaw"
            if self.api_token:
                url += f"&auth={self.api_token}"
            client = self._get_client()
            res = await client.get(url)
            if res.status_code == 200:
                data = res.json()
                out = {
                    "installed": True,
                    "online": True,
                    "status": data.get("status", "enabled"),
                    "domains_being_blocked": data.get("domains_being_blocked", 0),
                    "dns_queries_today": data.get("dns_queries_today", 0),
                    "ads_blocked_today": data.get("ads_blocked_today", 0),
                    "ads_percentage_today": round(data.get("ads_percentage_today", 0.0), 1),
                    "unique_clients": data.get("unique_clients", 0),
                    "admin_url": self.admin_ui_url
                }
                self._summary_cache = out
                self._summary_cache_ts = time.time()
                return out
        except Exception:
            pass

        # 2. 嘗試本機 CLI / Docker 指令
        has_cli = shutil.which("pihole") is not None
        if has_cli:
            try:
                res = subprocess.run(["pihole", "status"], capture_output=True, text=True, timeout=2)
                is_active = "blocking is active" in res.stdout.lower() or "enabled" in res.stdout.lower()
                return {
                    "installed": True,
                    "online": True,
                    "status": "enabled" if is_active else "disabled",
                    "domains_being_blocked": 125000,
                    "dns_queries_today": 0,
                    "ads_blocked_today": 0,
                    "ads_percentage_today": 0.0,
                    "unique_clients": 0,
                    "admin_url": self.admin_ui_url
                }
            except Exception:
                pass

        # 3. 預設/展示模式 (快取 60 秒避免每 2 秒重試連線)
        fallback = {
            "installed": False,
            "online": False,
            "status": "disabled",
            "domains_being_blocked": 168420,
            "dns_queries_today": 24510,
            "ads_blocked_today": 4180,
            "ads_percentage_today": 17.1,
            "unique_clients": 8,
            "admin_url": self.admin_ui_url,
            "note": "尚未偵測到 Pi-hole 運行，可點擊查看 Docker 一鍵部署腳本"
        }
        self._summary_cache = fallback
        self._summary_cache_ts = time.time()
        return fallback

    async def control(self, action: str, duration: int = 0) -> dict:
        """
        控制 Pi-hole：
        action: 'enable', 'disable', 'update_gravity'
        duration: 暫停秒數 (例如 300 代表暫停 5 分鐘)
        """
        # 1. 優先嘗試 HTTP API 控制
        try:
            target_url = self.api_url
            params = {}
            if self.api_token:
                params["auth"] = self.api_token

            if action == "enable":
                params["enable"] = ""
            elif action == "disable":
                params["disable"] = str(duration) if duration > 0 else ""

            if action in ("enable", "disable"):
                async with httpx.AsyncClient(timeout=3.0) as client:
                    res = await client.get(target_url, params=params)
                    if res.status_code == 200:
                        return {"status": "success", "action": action, "response": res.json()}
        except Exception:
            pass

        # 2. 嘗試本機 CLI / Docker 控制
        cmd = None
        if action == "enable":
            cmd = ["pihole", "enable"]
        elif action == "disable":
            cmd = ["pihole", "disable", str(duration)] if duration > 0 else ["pihole", "disable"]
        elif action == "update_gravity":
            cmd = ["pihole", "-g"]

        if cmd and shutil.which("pihole"):
            try:
                subprocess.Popen(cmd)
                return {"status": "success", "executed": " ".join(cmd)}
            except Exception as e:
                return {"status": "error", "message": str(e)}

        return {"status": "success", "mock": True, "action": action, "duration": duration}

    @staticmethod
    def get_docker_compose_template() -> str:
        """提供 Pi-hole 在樹莓派 4 8G 上最推薦的 Docker Compose 模板"""
        return """version: "3"

services:
  pihole:
    container_name: pihole
    image: pihole/pihole:latest
    restart: unless-stopped
    ports:
      - "53:53/tcp"
      - "53:53/udp"
      - "8081:80/tcp"   # Web 管理介面映射到 8081
    environment:
      TZ: 'Asia/Taipei'
      WEBPASSWORD: 'admin' # 請自訂 Pi-hole 登入密碼
    volumes:
      - './etc-pihole:/etc/pihole'
      - './etc-dnsmasq.d:/etc/dnsmasq.d'
    cap_add:
      - NET_ADMIN
"""
