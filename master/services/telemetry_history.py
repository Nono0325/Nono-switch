# ==============================================================================
#  Rack Master v3.1 - 節點 24h / 7d 歷史監控時序引擎 (TelemetryHistoryService)
#  對標 Beszel / Netdata：每 60 秒輕量寫入 SQLite，自動 7 天滾動清理，零外部依賴
# ==============================================================================

import time
import logging
from typing import Dict, Any, List

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.TelemetryHistory")


class TelemetryHistoryService:
    """記錄並查詢全機櫃各節點過去 24 小時 / 7 天的 CPU、GPU、記憶體、溫度與功耗時序"""

    def __init__(self, db: DatabaseManager, sample_interval_secs: float = 60.0, retention_days: int = 7):
        self.db = db
        self.sample_interval_secs = sample_interval_secs
        self.retention_days = retention_days
        self._last_record_ts: float = 0.0
        self._last_prune_ts: float = 0.0

    def maybe_record_snapshot(self, nodes: Dict[str, Any], force: bool = False) -> int:
        """每 60 秒取樣所有在線節點指標寫入 node_metrics_ts，並定期清理超過 7 天的資料"""
        now = time.time()
        if not force and (now - self._last_record_ts) < self.sample_interval_secs:
            return 0
        if not nodes:
            return 0

        rows = []
        for nid, node in nodes.items():
            if not isinstance(node, dict) or not node.get("online"):
                continue
            ntype = str(node.get("type") or "").lower()
            if ntype in ("switch", "router"):
                continue
            mem = node.get("memory") if isinstance(node.get("memory"), dict) else {}
            rows.append((
                now,
                str(nid),
                round(float(node.get("cpu_percent") or 0.0), 1),
                round(float(node.get("gpu_util") or 0.0), 1),
                round(float(mem.get("percent") or 0.0), 1),
                round(float(node.get("temp_c") or 0.0), 1),
                round(float(node.get("power_w") or 0.0), 1),
                round(float(node.get("gpu_vram_gb") or 0.0), 2),
            ))

        if not rows:
            return 0

        self._last_record_ts = now
        with self.db._lock, self.db._connect() as conn:
            conn.executemany(
                """INSERT INTO node_metrics_ts
                   (ts, device_id, cpu_pct, gpu_pct, mem_pct, temp_c, power_w, gpu_vram_gb)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            if (now - self._last_prune_ts) > 3600.0:
                cutoff = now - (self.retention_days * 86400.0)
                conn.execute("DELETE FROM node_metrics_ts WHERE ts < ?", (cutoff,))
                self._last_prune_ts = now
        return len(rows)

    def get_node_history(self, device_id: str, hours: int = 24, max_points: int = 96) -> Dict[str, Any]:
        """回傳指定節點過去 N 小時的降採樣時序點與統計摘要"""
        hours = max(1, min(168, int(hours)))
        cutoff = time.time() - (hours * 3600.0)

        with self.db._lock, self.db._connect() as conn:
            raw = conn.execute(
                """SELECT ts, cpu_pct, gpu_pct, mem_pct, temp_c, power_w, gpu_vram_gb
                   FROM node_metrics_ts
                   WHERE device_id = ? AND ts >= ?
                   ORDER BY ts ASC""",
                (device_id, cutoff),
            ).fetchall()

        pts = [dict(r) for r in raw]
        # 若資料點過多，做等距降採樣確保前端 SVG 繪圖輕量流暢
        if len(pts) > max_points:
            step = len(pts) / float(max_points)
            pts = [pts[min(len(pts) - 1, int(i * step))] for i in range(max_points)]

        def _stats(key: str) -> Dict[str, float]:
            vals = [float(p.get(key) or 0.0) for p in pts]
            if not vals:
                return {"min": 0.0, "max": 0.0, "avg": 0.0, "latest": 0.0}
            return {
                "min": round(min(vals), 1),
                "max": round(max(vals), 1),
                "avg": round(sum(vals) / len(vals), 1),
                "latest": round(vals[-1], 1),
            }

        return {
            "device_id": device_id,
            "hours": hours,
            "count": len(pts),
            "points": pts,
            "summary": {
                "cpu_pct": _stats("cpu_pct"),
                "gpu_pct": _stats("gpu_pct"),
                "mem_pct": _stats("mem_pct"),
                "temp_c": _stats("temp_c"),
                "power_w": _stats("power_w"),
            },
        }
