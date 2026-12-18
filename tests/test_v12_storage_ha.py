import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.v12_ops_service import V12OpsService
from tft_ui.renderer import render_screen


class TestV12StorageHA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(data_dir=self.tmp.name)
        self.alerts = MagicMock()
        self.svc = V12OpsService(db=self.db, repo_root=REPO_ROOT, alert_service=self.alerts)

    def tearDown(self):
        try:
            if hasattr(self.db, "_conn") and self.db._conn:
                self.db._conn.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def test_overview_includes_storage_ha(self):
        ov = self.svc.get_overview()
        self.assertIn("storage_ha", ov)
        ha = ov["storage_ha"]
        for key in ("boot_media", "root_device", "standby_sd_present", "ssd_guard_active", "can_sync_sd", "schedule"):
            self.assertIn(key, ha)

    def test_sd_failover_detection_emits_critical_alert_once(self):
        with patch.object(self.svc, "_detect_linux_root_device", return_value="/dev/mmcblk0p2"), \
             patch("services.v12_ops_service.os.name", "posix"), \
             patch("services.v12_ops_service.os.path.exists", return_value=True), \
             patch("services.v12_ops_service.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="inactive\n", returncode=3)
            st1 = self.svc.get_storage_ha_status(force_refresh=True)
            st2 = self.svc.get_storage_ha_status(force_refresh=True)

        self.assertEqual(st1["boot_media"], "sd_failover")
        self.assertFalse(st1["can_sync_sd"])
        self.assertEqual(st2["boot_media"], "sd_failover")
        # Must emit critical alert exactly once per boot cycle
        self.alerts.record_custom_event.assert_called_once()
        kwargs = self.alerts.record_custom_event.call_args.kwargs
        self.assertEqual(kwargs["rule_id"], "storage_sd_failover_active")
        self.assertEqual(kwargs["severity"], "critical")

    def test_trigger_sd_mirror_blocks_invalid_mode_and_failover_mode(self):
        with self.assertRaises(ValueError):
            self.svc.trigger_sd_mirror("invalid_mode")

        with patch.object(self.svc, "_detect_linux_root_device", return_value="/dev/mmcblk0p2"), \
             patch("services.v12_ops_service.os.name", "posix"), \
             patch("services.v12_ops_service.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="inactive\n", returncode=3)
            with self.assertRaises(RuntimeError) as ctx:
                self.svc.trigger_sd_mirror("fast")
            self.assertIn("安全鎖定", str(ctx.exception))

    def test_tft_renderer_handles_sd_failover_banner(self):
        state = {
            "version": "12.0.0",
            "snapshot": {
                "nodes": {},
                "energy_live": {"total_watts": 42.0},
                "storage_ha": {"boot_media": "sd_failover", "root_device": "/dev/mmcblk0p2"},
            },
        }
        img = render_screen(state, screen="overview", theme="dark")
        self.assertEqual(img.size, (320, 240))


if __name__ == "__main__":
    unittest.main()
