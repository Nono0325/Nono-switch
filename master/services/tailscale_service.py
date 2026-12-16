import time
import asyncio
import subprocess
import shutil
import json
import logging
import os
import platform

logger = logging.getLogger("RackMaster.Tailscale")

class TailscaleService:
    """Tailscale 遠端虛擬專網與子網路由 (Subnet Router) 服務"""

    def __init__(self, config: dict):
        self.config = config.get("tailscale", {})
        self.enabled = self.config.get("enabled", True)
        self.default_subnet = self.config.get("subnet_route", "192.168.1.0/24")
        self._status_cache = None
        self._status_cache_ts = 0.0

    def is_installed(self) -> bool:
        return shutil.which("tailscale") is not None

    async def get_status(self) -> dict:
        """獲取 Tailscale 即時連線狀態（15 秒 TTL 快取 + 非同步執行，零阻塞主迴圈）"""
        if not self.enabled:
            return {"installed": False, "online": False, "note": "Tailscale 模組已停用"}

        now = time.time()
        if self._status_cache is not None and (now - self._status_cache_ts) < 15.0:
            return self._status_cache

        if self.is_installed():
            try:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(
                    None,
                    lambda: subprocess.run(
                        ["tailscale", "status", "--json"],
                        capture_output=True, text=True, timeout=2.5
                    ),
                )
                if res.returncode == 0:
                    data = json.loads(res.stdout)
                    self_node = data.get("Self", {})
                    backend_state = data.get("BackendState", "Stopped")
                    online = (backend_state == "Running")

                    # 提取本機 Tailscale IPv4 與 IPv6
                    tailscale_ips = self_node.get("TailscaleIPs", [])
                    ipv4 = next((ip for ip in tailscale_ips if "." in ip), None)
                    ipv6 = next((ip for ip in tailscale_ips if ":" in ip), None)

                    # 檢查子網路由
                    routes = self_node.get("AllowedIPs", [])
                    is_subnet_router = any("/" in r for r in routes)

                    # 解析同一個 Tailnet 內的互聯設備 (手機、筆電等)
                    peers = []
                    for peer_key, peer in data.get("Peer", {}).items():
                        peer_ips = peer.get("TailscaleIPs", [])
                        p_ipv4 = next((ip for ip in peer_ips if "." in ip), "")
                        peers.append({
                            "name": peer.get("HostName", "Unknown"),
                            "dns_name": peer.get("DNSName", "").rstrip("."),
                            "os": peer.get("OS", "generic"),
                            "ip": p_ipv4,
                            "online": peer.get("Online", False),
                            "last_seen": peer.get("LastSeen", "")
                        })

                    # 檢查 Linux 內核 IP 轉發開關
                    ip_forward_active = False
                    if os.path.exists("/proc/sys/net/ipv4/ip_forward"):
                        try:
                            with open("/proc/sys/net/ipv4/ip_forward", "r") as f:
                                ip_forward_active = (f.read().strip() == "1")
                        except Exception:
                            pass

                    out = {
                        "installed": True,
                        "online": online,
                        "backend_state": backend_state,
                        "ipv4": ipv4,
                        "ipv6": ipv6,
                        "dns_name": self_node.get("DNSName", "").rstrip("."),
                        "hostname": self_node.get("HostName", ""),
                        "tailnet": data.get("CurrentTailnet", {}).get("Name", ""),
                        "is_subnet_router": is_subnet_router,
                        "advertised_routes": [self.default_subnet] if is_subnet_router else [],
                        "ip_forward_enabled": ip_forward_active,
                        "peers_count": len(peers),
                        "peers": peers
                    }
                    self._status_cache = out
                    self._status_cache_ts = time.time()
                    return out
            except Exception as e:
                logger.error(f"解析 Tailscale 狀態失敗: {e}")

        # 示範模式 / 尚未安裝提示 (快取 15 秒)
        fallback = {
            "installed": self.is_installed(),
            "online": False,
            "backend_state": "NeedsSetup",
            "ipv4": "100.88.64.12",
            "dns_name": "rack-pi4.tailnet-xyz.ts.net",
            "hostname": "rack-master",
            "tailnet": "HomeLab-Network",
            "is_subnet_router": True,
            "advertised_routes": [self.default_subnet],
            "ip_forward_enabled": True,
            "peers_count": 3,
            "peers": [
                {"name": "iPhone-15", "os": "iOS", "ip": "100.88.64.25", "online": True},
                {"name": "MacBook-Pro", "os": "macOS", "ip": "100.88.64.40", "online": True},
                {"name": "ThinkPad-Work", "os": "windows", "ip": "100.88.64.88", "online": False}
            ],
            "note": "Tailscale 模擬就緒，於樹莓派安裝後即可一鍵穿透回機架"
        }
        self._status_cache = fallback
        self._status_cache_ts = time.time()
        return fallback

    async def control(self, action: str, params: dict = None) -> dict:
        """
        Tailscale 操作：
        - 'up': 啟動連線
        - 'down': 關閉連線
        - 'enable_subnet': 開啟內核轉發並廣播整座機架內網 (192.168.1.0/24)
        - 'enable_ssh': 開啟 Tailscale 原生 SSH 安全登入
        """
        params = params or {}
        subnet = params.get("subnet", self.default_subnet)

        if not self.is_installed():
            return {"status": "mock", "action": action, "message": "尚未安裝 tailscale 命令列工具"}

        try:
            if action == "enable_subnet":
                # 1. 開啟 Linux IPv4 / IPv6 核心轉發
                if platform.system().lower() == "linux":
                    subprocess.run(["sudo", "sysctl", "-w", "net.ipv4.ip_forward=1"], check=False)
                    subprocess.run(["sudo", "sysctl", "-w", "net.ipv6.conf.all.forwarding=1"], check=False)
                # 2. 透過 tailscale up 宣告子網路由與啟用原生 SSH
                cmd = [
                    "sudo", "tailscale", "up",
                    f"--advertise-routes={subnet}",
                    "--accept-routes",
                    "--ssh",
                    "--reset"
                ]
                subprocess.Popen(cmd)
                return {"status": "success", "action": "enable_subnet", "routes": subnet}

            elif action == "up":
                subprocess.Popen(["sudo", "tailscale", "up", "--ssh"])
                return {"status": "success", "action": "up"}

            elif action == "down":
                subprocess.Popen(["sudo", "tailscale", "down"])
                return {"status": "success", "action": "down"}

        except Exception as e:
            return {"status": "error", "message": str(e)}

        return {"status": "error", "message": f"未知的動作: {action}"}
