# ==============================================================================
#  Rack Master v2.0 - MikroTik RouterOS v7 REST API 驅動插件 (Pro Tier)
# ==============================================================================

import ssl
import json
import base64
import urllib.request
from typing import Dict, Any
from plugins.base import BaseNetworkDriver


class MikroTikDriver(BaseNetworkDriver):
    driver_id = "mikrotik"
    display_name = "MikroTik RouterOS v7 (REST API)"
    device_kind = "router"
    tier = "pro"
    fields_schema = [
        {"key": "ip", "label": "RouterOS IP", "type": "text", "required": True},
        {"key": "use_https", "label": "使用 HTTPS", "type": "boolean", "default": False},
        {"key": "username", "label": "帳號", "type": "text", "default": "admin"},
        {"key": "password", "label": "密碼", "type": "password", "required": True},
    ]

    def probe(self) -> Dict[str, Any]:
        scheme = "https" if self.config.get("use_https") else "http"
        username = self.config.get("username") or "admin"
        password = self.config.get("password") or ""
        auth_b64 = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        headers = {"Authorization": f"Basic {auth_b64}"}

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        try:
            req = urllib.request.Request(f"{scheme}://{self.ip}/rest/system/resource", headers=headers)
            with urllib.request.urlopen(req, timeout=2.5, context=ctx if scheme == "https" else None) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            total_mem = int(res.get("total-memory") or 1)
            free_mem = int(res.get("free-memory") or 0)
            used_mem = max(0, total_mem - free_mem)
            return {
                "id": self.config.get("id", "mikrotik_router"),
                "name": self.name,
                "model": res.get("board-name", "MikroTik RouterBoard"),
                "firmware": res.get("version", "RouterOS v7"),
                "driver": self.driver_id,
                "type": "router",
                "category": "網路",
                "ip": self.ip,
                "online": True,
                "cpu_percent": float(res.get("cpu-load") or 0.0),
                "memory": {
                    "total_gb": round(total_mem / (1024**3), 2),
                    "used_gb": round(used_mem / (1024**3), 2),
                    "percent": round((used_mem / total_mem) * 100.0, 1),
                },
                "capabilities": ["router", "mikrotik", "wan_gateway", "web_managed"],
            }
        except Exception as e:
            return {
                "id": self.config.get("id", "mikrotik_router"),
                "name": self.name,
                "model": "MikroTik RouterOS",
                "driver": self.driver_id,
                "type": "router",
                "category": "網路",
                "ip": self.ip,
                "online": False,
                "error": str(e),
                "capabilities": ["router", "mikrotik"],
            }
