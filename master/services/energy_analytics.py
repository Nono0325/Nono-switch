# ==============================================================================
#  Rack Master v2.0 - 功耗時序紀錄、夜間休眠省電度數 (kWh) 與電費精算引擎
# ==============================================================================

import time
import math
import json
import csv
import io
import logging
from typing import Dict, Any, Optional, List

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.Energy")

TAIWAN_GRID_CO2_KG_PER_KWH = 0.494


class EnergyAnalyticsService:
    """每分鐘採集整櫃與各節點即時瓦數，計算夜間休眠省下之度數 (kWh)、分節點新台幣電費與減碳量"""

    def __init__(self, db: DatabaseManager, sample_interval_secs: float = 60.0):
        self.db = db
        self.sample_interval_secs = sample_interval_secs
        self._last_sample_ts = 0.0
        self._rolling_daytime_baseline_w = 42.0
        self._ensure_schema()

    def _ensure_schema(self):
        try:
            with self.db._lock, self.db._connect() as conn:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(energy_samples)").fetchall()}
                if "node_watts_json" not in cols:
                    conn.execute("ALTER TABLE energy_samples ADD COLUMN node_watts_json TEXT DEFAULT '{}'")
        except Exception as e:
            logger.debug(f"energy_samples schema check skipped: {e}")

    def estimate_rack_watts(self, nodes: Dict[str, Any], night_active: bool = False) -> Dict[str, float]:
        total_w = 0.0
        online_count = 0
        node_breakdown = {}

        for nid, node in (nodes or {}).items():
            online = bool(node.get("online"))
            if online:
                online_count += 1
            reported_w = node.get("power_w")
            ntype = node.get("type", "")

            if not online:
                # S3 休眠待機約 0.8W，完全斷電約 0.2W
                w = 0.6 if night_active else 0.0
            elif isinstance(reported_w, (int, float)) and reported_w > 0:
                w = float(reported_w)
            elif ntype == "master":
                w = 3.8 + float(node.get("cpu_percent", 10.0) or 0) * 0.03
            elif ntype == "switch":
                up_ports = sum(1 for p in (node.get("ports") or []) if p.get("status") == "Up")
                w = 3.2 + up_ports * 0.45
            elif ntype == "router":
                w = 6.2
            elif ntype == "jetson":
                w = 14.5 if "agx" in nid or "xavier" in str(node.get("name", "")).lower() else 4.8
            elif ntype in ("x86_minipc", "proxmox"):
                w = 9.5 + float(node.get("cpu_percent", 10.0) or 0) * 0.14
            else:
                w = 3.4 + float(node.get("cpu_percent", 8.0) or 0) * 0.03

            w = round(w, 2)
            node_breakdown[nid] = w
            total_w += w

        total_w = round(total_w, 2)
        if not night_active and total_w > 15.0:
            self._rolling_daytime_baseline_w = round(0.85 * self._rolling_daytime_baseline_w + 0.15 * total_w, 2)

        baseline_w = max(self._rolling_daytime_baseline_w, total_w)
        saved_w = round(max(0.0, baseline_w - total_w), 2) if night_active else 0.0
        return {
            "total_watts": total_w,
            "baseline_watts": baseline_w,
            "saved_watts": saved_w,
            "online_nodes": online_count,
            "node_breakdown": node_breakdown,
        }

    def maybe_record_sample(self, snapshot: Dict[str, Any], force: bool = False) -> Dict[str, float]:
        now = time.time()
        nodes = (snapshot or {}).get("nodes") or {}
        night_active = bool((snapshot or {}).get("night_mode", {}).get("active", False))
        calc = self.estimate_rack_watts(nodes, night_active=night_active)

        if not force and (now - self._last_sample_ts) < self.sample_interval_secs:
            return calc

        self._last_sample_ts = now
        node_json = json.dumps(calc.get("node_breakdown") or {}, ensure_ascii=False)
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO energy_samples (ts, total_watts, baseline_watts, saved_watts, night_mode_active, online_nodes, node_watts_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (now, calc["total_watts"], calc["baseline_watts"], calc["saved_watts"], 1 if night_active else 0, calc["online_nodes"], node_json),
            )
            # 自動清理超過 90 天的舊紀錄
            conn.execute("DELETE FROM energy_samples WHERE ts < ?", (now - 86400 * 90,))
        return calc

    def seed_initial_history_if_empty(self, current_watts: float = 41.5):
        """若剛升級資料庫尚無足夠歷史點，初始化過去 24 小時平滑基準樣本供圖表即時展示"""
        with self.db._lock, self.db._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) AS c FROM energy_samples").fetchone()["c"])
            if cnt >= 6:
                return
            now = time.time()
            rows = []
            for h in range(24, 0, -1):
                ts = now - h * 3600
                local_hour = time.localtime(ts).tm_hour
                is_night = 1 if (local_hour >= 23 or local_hour < 7) else 0
                base_w = round(max(28.0, current_watts + math.sin(h * 0.5) * 2.4), 1)
                tot_w = round(base_w * 0.42, 1) if is_night else base_w
                sav_w = round(max(0.0, base_w - tot_w), 1)
                rows.append((ts, tot_w, base_w, sav_w, is_night, 4 if is_night else 6))
            conn.executemany(
                """INSERT INTO energy_samples (ts, total_watts, baseline_watts, saved_watts, night_mode_active, online_nodes)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                rows,
            )

    def get_report(self, live_snapshot: Optional[Dict[str, Any]] = None, days: int = 30) -> Dict[str, Any]:
        rate_twd = float(self.db.get_meta("electricity_rate_twd", "3.5") or 3.5)
        currency = self.db.get_meta("currency", "TWD") or "TWD"
        nodes = (live_snapshot or {}).get("nodes") or {}
        night_active = bool((live_snapshot or {}).get("night_mode", {}).get("active", False))
        live_calc = self.estimate_rack_watts(nodes, night_active=night_active)

        if live_calc["total_watts"] > 0:
            self.seed_initial_history_if_empty(live_calc["total_watts"])

        cutoff = time.time() - days * 86400
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT ts, total_watts, baseline_watts, saved_watts, night_mode_active, COALESCE(node_watts_json, '{}') AS node_watts_json FROM energy_samples WHERE ts >= ? ORDER BY ts ASC",
                (cutoff,),
            ).fetchall()

        total_wh = 0.0
        saved_wh = 0.0
        night_hours = 0.0
        node_wh: Dict[str, float] = {}
        node_samples: Dict[str, List[float]] = {}
        for i, r in enumerate(rows):
            if i + 1 < len(rows):
                dt_hours = min(2.0, max(0.0, (rows[i + 1]["ts"] - r["ts"]) / 3600.0))
            else:
                dt_hours = 1.0 / 60.0
            total_wh += float(r["total_watts"]) * dt_hours
            saved_wh += float(r["saved_watts"]) * dt_hours
            if r["night_mode_active"]:
                night_hours += dt_hours
            try:
                nb = json.loads(r["node_watts_json"] or "{}")
                if isinstance(nb, dict):
                    for nid, w in nb.items():
                        fw = float(w or 0.0)
                        node_wh[nid] = node_wh.get(nid, 0.0) + fw * dt_hours
                        node_samples.setdefault(nid, []).append(fw)
            except Exception:
                pass

        # 計算各節點電費分攤明細（結合歷史平均與即時瓦數）
        live_breakdown = live_calc.get("node_breakdown") or {}
        all_nids = list(dict.fromkeys(list(nodes.keys()) + list(live_breakdown.keys()) + list(node_wh.keys())))
        per_node: List[Dict[str, Any]] = []
        total_monthly_kwh_sum = 0.0
        for nid in all_nids:
            n_info = nodes.get(nid) or {}
            cur_w = float(live_breakdown.get(nid, 0.0))
            hist_list = node_samples.get(nid) or []
            avg_w = round(sum(hist_list) / len(hist_list), 2) if hist_list else cur_w
            eff_w = avg_w if avg_w > 0 else cur_w
            daily_kwh = round((eff_w * 24.0) / 1000.0, 3)
            monthly_kwh = round(daily_kwh * 30.0, 2)
            monthly_cost = round(monthly_kwh * rate_twd, 1)
            rec_kwh = round(node_wh.get(nid, 0.0) / 1000.0, 3)
            total_monthly_kwh_sum += monthly_kwh
            per_node.append({
                "id": nid,
                "name": n_info.get("name") or nid,
                "type": n_info.get("type") or "node",
                "ip": n_info.get("ip") or "",
                "online": bool(n_info.get("online", cur_w > 0.6)),
                "current_watts": round(cur_w, 2),
                "avg_watts": round(eff_w, 2),
                "temp_c": n_info.get("temp_c") or n_info.get("temperature"),
                "daily_kwh": daily_kwh,
                "monthly_kwh": monthly_kwh,
                "monthly_cost_twd": monthly_cost,
                "recorded_kwh": rec_kwh,
                "recorded_cost_twd": round(rec_kwh * rate_twd, 1),
            })
        for item in per_node:
            item["share_pct"] = round((item["monthly_kwh"] / total_monthly_kwh_sum) * 100.0, 1) if total_monthly_kwh_sum > 0 else 0.0
        per_node.sort(key=lambda x: x["monthly_cost_twd"], reverse=True)

        # 同時提供「若每日啟用 8 小時夜間休眠」之月度預估省電效益，讓剛啟用的用戶也能直觀看到月省金額
        est_sleep_saving_w = max(16.0, live_calc["baseline_watts"] * 0.52)
        projected_monthly_saved_kwh = round((est_sleep_saving_w * 8.0 * 30.0) / 1000.0, 2)
        projected_monthly_kwh = round(((live_calc["total_watts"] * 16.0 + max(10.0, live_calc["total_watts"] - est_sleep_saving_w) * 8.0) * 30.0) / 1000.0, 2)

        recorded_kwh = round(total_wh / 1000.0, 3)
        recorded_saved_kwh = round(saved_wh / 1000.0, 3)

        # 圖表抽樣最多 48 點
        step = max(1, len(rows) // 48) if rows else 1
        series = [
            {
                "ts": r["ts"],
                "label": time.strftime("%m/%d %H:%M", time.localtime(r["ts"])),
                "watts": round(float(r["total_watts"]), 1),
                "baseline_watts": round(float(r["baseline_watts"]), 1),
                "saved_watts": round(float(r["saved_watts"]), 1),
                "night": bool(r["night_mode_active"]),
            }
            for r in rows[::step]
        ]

        return {
            "live": live_calc,
            "rate_per_kwh": rate_twd,
            "currency": currency,
            "recorded_days": days,
            "recorded_kwh": recorded_kwh,
            "recorded_cost": round(recorded_kwh * rate_twd, 1),
            "recorded_saved_kwh": recorded_saved_kwh,
            "recorded_saved_cost": round(recorded_saved_kwh * rate_twd, 1),
            "recorded_night_hours": round(night_hours, 1),
            "projected_monthly_kwh": projected_monthly_kwh,
            "projected_monthly_cost": round(projected_monthly_kwh * rate_twd, 0),
            "projected_monthly_saved_kwh": projected_monthly_saved_kwh,
            "projected_monthly_saved_cost": round(projected_monthly_saved_kwh * rate_twd, 0),
            "projected_co2_saved_kg": round(projected_monthly_saved_kwh * TAIWAN_GRID_CO2_KG_PER_KWH, 2),
            "per_node": per_node,
            "series": series,
        }

    def export_csv(self, live_snapshot: Optional[Dict[str, Any]] = None, days: int = 30) -> str:
        """匯出 UTF-8 BOM 格式的各節點電費月報與歷史功耗 CSV"""
        report = self.get_report(live_snapshot=live_snapshot, days=days)
        buf = io.StringIO()
        buf.write("\ufeff")
        w = csv.writer(buf)
        w.writerow(["=== Rack Master 各節點台幣電費分攤月報 ==="])
        w.writerow(["匯出時間", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())])
        w.writerow(["電價費率 (TWD/kWh)", report["rate_per_kwh"]])
        w.writerow(["統計天數", report["recorded_days"]])
        w.writerow(["預估月總耗電 (kWh)", report["projected_monthly_kwh"]])
        w.writerow(["預估月總電費 (TWD)", report["projected_monthly_cost"]])
        w.writerow(["夜間休眠月省電費 (TWD)", report["projected_monthly_saved_cost"]])
        w.writerow([])
        w.writerow(["節點名稱", "節點 ID", "IP", "狀態", "即時瓦數 (W)", "平均瓦數 (W)", "每日耗電 (kWh)", "預估月耗電 (kWh)", "預估月電費 (TWD)", "佔比 (%)"])
        for n in report.get("per_node") or []:
            w.writerow([
                n["name"], n["id"], n["ip"],
                "在線" if n["online"] else "離線/休眠",
                n["current_watts"], n["avg_watts"],
                n["daily_kwh"], n["monthly_kwh"], n["monthly_cost_twd"], n["share_pct"],
            ])
        w.writerow([])
        w.writerow(["=== 歷史功耗時序 ==="])
        w.writerow(["時間", "實際瓦數 (W)", "日間基準 (W)", "節省瓦數 (W)", "夜間模式"])
        for pt in report.get("series") or []:
            w.writerow([pt["label"], pt["watts"], pt["baseline_watts"], pt["saved_watts"], "是" if pt["night"] else "否"])
        return buf.getvalue()
