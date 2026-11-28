# ==============================================================================
#  Rack Master v2.0 - OpenWrt JSON-RPC (ubus) 軟路由驅動插件
# ==============================================================================

import json
import urllib.request
from typing import Dict, Any
from plugins.base import BaseNetworkDriver


class OpenWrtDriver(BaseNetworkDriver):
    driver_id = "openwrt"
    display_name = "OpenWrt / ImmortalWrt 軟路由 (ubus RPC)"
    device_kind = "router"
    tier = "community"
    fields_schema = [
        {"key": "ip", "label": "路由器 IP", "type": "text", "required": True},
        {"key": "username", "label": "管理員帳號", "type": "text", "default": "root"},
        {"key": "password", "label": "管理員密碼", "type": "password", "required": True},
    ]

    def _ubus_call(self, token: str, obj: str, method: str, params: dict = None) -> dict:
        url = f"http://{self.ip}/ubus"
        body = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "call",
            "params": [token, obj, method, params or {}],
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            res = data.get("result") or []
            return res[1] if len(res) > 1 and isinstance(res[1], dict) else {}

    def probe(self) -> Dict[str, Any]:
        username = self.config.get("username") or "root"
        password = self.config.get("password") or ""
        try:
            login_res = self._ubus_call(
                "00000000000000000000000000000000",
                "session",
                "login",
                {"username": username, "password": password},
            )
            token = login_res.get("ubus_rpc_session")
            if not token:
                raise RuntimeError("OpenWrt ubus login failed")
            sys_info = self._ubus_call(token, "system", "info")
            board_info = self._ubus_call(token, "system", "board")
            mem = sys_info.get("memory", {})
            total_b = int(mem.get("total") or 1)
            free_b = int(mem.get("free") or 0) + int(mem.get("buffered") or 0) + int(mem.get("cached") or 0)
            used_b = max(0, total_b - free_b)
            loads = sys_info.get("load") or [0]
            cpu_pct = min(100.0, round((float(loads[0]) / 65536.0) * 25.0, 1))
            return {
                "id": self.config.get("id", "openwrt_router"),
                "name": self.name,
                "model": board_info.get("model", "OpenWrt Router"),
                "firmware": board_info.get("release", {}).get("description", "OpenWrt"),
                "driver": self.driver_id,
                "type": "router",
                "category": "網路",
                "ip": self.ip,
                "online": True,
                "uptime_secs": int(sys_info.get("uptime") or 0),
                "cpu_percent": cpu_pct,
                "memory": {
                    "total_gb": round(total_b / (1024**3), 2),
                    "used_gb": round(used_b / (1024**3), 2),
                    "percent": round((used_b / total_b) * 100.0, 1),
                },
                "capabilities": ["router", "openwrt", "wan_gateway", "dhcp", "web_managed"],
            }
        except Exception as e:
            return {
                "id": self.config.get("id", "openwrt_router"),
                "name": self.name,
                "model": "OpenWrt Router",
                "driver": self.driver_id,
                "type": "router",
                "category": "網路",
                "ip": self.ip,
                "online": False,
                "error": str(e),
                "capabilities": ["router", "openwrt"],
            }
