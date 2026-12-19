# ==============================================================================
#  Rack Master v8.0 Sprint 3 & 4 - 網安蜜罐、ISP 測速與 Kali 私有雲套件中樞
#  #15 Canary 內網蜜罐入侵偵測與自動防火牆封鎖
#  #14 ISP 寬頻定時測速與延遲/抖動追蹤 (Cloudflare Edge Speedtest)
#  #13/#23/#26/#29 Uptime Kuma / Memos / n8n / RustDesk 即時健康與公鑰總覽
# ==============================================================================

import hmac
import json
import logging
import os
import socket
import statistics
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.V80NetSec")


class V80NetSecService:
    """管理 #15 Canary 蜜罐告警、#14 ISP 寬頻定時測速與 #13/#23/#26/#29 Kali 容器應用狀態"""

    def __init__(self, db: DatabaseManager, firewall_service=None, alert_service=None):
        self.db = db
        self.firewall = firewall_service
        self.alerts = alert_service
        self._lock = threading.Lock()
        self._speedtest_running = False
        self._last_hourly_check_ts = 0.0
        self._apps_cache: Optional[tuple] = None
        self._init_schema()

    def _init_schema(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS honeypot_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    source_ip TEXT NOT NULL,
                    source_port INTEGER DEFAULT 0,
                    decoy_port INTEGER NOT NULL,
                    decoy_name TEXT NOT NULL,
                    payload_preview TEXT DEFAULT '',
                    sensor_host TEXT DEFAULT 'kali-pi4',
                    auto_blocked INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_honeypot_ts ON honeypot_events(ts);

                CREATE TABLE IF NOT EXISTS speedtest_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    download_mbps REAL NOT NULL,
                    upload_mbps REAL NOT NULL,
                    ping_ms REAL NOT NULL,
                    jitter_ms REAL DEFAULT 0.0,
                    packet_loss_pct REAL DEFAULT 0.0,
                    isp_server TEXT DEFAULT 'Cloudflare TPE Edge',
                    source_node TEXT DEFAULT 'pi4-master'
                );
                CREATE INDEX IF NOT EXISTS idx_speedtest_ts ON speedtest_samples(ts);
                """
            )

    # ==================================================================
    #  #15 Canary 內網蜜罐偵測
    # ==================================================================
    def set_canary_token(self, token: str):
        tok = (token or "").strip()
        if tok:
            self.db.set_meta("canary_honeypot_token_enc", self.db.security.encrypt_secret(tok))

    def verify_canary_token(self, provided: str) -> bool:
        enc = self.db.get_meta("canary_honeypot_token_enc", "") or ""
        if not enc or not provided:
            return False
        expected = self.db.security.decrypt_secret(enc)
        return bool(expected) and hmac.compare_digest(expected, provided.strip())

    def get_honeypot_settings(self) -> Dict[str, Any]:
        from core.net_env import find_node_ip
        sensor_ip = find_node_ip(self.db.list_devices(include_secrets=False), ("kali", "sensor", "ids"), fallback="127.0.0.1")
        return {
            "auto_block": self.db.get_meta("honeypot_auto_block", "false") == "true",
            "token_configured": bool(self.db.get_meta("canary_honeypot_token_enc", "")),
            "decoy_ports": [
                {"port": 2323, "name": "telnet-decoy", "desc": "假 RouterOS Telnet 誘餌"},
                {"port": 2222, "name": "ssh-decoy", "desc": "假 OpenSSH 誘餌"},
                {"port": 8088, "name": "admin-http-decoy", "desc": "假管理介面 HTTP 誘餌"},
            ],
            "sensor_ip": sensor_ip,
        }

    def save_honeypot_settings(self, auto_block: bool) -> Dict[str, Any]:
        self.db.set_meta("honeypot_auto_block", "true" if auto_block else "false")
        return self.get_honeypot_settings()

    def record_honeypot_hit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        src_ip = str(payload.get("source_ip") or "").strip()[:64]
        src_port = int(payload.get("source_port") or 0)
        decoy_port = int(payload.get("decoy_port") or 0)
        decoy_name = str(payload.get("decoy_name") or "decoy")[:48]
        preview = str(payload.get("payload_preview") or "")[:240]
        sensor = str(payload.get("sensor_host") or "kali-pi4")[:48]
        ts = float(payload.get("ts") or time.time())

        if not src_ip or decoy_port <= 0:
            raise ValueError("無效的蜜罐事件")

        auto_blocked = 0
        # 保護自身機櫃所有已註冊主機 IP 不會被誤封
        from core.net_env import detect_local_ip
        protected_ips = {"127.0.0.1", "::1", detect_local_ip("127.0.0.1")}
        for _d in self.db.list_devices(include_secrets=False):
            if _d.get("ip"):
                protected_ips.add(str(_d["ip"]).strip())
        if self.get_honeypot_settings()["auto_block"] and src_ip not in protected_ips and self.firewall is not None:
            try:
                self.firewall.block_ip(src_ip, reason=f"Canary Honeypot hit on :{decoy_port} ({decoy_name})")
                auto_blocked = 1
            except Exception as e:
                logger.warning(f"Honeypot auto-block failed for {src_ip}: {e}")

        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO honeypot_events (ts, source_ip, source_port, decoy_port, decoy_name, payload_preview, sensor_host, auto_blocked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, src_ip, src_port, decoy_port, decoy_name, preview, sensor, auto_blocked),
            )
            ev_id = cur.lastrowid
            # 保留最近 500 筆
            conn.execute("DELETE FROM honeypot_events WHERE id NOT IN (SELECT id FROM honeypot_events ORDER BY id DESC LIMIT 500)")

        # 同步寫入系統告警中心
        if self.alerts is not None:
            try:
                self.alerts.record_event(
                    rule_id="canary_honeypot",
                    severity="critical",
                    title=f"🍯 內網蜜罐入侵偵測：{src_ip} 探測誘餌埠 :{decoy_port}",
                    message=f"Kali 誘餌感測器 ({decoy_name}) 偵測到來自 {src_ip}:{src_port} 的可疑連線"
                            + (f"（已自動封鎖）" if auto_blocked else "（請至防火牆檢視是否封鎖）"),
                )
            except Exception as ae:
                logger.debug(f"Alert record_event skipped: {ae}")

        return {"ok": True, "id": ev_id, "auto_blocked": bool(auto_blocked)}

    def get_honeypot_overview(self, limit: int = 30) -> Dict[str, Any]:
        cutoff_24h = time.time() - 86400
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM honeypot_events ORDER BY ts DESC LIMIT ?",
                (min(100, max(5, limit)),),
            ).fetchall()
            hits_24h = int(conn.execute("SELECT COUNT(*) FROM honeypot_events WHERE ts >= ?", (cutoff_24h,)).fetchone()[0])
            unique_ips = int(conn.execute("SELECT COUNT(DISTINCT source_ip) FROM honeypot_events WHERE ts >= ?", (cutoff_24h,)).fetchone()[0])
        return {
            "settings": self.get_honeypot_settings(),
            "hits_24h": hits_24h,
            "unique_attackers_24h": unique_ips,
            "events": [dict(r) for r in rows],
        }

    # ==================================================================
    #  #14 ISP 寬頻定時測速與品質追蹤 (Cloudflare Edge Speedtest)
    # ==================================================================
    def run_speedtest_now(self) -> Dict[str, Any]:
        with self._lock:
            if self._speedtest_running:
                return {"status": "already_running"}
            self._speedtest_running = True
        try:
            # 1. Ping & Jitter (5x TCP connect to 1.1.1.1:443)
            rtts: List[float] = []
            fails = 0
            for _ in range(5):
                t0 = time.perf_counter()
                try:
                    s = socket.create_connection(("1.1.1.1", 443), timeout=3.0)
                    s.close()
                    rtts.append((time.perf_counter() - t0) * 1000.0)
                except Exception:
                    fails += 1
            ping_ms = round(statistics.mean(rtts), 2) if rtts else 999.0
            jitter_ms = round(statistics.stdev(rtts), 2) if len(rtts) >= 2 else 0.0
            loss_pct = round((fails / 5.0) * 100.0, 1)

            # 2. Download throughput (10 MB from speed.cloudflare.com)
            dl_bytes = 10_000_000
            t_dl0 = time.perf_counter()
            req_dl = urllib.request.Request(
                f"https://speed.cloudflare.com/__down?bytes={dl_bytes}",
                headers={"User-Agent": "RackMaster-Speedtest/8.0"},
            )
            got = 0
            with urllib.request.urlopen(req_dl, timeout=25) as resp:
                while True:
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    got += len(chunk)
            dt_dl = max(0.05, time.perf_counter() - t_dl0)
            dl_mbps = round((got * 8.0) / (dt_dl * 1_000_000.0), 2)

            # 3. Upload throughput (3 MB to speed.cloudflare.com/__up)
            ul_bytes = 3_000_000
            payload = b"\x00" * ul_bytes
            t_ul0 = time.perf_counter()
            req_ul = urllib.request.Request(
                "https://speed.cloudflare.com/__up",
                data=payload,
                headers={"User-Agent": "RackMaster-Speedtest/8.0", "Content-Type": "application/octet-stream"},
                method="POST",
            )
            with urllib.request.urlopen(req_ul, timeout=25) as resp:
                resp.read()
            dt_ul = max(0.05, time.perf_counter() - t_ul0)
            ul_mbps = round((ul_bytes * 8.0) / (dt_ul * 1_000_000.0), 2)

            now = time.time()
            with self.db._lock, self.db._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO speedtest_samples (ts, download_mbps, upload_mbps, ping_ms, jitter_ms, packet_loss_pct, isp_server, source_node)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (now, dl_mbps, ul_mbps, ping_ms, jitter_ms, loss_pct, "Cloudflare Edge (Taiwan)", "pi4-master"),
                )
                conn.execute("DELETE FROM speedtest_samples WHERE ts < ?", (now - 86400 * 60,))

            return {
                "status": "ok",
                "ts": now,
                "download_mbps": dl_mbps,
                "upload_mbps": ul_mbps,
                "ping_ms": ping_ms,
                "jitter_ms": jitter_ms,
                "packet_loss_pct": loss_pct,
                "isp_server": "Cloudflare Edge (Taiwan)",
            }
        finally:
            with self._lock:
                self._speedtest_running = False

    def maybe_run_hourly(self):
        """每小時背景自動執行一次 ISP 測速（不阻塞主輪詢）"""
        now = time.time()
        if (now - self._last_hourly_check_ts) < 300:
            return
        self._last_hourly_check_ts = now
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT MAX(ts) AS last_ts FROM speedtest_samples").fetchone()
            last_ts = float(row["last_ts"] or 0.0)
        if (now - last_ts) >= 3600.0 and not self._speedtest_running:
            threading.Thread(target=self._safe_bg_speedtest, daemon=True, name="v80-speedtest").start()

    def _safe_bg_speedtest(self):
        try:
            self.run_speedtest_now()
        except Exception as e:
            logger.warning(f"Hourly ISP speedtest skipped: {e}")

    def get_speedtest_overview(self, days: int = 7) -> Dict[str, Any]:
        cutoff = time.time() - max(1, min(60, int(days))) * 86400
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM speedtest_samples WHERE ts >= ? ORDER BY ts ASC",
                (cutoff,),
            ).fetchall()
        samples = [dict(r) for r in rows]
        latest = samples[-1] if samples else None
        avg_dl = round(statistics.mean(s["download_mbps"] for s in samples), 1) if samples else 0.0
        avg_ul = round(statistics.mean(s["upload_mbps"] for s in samples), 1) if samples else 0.0
        avg_ping = round(statistics.mean(s["ping_ms"] for s in samples), 1) if samples else 0.0
        step = max(1, len(samples) // 48) if samples else 1
        series = [
            {
                "ts": s["ts"],
                "label": time.strftime("%m/%d %H:%M", time.localtime(s["ts"])),
                "download_mbps": s["download_mbps"],
                "upload_mbps": s["upload_mbps"],
                "ping_ms": s["ping_ms"],
                "jitter_ms": s["jitter_ms"],
            }
            for s in samples[::step]
        ]
        return {
            "days": days,
            "running": self._speedtest_running,
            "sample_count": len(samples),
            "latest": latest,
            "avg_download_mbps": avg_dl,
            "avg_upload_mbps": avg_ul,
            "avg_ping_ms": avg_ping,
            "series": series,
        }

    # ==================================================================
    #  #13 / #23 / #26 / #29 Kali Pi 4 私有雲應用套件總覽
    # ==================================================================
    def _tcp_probe(self, host: str, port: int, timeout: float = 1.5) -> bool:
        try:
            s = socket.create_connection((host, port), timeout=timeout)
            s.close()
            return True
        except Exception:
            return False

    def _read_rustdesk_pubkey(self) -> str:
        cached = self.db.get_meta("rustdesk_pubkey", "") or ""
        if cached:
            return cached
        try:
            import paramiko

            devices = self.db.list_devices(include_secrets=True)
            kali = next((d for d in devices if "kali" in str(d.get("id", "")).lower() or "kali" in str(d.get("name", "")).lower()), None)
            if not kali:
                return ""
            from core.ssh_security import create_hardened_ssh_client
            c = create_hardened_ssh_client(db=self.db)
            c.connect(kali["ip"], username=kali.get("ssh_user") or "kali", password=kali.get("ssh_pass") or None, timeout=6)
            _, o, _ = c.exec_command("cat /opt/rack-stack/rustdesk/id_ed25519.pub 2>/dev/null || true", timeout=5)
            pub = o.read().decode("utf-8", "replace").strip()
            c.close()
            if pub:
                self.db.set_meta("rustdesk_pubkey", pub)
            return pub
        except Exception:
            return ""

    def get_kali_apps_overview(self, force: bool = False) -> Dict[str, Any]:
        if not force and self._apps_cache and (time.time() - self._apps_cache[0]) < 20.0:
            return self._apps_cache[1]

        from core.net_env import detect_local_ip, find_node_ip
        host = find_node_ip(self.db.list_devices(include_secrets=False), ("kali", "security"), fallback=detect_local_ip("127.0.0.1"))
        base_domain = (self.db.get_meta("public_base_domain", "") or os.environ.get("RACKMASTER_PUBLIC_DOMAIN", "")).strip().lstrip(".")
        def _pub(sub: str) -> str:
            return f"https://{sub}.{base_domain}" if base_domain else ""
        apps = [
            {
                "id": "uptime_kuma",
                "name": "Uptime Kuma 狀態監控",
                "tag": "#13",
                "desc": "全域服務健康、SSL 憑證到期監控與郵件警報",
                "lan_url": f"http://{host}:3001",
                "public_url": _pub("status"),
                "access_protected": True,
                "online": self._tcp_probe(host, 3001),
            },
            {
                "id": "memos",
                "name": "Memos 私有雲端筆記",
                "tag": "#23",
                "desc": "輕量 Markdown 靈感筆記、圖片與待辦知識庫",
                "lan_url": f"http://{host}:5230",
                "public_url": _pub("notes"),
                "access_protected": True,
                "online": self._tcp_probe(host, 5230),
            },
            {
                "id": "n8n",
                "name": "n8n 低程式碼自動化",
                "tag": "#26",
                "desc": "視覺化串接 Ollama、Home Assistant、NAS 與 Gmail",
                "lan_url": f"http://{host}:5678",
                "public_url": _pub("n8n"),
                "access_protected": True,
                "online": self._tcp_probe(host, 5678),
            },
            {
                "id": "adguard",
                "name": "AdGuard Home 去廣告 DNS",
                "tag": "#4",
                "desc": "全屋 DNS 去廣告、防釣魚與 DoH 加密解析",
                "lan_url": f"http://{host}:3080",
                "public_url": "",
                "access_protected": False,
                "online": self._tcp_probe(host, 3080),
            },
            {
                "id": "rustdesk",
                "name": "RustDesk 私有高速中繼",
                "tag": "#29",
                "desc": "專屬 ID/Relay 遠端桌面中繼（強制公鑰驗證，零限速）",
                "lan_url": f"{host}:21116",
                "public_url": "",
                "access_protected": False,
                "online": self._tcp_probe(host, 21116),
                "rustdesk_id_server": host,
                "rustdesk_relay_server": host,
                "rustdesk_pubkey": self._read_rustdesk_pubkey(),
            },
        ]
        res = {"host": host, "apps": apps, "online_count": sum(1 for a in apps if a["online"])}
        self._apps_cache = (time.time(), res)
        return res
