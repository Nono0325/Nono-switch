import subprocess
import time
import platform
import logging
import urllib.request
import urllib.parse
import http.cookiejar
import re

logger = logging.getLogger("RackMaster.CM754")

class CM754Probe:
    """綠聯 CM754 (Realtek RTL8373N 輕網管交換機) 探測服務"""
    def __init__(self, ip: str, username: str = None, password: str = None):
        self.ip = ip
        self.username = username
        self.password = password
        self.cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookie_jar))
        self.last_login_time = 0
        self.session_valid = False

    def ping(self) -> dict:
        """輕量 ICMP 探測，獲取交換機是否在線與延遲"""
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
        """登入交換機 Web 管理介面並儲存 Session Cookie"""
        if not self.username or not self.password:
            return False
        try:
            self.opener.open(f"http://{self.ip}/", timeout=2.5)
            login_data = urllib.parse.urlencode({
                "username": self.username,
                "password": self.password
            }).encode()
            req = urllib.request.Request(
                f"http://{self.ip}/login.cgi",
                data=login_data,
                headers={
                    "User-Agent": "RackMaster-Probe/1.0",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": f"http://{self.ip}/"
                }
            )
            resp = self.opener.open(req, timeout=2.5)
            content = resp.read().decode("utf-8", errors="ignore")
            if '"code":0' in content or '"code": 0' in content:
                self.session_valid = True
                self.last_login_time = time.time()
                return True
        except Exception as e:
            logger.debug(f"CM754 Web 登入失敗: {e}")
        self.session_valid = False
        return False

    def _ensure_session(self) -> bool:
        if not self.session_valid or (time.time() - self.last_login_time > 300):
            return self._login()
        return True

    def query_web_status(self) -> dict:
        """透過 Web CGI 獲取實體端口即時狀態與硬體資訊"""
        if not self._ensure_session():
            return None

        try:
            p_resp = self.opener.open(f"http://{self.ip}/panel.cgi", timeout=2.5)
            p_html = p_resp.read().decode("utf-8", errors="ignore")

            pattern = re.compile(
                r'<div class="panel-item[^"]*"[^>]*>.*?<p>(.*?)</p>.*?<p>(.*?)</p>.*?<i class=[\'"]icon icon-68 (.*?)[\'"].*?>(\d+)</span>',
                re.DOTALL
            )
            matches = pattern.findall(p_html)

            ports = []
            if matches:
                for status_txt, speed_txt, icon_cls, port_num_str in matches:
                    port_num = int(port_num_str)
                    is_up = ("copperon" in icon_cls) or ("fiberon" in icon_cls) or ("连接" in status_txt and "断开" not in status_txt)
                    speed = speed_txt.split('/')[0].strip() if (is_up and speed_txt) else ('Up' if is_up else 'Down')
                    port_type = "10G SFP+" if port_num == 9 else "2.5G RJ45"
                    ports.append({
                        "port": port_num,
                        "type": port_type,
                        "speed": speed,
                        "link": is_up
                    })

            i_resp = self.opener.open(f"http://{self.ip}/info.cgi", timeout=2.5)
            i_html = i_resp.read().decode("utf-8", errors="ignore")

            def extract_td(label, text):
                m = re.search(r'<b>' + re.escape(label) + r'</b>\s*</td>\s*<td[^>]*>(.*?)</td>', text, re.DOTALL)
                if not m:
                    return None
                return re.sub(r'<[^>]+>', '', m.group(1)).strip()

            hostname_m = re.search(r'name=hostname\s+value=[\'"]([^\'"]+)[\'"]', i_html)
            hostname = hostname_m.group(1) if hostname_m else extract_td("主机名", i_html)

            return {
                "hostname": hostname or "Nono-Switch",
                "model": extract_td("设备型号", i_html) or "CM754",
                "mac": extract_td("MAC地址", i_html),
                "firmware": extract_td("固件版本", i_html),
                "hardware": extract_td("硬件版本", i_html),
                "uptime": extract_td("运行时间", i_html),
                "ports": ports
            }
        except Exception as e:
            logger.debug(f"CM754 抓取 Web 狀態異常: {e}")
            self.session_valid = False
            return None

    def get_switch_data(self) -> dict:
        """獲取交換機綜合狀態"""
        ping_res = self.ping()
        web_info = None

        if ping_res["online"] and self.username and self.password:
            web_info = self.query_web_status()

        if web_info and web_info.get("ports") and len(web_info["ports"]) == 9:
            return {
                "online": True,
                "ip": self.ip,
                "latency_ms": ping_res["latency_ms"],
                "name": web_info.get("hostname", "Nono-Switch"),
                "model": f"UGREEN {web_info.get('model', 'CM754')}",
                "chipset": "Realtek RTL8373N + RTL8224N",
                "mac": web_info.get("mac"),
                "firmware": web_info.get("firmware"),
                "hardware": web_info.get("hardware"),
                "uptime": web_info.get("uptime"),
                "admin_url": f"http://{self.ip}/",
                "ports": web_info["ports"]
            }

        # 回退模式 (Fallback): 模擬規格
        ports = []
        for i in range(1, 9):
            ports.append({
                "port": i,
                "type": "2.5G RJ45",
                "speed": "2500M" if ping_res["online"] else "Down",
                "link": ping_res["online"]
            })
        ports.append({
            "port": 9,
            "type": "10G SFP+",
            "speed": "10G" if ping_res["online"] else "Down",
            "link": ping_res["online"]
        })

        return {
            "online": ping_res["online"],
            "ip": self.ip,
            "latency_ms": ping_res["latency_ms"],
            "name": "Nono-Switch",
            "model": "UGREEN CM754",
            "chipset": "Realtek RTL8373N + RTL8224N",
            "admin_url": f"http://{self.ip}/",
            "ports": ports
        }
