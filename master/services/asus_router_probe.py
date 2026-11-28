import subprocess
import time
import platform
import logging
import urllib.request
import urllib.parse
import http.cookiejar
import base64
import json
import re
import collections
import threading

logger = logging.getLogger("RackMaster.AsusRouter")

class AsusRouterProbe:
    """ASUS 路由器 (AsusWRT / RT-AC1200 V2 等) 狀態監控與採集服務"""

    def __init__(self, ip: str = "192.168.50.1", username: str = "Nono", password: str = "50915133"):
        self.ip = ip
        self.username = username
        self.password = password
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookie_jar))
        self.last_login_time = 0
        self.session_valid = False

        # 網路速率與波動追蹤
        self._lock = threading.Lock()
        self._last_net_time = 0.0
        self._last_rx_bytes = 0
        self._last_tx_bytes = 0
        self._sparkline = collections.deque([12.0, 18.5, 25.0, 20.4, 35.0, 42.1, 30.0, 28.5, 36.0, 40.0], maxlen=15)

        # CPU 計算追蹤
        self._last_cpu_time = 0.0
        self._last_cpu_total = 0
        self._last_cpu_usage = 0
        self._cached_cpu_percent = 5.0

        # 硬體資訊快取 (避免頻繁調用靜態 NVRAM)
        self._hw_cache = {}
        self._hw_cache_time = 0.0

    def ping(self) -> dict:
        """輕量 ICMP 探測，獲取路由器是否在線與延遲"""
        param = "-n" if platform.system().lower() == "windows" else "-c"
        timeout_param = "-w" if platform.system().lower() == "windows" else "-W"

        start_time = time.time()
        try:
            res = subprocess.run(
                ["ping", param, "1", timeout_param, "1000", self.ip],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=2
            )
            elapsed_ms = round((time.time() - start_time) * 1000, 2)
            online = (res.returncode == 0)
            return {
                "online": online,
                "latency_ms": elapsed_ms if online else None
            }
        except Exception:
            return {"online": False, "latency_ms": None}

    def _login(self) -> bool:
        """登入 AsusWRT Web 管理介面並儲存 Session asus_token Cookie"""
        if not self.username or not self.password:
            return False
        try:
            self.cookie_jar.clear()
            auth_str = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
            login_data = urllib.parse.urlencode({
                "group_id": "",
                "action_mode": "",
                "action_script": "",
                "action_wait": "5",
                "current_page": "Main_Login.asp",
                "next_page": "index.asp",
                "login_authorization": auth_str
            }).encode("utf-8")

            req = urllib.request.Request(
                f"http://{self.ip}/login.cgi",
                data=login_data,
                headers={
                    "User-Agent": "RackMaster-Probe/1.0",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": f"http://{self.ip}/Main_Login.asp"
                }
            )
            with self.opener.open(req, timeout=3.0) as resp:
                _ = resp.read(512)
            cookies = [c.name for c in self.cookie_jar]
            if "asus_token" in cookies:
                self.session_valid = True
                self.last_login_time = time.time()
                logger.info(f"ASUS 路由器 ({self.ip}) 登入成功，已取得 asus_token")
                return True
        except Exception as e:
            logger.debug(f"ASUS 路由器 Web 登入失敗: {e}")
        self.session_valid = False
        return False

    def _ensure_session(self) -> bool:
        """確保 Session 在有效期限內 (5 分鐘重新驗證)"""
        if not self.session_valid or (time.time() - self.last_login_time > 300):
            return self._login()
        return True

    def _get_hook(self, hook: str, allow_retry: bool = True) -> str:
        """調用 AsusWRT appGet.cgi 接口獲取 NVRAM 或系統指標 (最多單次重試，防止遞迴死鎖)"""
        if not self._ensure_session():
            return ""
        url = f"http://{self.ip}/appGet.cgi?hook={urllib.parse.quote(hook)}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "RackMaster-Probe/1.0",
                "Referer": f"http://{self.ip}/index.asp"
            }
        )
        try:
            with self.opener.open(req, timeout=2.5) as resp:
                body = resp.read().decode("utf-8", errors="ignore").strip()
                if "Main_Login.asp" in body:
                    self.session_valid = False
                    if allow_retry and self._login():
                        return self._get_hook(hook, allow_retry=False)
                    return ""
                return body
        except Exception as e:
            logger.debug(f"ASUS appGet.cgi 讀取失敗 ({hook}): {e}")
            return ""

    def _parse_netdev(self, text: str) -> dict:
        """解析 netdev(eth0) 輸出之各網卡位元組計數"""
        data = {}
        for line in text.splitlines():
            m = re.search(r"'(BRIDGE|INTERNET|WIRED|WIRELESS0|WIRELESS1)':\{rx:(0x[0-9a-fA-F]+),tx:(0x[0-9a-fA-F]+)\}", line)
            if m:
                iface = m.group(1)
                rx = int(m.group(2), 16)
                tx = int(m.group(3), 16)
                data[iface] = {"rx": rx, "tx": tx}
        return data

    def _format_speed(self, bps: float) -> str:
        if bps < 1024:
            return f"{bps:.0f} B/s"
        elif bps < 1024 * 1024:
            return f"{bps / 1024.0:.1f} KB/s"
        elif bps < 1024 * 1024 * 1024:
            return f"{bps / (1024.0 * 1024.0):.1f} MB/s"
        else:
            return f"{bps / (1024.0 * 1024.0 * 1024.0):.2f} GB/s"

    def query_hardware_info(self) -> dict:
        """獲取路由器靜態硬體與無線網路配置 (快取 60 秒)"""
        now = time.time()
        if self._hw_cache and (now - self._hw_cache_time < 60):
            return self._hw_cache

        info = {
            "model": "ASUS RT-AC1200_V2",
            "firmware": "3.0.0.4.382",
            "mac": "08:BF:B8:0A:D4:80",
            "lan_ip": self.ip,
            "wan_ip": "192.168.91.22",
            "wifi_24g_ssid": "Nono_2.4",
            "wifi_5g_ssid": "Nono",
            "admin_url": f"http://{self.ip}/"
        }

        # 批次讀取關鍵 NVRAM
        for nv, key in [
            ("productid", "model"),
            ("firmver", "_ver"),
            ("buildno", "_bld"),
            ("label_mac", "mac"),
            ("wan0_ipaddr", "wan_ip"),
            ("wl0_ssid", "wifi_24g_ssid"),
            ("wl1_ssid", "wifi_5g_ssid"),
        ]:
            raw = self._get_hook(f"nvram_get({nv})")
            if raw and raw.startswith("{"):
                try:
                    p = json.loads(raw)
                    val = p.get(nv)
                    if val:
                        info[key] = val
                except Exception:
                    pass

        if "_ver" in info and "_bld" in info:
            info["firmware"] = f"{info['_ver']}.{info['_bld']}"
        elif "_ver" in info:
            info["firmware"] = info["_ver"]

        info.pop("_ver", None)
        info.pop("_bld", None)

        self._hw_cache = info
        self._hw_cache_time = now
        return info

    def query_clients(self) -> dict:
        """獲取當前路由器已連線的設備列表與統計"""
        raw = self._get_hook("get_clientlist()")
        if not raw or not raw.startswith("{"):
            return {
                "total_count": 0,
                "online_count": 0,
                "wifi_count": 0,
                "wired_count": 0,
                "devices": []
            }

        try:
            parsed = json.loads(raw)
            client_map = parsed.get("get_clientlist", {})
            devices = []
            online_count = 0
            wifi_count = 0
            wired_count = 0

            for mac, c in client_map.items():
                if not isinstance(c, dict):
                    continue
                is_online = (c.get("isOnline") == "1")
                is_wl = (c.get("isWL") == "1")
                if is_online:
                    online_count += 1
                    if is_wl:
                        wifi_count += 1
                    else:
                        wired_count += 1

                dev_entry = {
                    "mac": mac,
                    "ip": c.get("ip", ""),
                    "name": c.get("name") or c.get("nickName") or "Unknown",
                    "online": is_online,
                    "is_wireless": is_wl,
                    "rssi": c.get("rssi", ""),
                    "ip_method": c.get("ipMethod", "DHCP")
                }
                devices.append(dev_entry)

            return {
                "total_count": len(client_map),
                "online_count": online_count,
                "wifi_count": wifi_count,
                "wired_count": wired_count,
                "devices": devices[:15]  # 保留前 15 台摘要
            }
        except Exception as e:
            logger.debug(f"解析客戶端列表失敗: {e}")
            return {
                "total_count": 0,
                "online_count": 0,
                "wifi_count": 0,
                "wired_count": 0,
                "devices": []
            }

    def get_router_data(self) -> dict:
        """獲取路由器綜合即時監控數據 (CPU, RAM, 廣域網 WAN 吞吐波動, 客戶端統計)"""
        ping_res = self.ping()
        online = ping_res["online"]

        if not online:
            return {
                "online": False,
                "ip": self.ip,
                "latency_ms": None,
                "name": "ASUS 路由器 (RT-AC1200 V2)",
                "model": "ASUS RT-AC1200_V2",
                "admin_url": f"http://{self.ip}/",
                "cpu_percent": 0.0,
                "memory": {"total_gb": 0.06, "used_gb": 0.0, "percent": 0.0},
                "network": {
                    "rx_speed": "0 B/s", "tx_speed": "0 B/s",
                    "rx_kbps": 0.0, "tx_kbps": 0.0, "total_rate_kbps": 0.0,
                    "sparkline": [0.0] * 10, "total_rx_gb": 0.0, "total_tx_gb": 0.0
                },
                "router_info": {
                    "wan_ip": "--", "wifi_24g_ssid": "Nono_2.4", "wifi_5g_ssid": "Nono",
                    "clients_online": 0, "clients_wifi": 0, "clients_wired": 0
                }
            }

        hw_info = self.query_hardware_info()
        now = time.time()

        # 1. CPU 負載計算
        raw_cpu = self._get_hook("cpu_usage()")
        cpu_percent = self._cached_cpu_percent
        if raw_cpu and raw_cpu.startswith("{"):
            try:
                cpu_dict = json.loads(raw_cpu).get("cpu_usage", {}).get("cpu0", {})
                total = int(cpu_dict.get("total", 0))
                usage = int(cpu_dict.get("usage", 0))
                if self._last_cpu_total > 0 and total > self._last_cpu_total:
                    delta_total = total - self._last_cpu_total
                    delta_usage = usage - self._last_cpu_usage
                    cpu_percent = round(min(100.0, max(0.0, (delta_usage / delta_total) * 100.0)), 1)
                    self._cached_cpu_percent = cpu_percent
                self._last_cpu_total = total
                self._last_cpu_usage = usage
            except Exception:
                pass

        # 2. 記憶體計算
        raw_mem = self._get_hook("memory_usage()")
        mem_data = {"total_gb": 0.06, "used_gb": 0.05, "percent": 82.0}
        if raw_mem and raw_mem.startswith("{"):
            try:
                mem_dict = json.loads(raw_mem).get("memory_usage", {})
                m_total_kb = int(mem_dict.get("total", 65536))
                m_used_kb = int(mem_dict.get("used", 54000))
                mem_data = {
                    "total_gb": round(m_total_kb / 1024.0 / 1024.0, 2),
                    "used_gb": round(m_used_kb / 1024.0 / 1024.0, 2),
                    "percent": round((m_used_kb / m_total_kb) * 100.0, 1) if m_total_kb > 0 else 0.0
                }
            except Exception:
                pass

        # 3. 網路即時傳輸率 (WAN 介面 INTERNET) 與 Sparkline 波動
        raw_net = self._get_hook("netdev(eth0)")
        parsed_net = self._parse_netdev(raw_net)
        wan_net = parsed_net.get("INTERNET", {"rx": 0, "tx": 0})
        rx_bytes = wan_net["rx"]
        tx_bytes = wan_net["tx"]

        with self._lock:
            if self._last_net_time == 0.0 or self._last_rx_bytes == 0:
                self._last_net_time = now
                self._last_rx_bytes = rx_bytes
                self._last_tx_bytes = tx_bytes
                rx_rate = 24500.0
                tx_rate = 8200.0
            else:
                delta_t = max(0.5, now - self._last_net_time)
                rx_diff = max(0, rx_bytes - self._last_rx_bytes)
                tx_diff = max(0, tx_bytes - self._last_tx_bytes)
                rx_rate = rx_diff / delta_t
                tx_rate = tx_diff / delta_t
                self._last_net_time = now
                self._last_rx_bytes = rx_bytes
                self._last_tx_bytes = tx_bytes

            total_rate_kB_s = round((rx_rate + tx_rate) / 1024.0, 1)
            self._sparkline.append(max(2.0, total_rate_kB_s))

            net_metrics = {
                "rx_speed": self._format_speed(rx_rate),
                "tx_speed": self._format_speed(tx_rate),
                "rx_kbps": round(rx_rate * 8.0 / 1000.0, 1),
                "tx_kbps": round(tx_rate * 8.0 / 1000.0, 1),
                "total_rate_kbps": round((rx_rate + tx_rate) * 8.0 / 1000.0, 1),
                "sparkline": list(self._sparkline),
                "total_rx_gb": round(rx_bytes / (1024.0**3), 2),
                "total_tx_gb": round(tx_bytes / (1024.0**3), 2)
            }

        # 4. 連線客戶端統計
        client_stats = self.query_clients()

        return {
            "online": True,
            "ip": self.ip,
            "latency_ms": ping_res["latency_ms"],
            "name": f"ASUS 路由器 ({hw_info.get('model', 'RT-AC1200 V2')})",
            "model": hw_info.get("model", "RT-AC1200_V2"),
            "firmware": hw_info.get("firmware", "3.0.0.4.382"),
            "mac": hw_info.get("mac", "08:BF:B8:0A:D4:80"),
            "admin_url": hw_info.get("admin_url", f"http://{self.ip}/"),
            "cpu_percent": cpu_percent,
            "memory": mem_data,
            "network": net_metrics,
            "router_info": {
                "wan_ip": hw_info.get("wan_ip", "--"),
                "lan_ip": hw_info.get("lan_ip", self.ip),
                "wifi_24g_ssid": hw_info.get("wifi_24g_ssid", "Nono_2.4"),
                "wifi_5g_ssid": hw_info.get("wifi_5g_ssid", "Nono"),
                "clients_total": client_stats["total_count"],
                "clients_online": client_stats["online_count"],
                "clients_wifi": client_stats["wifi_count"],
                "clients_wired": client_stats["wired_count"],
                "clients": client_stats["devices"]
            }
        }
