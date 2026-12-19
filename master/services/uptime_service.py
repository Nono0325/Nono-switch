# ==============================================================================
#  Rack Master v3.1 - 核心服務可用性探針與 24h SLA 綠條牆 (UptimeMonitorService)
#  對標 Uptime Kuma：定期非同步探測核心微服務、記錄延遲與 48 格 24h SLA 狀態條
# ==============================================================================

import time
import asyncio
import logging
from typing import Dict, Any, List, Optional

import httpx

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.Uptime")


class UptimeMonitorService:
    """監測全機櫃核心 AI / 智慧家庭 / 量化外部服務的存活率與 P95 延遲"""

    def __init__(self, db: DatabaseManager, alert_service=None, check_interval_secs: float = 60.0):
        self.db = db
        self.alerts = alert_service
        self.check_interval_secs = check_interval_secs
        self._last_check_ts: float = 0.0
        self._last_prune_ts: float = 0.0
        self._consec_fails: Dict[str, int] = {}
        self._last_results: Dict[str, Dict[str, Any]] = {}
        self._checking = False
        self.on_service_down = None  # async callback(target_dict, check_result, consec_fails)
        self.on_service_recovered = None  # sync callback(service_id, latency_ms)

    def _build_targets(self, nodes: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
        nodes = nodes or {}
        def _ip(nid: str, fallback: str) -> str:
            if nid in nodes and nodes[nid].get("ip"):
                return nodes[nid]["ip"]
            d = self.db.get_device(nid, include_secrets=False)
            return (d or {}).get("ip") or fallback

        xavier_ip = _ip("jetson_agx", "")
        nano_ip = _ip("jetson_nano", "")
        ha_ip = _ip("rpi_4g_ha", "")
        kali_ip = _ip("kali_pi4_8g", "")

        targets = [
            {"id": "nas_portal", "name": "Cloud NAS 雲端", "host": "127.0.0.1", "node_id": "master_pi", "url": "http://127.0.0.1:8090/"},
        ]
        if xavier_ip:
            targets.append({"id": "ollama", "name": "Ollama GPU 推論", "host": xavier_ip, "node_id": "jetson_agx", "url": f"http://{xavier_ip}:11435/api/tags"})
        if kali_ip:
            targets.extend([
                {"id": "open_webui", "name": "Open WebUI", "host": kali_ip, "node_id": "kali_pi4_8g", "url": f"http://{kali_ip}:3000/"},
                {"id": "adguard_dns", "name": "AdGuard 去廣告 DNS", "host": kali_ip, "node_id": "kali_pi4_8g", "url": f"http://{kali_ip}:3080/"},
                {"id": "uptime_kuma", "name": "Uptime Kuma 看板", "host": kali_ip, "node_id": "kali_pi4_8g", "url": f"http://{kali_ip}:3001/"},
                {"id": "memos_notes", "name": "Memos 私有筆記", "host": kali_ip, "node_id": "kali_pi4_8g", "url": f"http://{kali_ip}:5230/"},
                {"id": "n8n_auto", "name": "n8n 自動化引擎", "host": kali_ip, "node_id": "kali_pi4_8g", "url": f"http://{kali_ip}:5678/"},
            ])
        if nano_ip:
            targets.append({"id": "openclaw", "name": "OpenClaw 代理", "host": nano_ip, "node_id": "jetson_nano", "url": f"http://{nano_ip}:18789/"})
        if ha_ip:
            targets.extend([
                {"id": "home_assistant", "name": "Home Assistant", "host": ha_ip, "node_id": "rpi_4g_ha", "url": f"http://{ha_ip}:8123/"},
                {"id": "matter_hub", "name": "Google Home Matter", "host": ha_ip, "node_id": "rpi_4g_ha", "url": f"http://{ha_ip}:8482/api/matter/bridges"},
            ])
        targets.append({"id": "okx_api", "name": "OKX 行情閘道", "host": "www.okx.com", "node_id": "external", "url": "https://www.okx.com/api/v5/public/time"})
        return targets

    async def _probe_one(self, client: httpx.AsyncClient, target: Dict[str, str]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        up = 0
        code = 0
        note = ""
        try:
            r = await client.get(target["url"], follow_redirects=True)
            code = r.status_code
            up = 1 if code < 500 else 0
            note = "OK" if up else f"HTTP {code}"
        except Exception as e:
            err_msg = str(e).strip()
            note = f"{type(e).__name__}: {err_msg}"[:120] if err_msg else type(e).__name__
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "service_id": target["id"],
            "up": up,
            "latency_ms": latency_ms,
            "status_code": code,
            "note": note,
        }

    async def check_all(self, nodes: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """非同步並行探測所有核心服務並寫入 SQLite"""
        if self._checking:
            return []
        self._checking = True
        now = time.time()
        self._last_check_ts = now
        targets = self._build_targets(nodes)
        results: List[Dict[str, Any]] = []
        try:
            headers = {"User-Agent": "Mozilla/5.0 RackMasterUptime/3.1"}
            async with httpx.AsyncClient(timeout=4.0, headers=headers) as client:
                results = await asyncio.gather(*(self._probe_one(client, t) for t in targets))

            with self.db._lock, self.db._connect() as conn:
                conn.executemany(
                    """INSERT INTO service_uptime_checks (ts, service_id, up, latency_ms, status_code, note)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    [(now, r["service_id"], r["up"], r["latency_ms"], r["status_code"], r["note"]) for r in results],
                )
                if (now - self._last_prune_ts) > 3600.0:
                    conn.execute("DELETE FROM service_uptime_checks WHERE ts < ?", (now - 7 * 86400.0,))
                    self._last_prune_ts = now

            # 連續 2 次失敗觸發告警 (防單次網路抖動誤報)
            for r in results:
                sid = r["service_id"]
                self._last_results[sid] = r
                if r["up"]:
                    self._consec_fails[sid] = 0
                    if self.on_service_recovered is not None:
                        try:
                            self.on_service_recovered(sid, r.get("latency_ms", 0.0))
                        except Exception:
                            pass
                else:
                    self._consec_fails[sid] = self._consec_fails.get(sid, 0) + 1
                    if self._consec_fails[sid] == 2:
                        target_meta = next((t for t in targets if t["id"] == sid), {"id": sid, "name": sid, "host": "", "node_id": ""})
                        t_name = target_meta["name"]
                        if self.alerts:
                            try:
                                for ch in self.alerts.list_channels(include_secrets=True):
                                    if ch.get("enabled"):
                                        self.alerts.send_via_channel(
                                            ch,
                                            f"⚠️ 服務離線告警：{t_name}",
                                            f"服務 `{sid}` 已連續 2 次健康探測失敗：{r['note']}",
                                        )
                            except Exception:
                                pass
                        if self.on_service_down is not None:
                            try:
                                asyncio.create_task(self.on_service_down(target_meta, r, self._consec_fails[sid]))
                            except Exception as cb_err:
                                logger.debug(f"[Uptime] AI Watchdog 回調略過: {cb_err}")
        finally:
            self._checking = False
        return results

    async def maybe_check_all(self, nodes: Optional[Dict[str, Any]] = None):
        if (time.time() - self._last_check_ts) >= self.check_interval_secs:
            asyncio.create_task(self.check_all(nodes))

    def get_overview(self, nodes: Optional[Dict[str, Any]] = None, hours: int = 24, slots: int = 36) -> Dict[str, Any]:
        """彙整各服務 24h 可用率 (%)、P95 延遲與 36 格 Uptime 綠條牆"""
        targets = self._build_targets(nodes)
        now = time.time()
        cutoff = now - (hours * 3600.0)

        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                """SELECT ts, service_id, up, latency_ms, status_code, note
                   FROM service_uptime_checks
                   WHERE ts >= ?
                   ORDER BY ts ASC""",
                (cutoff,),
            ).fetchall()

        by_svc: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            by_svc.setdefault(r["service_id"], []).append(dict(r))

        services_out = []
        up_now_cnt = 0
        for t in targets:
            sid = t["id"]
            recs = by_svc.get(sid, [])
            total = len(recs)
            up_cnt = sum(1 for x in recs if x["up"])
            uptime_pct = round((up_cnt / total) * 100.0, 2) if total else 100.0
            latencies = sorted(float(x["latency_ms"]) for x in recs if x["up"])
            p95_ms = round(latencies[int(0.95 * (len(latencies) - 1))], 1) if latencies else 0.0
            latest = recs[-1] if recs else None
            is_up = bool(latest["up"]) if latest else None
            if is_up:
                up_now_cnt += 1

            # 取出最近 N 格心跳狀態 (1=up, 0=down, -1=no data)
            bars = [int(x["up"]) for x in recs[-slots:]]
            if len(bars) < slots:
                bars = ([-1] * (slots - len(bars))) + bars

            services_out.append({
                "id": sid,
                "name": t["name"],
                "host": t["host"],
                "url": t["url"],
                "up": is_up,
                "uptime_pct": uptime_pct,
                "p95_ms": p95_ms,
                "latest_ms": round(float(latest["latency_ms"]), 1) if latest else 0.0,
                "latest_note": latest["note"] if latest else "等待首次探測",
                "checks_count": total,
                "bars": bars,
            })

        return {
            "hours": hours,
            "updated_at": self._last_check_ts or now,
            "online_count": up_now_cnt,
            "total_count": len(services_out),
            "services": services_out,
        }
