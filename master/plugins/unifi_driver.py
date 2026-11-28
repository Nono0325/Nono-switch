# ==============================================================================
#  Rack Master v2.0 - Ubiquiti UniFi Network / UDM Pro 驅動插件 (Pro Tier)
# ==============================================================================

import ssl
import json
import http.cookiejar
import urllib.request
from typing import Dict, Any
from plugins.base import BaseNetworkDriver


class UniFiDriver(BaseNetworkDriver):
    driver_id = "unifi"
    display_name = "Ubiquiti UniFi OS / Dream Machine / Network Controller"
    device_kind = "router"
    tier = "pro"
    fields_schema = [
        {"key": "ip", "label": "UniFi 控制器 IP", "type": "text", "required": True},
        {"key": "port", "label": "HTTPS 端口", "type": "number", "default": 443},
        {"key": "site", "label": "Site 代碼", "type": "text", "default": "default"},
        {"key": "username", "label": "本地管理員帳號", "type": "text", "required": True},
        {"key": "password", "label": "密碼", "type": "password", "required": True},
    ]

    def probe(self) -> Dict[str, Any]:
        port = int(self.config.get("port") or 443)
        site = self.config.get("site") or "default"
        username = self.config.get("username") or ""
        password = self.config.get("password") or ""

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(cj))

        base = f"https://{self.ip}:{port}"
        try:
            login_payload = json.dumps({"username": username, "password": password}).encode("utf-8")
            for login_ep, api_prefix in [("/api/auth/login", "/proxy/network"), ("/api/login", "")]:
                try:
                    req = urllib.request.Request(f"{base}{login_ep}", data=login_payload, headers={"Content-Type": "application/json"})
                    opener.open(req, timeout=2.5)
                    health_req = urllib.request.Request(f"{base}{api_prefix}/api/s/{site}/stat/health")
                    with opener.open(health_req, timeout=2.5) as resp:
                        hdata = json.loads(resp.read().decode("utf-8")).get("data", [])
                    wan_sub = next((x for x in hdata if x.get("subsystem") == "wan"), {})
                    wlan_sub = next((x for x in hdata if x.get("subsystem") == "wlan"), {})
                    lan_sub = next((x for x in hdata if x.get("subsystem") == "lan"), {})
                    client_cnt = int(wlan_sub.get("num_user", 0)) + int(lan_sub.get("num_user", 0))
                    return {
                        "id": self.config.get("id", "unifi_gateway"),
                        "name": self.name,
                        "model": wan_sub.get("gw_name", "UniFi Gateway"),
                        "driver": self.driver_id,
                        "type": "router",
                        "category": "網路",
                        "ip": self.ip,
                        "online": True,
                        "wan_ip": wan_sub.get("wan_ip", ""),
                        "client_count": client_cnt,
                        "cpu_percent": float(wan_sub.get("gw_system-stats", {}).get("cpu", 8.0)),
                        "memory": {
                            "total_gb": 4.0,
                            "used_gb": round(4.0 * float(wan_sub.get("gw_system-stats", {}).get("mem", 35.0)) / 100.0, 2),
                            "percent": float(wan_sub.get("gw_system-stats", {}).get("mem", 35.0)),
                        },
                        "capabilities": ["router", "unifi", "wan_gateway", "wifi", "web_managed"],
                    }
                except Exception:
                    continue
            raise RuntimeError("UniFi Controller 驗證或連線失敗")
        except Exception as e:
            return {
                "id": self.config.get("id", "unifi_gateway"),
                "name": self.name,
                "model": "UniFi Gateway",
                "driver": self.driver_id,
                "type": "router",
                "category": "網路",
                "ip": self.ip,
                "online": False,
                "error": str(e),
                "capabilities": ["router", "unifi"],
            }
