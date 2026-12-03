# ==============================================================================
#  Rack Master v4.3 - UPS 不斷電系統監控與停電自動安全關機引擎 (UpsService)
#  對標 NUT (Network UPS Tools) / APC：即時電量、負載、剩餘續航與自動依序關機保護
# ==============================================================================

import time
import shutil
import subprocess
import logging
from typing import Dict, Any, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.UPS")


class UpsService:
    """監控 USB/網路 NUT UPS 狀態，市電中斷且電量低於門檻時自動依序安全保護整櫃"""

    def __init__(self, db: DatabaseManager, alert_service=None):
        self.db = db
        self.alerts = alert_service
        self._load_config()
        self._last_status: Optional[Dict[str, Any]] = None
        self._last_ts: float = 0.0

    def _default_cfg(self) -> Dict[str, Any]:
        return {
            "enabled": True,
            "ups_target": "ups@127.0.0.1",
            "auto_shutdown_enabled": True,
            "shutdown_battery_pct": 25,
            "shutdown_runtime_mins": 5,
            "shutdown_order": ["quant_kill_switch", "jetson_agx", "jetson_nano", "rpi_4g_ha", "master_pi"],
        }

    def _load_config(self):
        stored = self.db.get_service_config("ups_monitor", include_secrets=False) or {}
        cfg = self._default_cfg()
        cfg.update(stored)
        self.cfg = cfg

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        for k in ("enabled", "auto_shutdown_enabled"):
            if k in payload:
                self.cfg[k] = bool(payload[k])
        if "ups_target" in payload and payload["ups_target"]:
            self.cfg["ups_target"] = str(payload["ups_target"]).strip()
        if "shutdown_battery_pct" in payload:
            self.cfg["shutdown_battery_pct"] = max(10, min(80, int(payload["shutdown_battery_pct"])))
        if "shutdown_runtime_mins" in payload:
            self.cfg["shutdown_runtime_mins"] = max(1, min(60, int(payload["shutdown_runtime_mins"])))
        self.db.set_service_config("ups_monitor", True, self.cfg, {})
        self._last_status = None
        return dict(self.cfg)

    def get_status(self, force_refresh: bool = False, mock_raw: Optional[str] = None) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and mock_raw is None and self._last_status is not None and (now - self._last_ts) < 10.0:
            return self._last_status

        raw_kv: Dict[str, str] = {}
        connected = False
        note = "尚未偵測到 NUT UPS 硬體（接上 USB UPS 並安裝 nut 後自動啟用）"

        raw_text = mock_raw
        if raw_text is None and self.cfg.get("enabled") and shutil.which("upsc"):
            try:
                res = subprocess.run(
                    ["upsc", self.cfg.get("ups_target", "ups@127.0.0.1")],
                    capture_output=True, text=True, timeout=3,
                )
                if res.returncode == 0 and res.stdout.strip():
                    raw_text = res.stdout
            except Exception as e:
                note = f"NUT 連線逾時: {str(e)[:80]}"

        if raw_text:
            for line in raw_text.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    raw_kv[k.strip()] = v.strip()
            if raw_kv:
                connected = True
                note = "NUT UPS 即時監控連線中"

        ups_status = raw_kv.get("ups.status", "OFFLINE" if not connected else "OL")
        on_battery = "OB" in ups_status.upper()
        battery_pct = float(raw_kv.get("battery.charge", 100.0 if not connected else 0.0))
        runtime_secs = float(raw_kv.get("battery.runtime", 0.0))
        load_pct = float(raw_kv.get("ups.load", 0.0))
        input_v = float(raw_kv.get("input.voltage", 110.0 if not connected else 0.0))
        model_name = raw_kv.get("device.model") or raw_kv.get("ups.model") or "未連接實體 UPS"

        should_shutdown = (
            connected
            and on_battery
            and bool(self.cfg.get("auto_shutdown_enabled", True))
            and (
                battery_pct <= float(self.cfg.get("shutdown_battery_pct", 25))
                or (runtime_secs > 0 and runtime_secs / 60.0 <= float(self.cfg.get("shutdown_runtime_mins", 5)))
            )
        )

        result = {
            "connected": connected,
            "model": model_name,
            "ups_status": ups_status,
            "on_battery": on_battery,
            "battery_pct": round(battery_pct, 1),
            "runtime_mins": round(runtime_secs / 60.0, 1) if runtime_secs else 0.0,
            "load_pct": round(load_pct, 1),
            "input_voltage": round(input_v, 1),
            "should_trigger_shutdown": should_shutdown,
            "note": note,
            "config": dict(self.cfg),
            "updated_at": now,
        }
        if mock_raw is None:
            self._last_status = result
            self._last_ts = now
        return result

    def simulate_shutdown_plan(self) -> Dict[str, Any]:
        """乾跑模擬停電依序安全關機流程（不真的斷電）"""
        steps = [
            {"step": 1, "target": "quant_kill_switch", "action": "暫停量化引擎並鎖定新倉"},
            {"step": 2, "target": "jetson_agx", "action": "執行 sync 並安全關閉 Jetson AGX Xavier (保護 NVMe)"},
            {"step": 3, "target": "jetson_nano", "action": "安全停止 Docker 容器並關閉 Jetson Nano"},
            {"step": 4, "target": "rpi_4g_ha", "action": "安全關閉 Home Assistant 節點"},
            {"step": 5, "target": "master_pi", "action": "執行 SQLite checkpoint 並安全關閉 Pi 4 主控"},
        ]
        return {"status": "dry_run_ok", "shutdown_battery_pct": self.cfg["shutdown_battery_pct"], "steps": steps}
