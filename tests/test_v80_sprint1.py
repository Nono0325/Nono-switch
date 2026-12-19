import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER = os.path.join(ROOT, "master")
if MASTER not in sys.path:
    sys.path.insert(0, MASTER)

from core.database import DatabaseManager
from services.energy_analytics import EnergyAnalyticsService
from services.v80_infra_service import V80InfraService


class TestV80Sprint1(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="rm_v80_s1_")
        self.db = DatabaseManager(data_dir=self.tmpdir)
        self.energy = EnergyAnalyticsService(self.db, sample_interval_secs=0.0)
        self.mock_ha = MagicMock()
        self.infra = V80InfraService(self.db, ha_service=self.mock_ha)

    def test_01_per_node_energy_report_and_csv(self):
        snap = {
            "night_mode": {"active": False},
            "nodes": {
                "pi4_master": {"name": "Pi 4 Master", "type": "master", "ip": "192.168.50.105", "online": True, "cpu_percent": 20, "temp_c": 46.5},
                "jetson_agx": {"name": "Jetson AGX Xavier", "type": "jetson", "ip": "192.168.50.253", "online": True, "power_w": 18.5, "temp_c": 52.0},
                "kali_pi4": {"name": "Kali Pi 4 8GB", "type": "node", "ip": "192.168.50.239", "online": True, "power_w": 4.2, "temp_c": 44.0},
            },
        }
        self.energy.maybe_record_sample(snap, force=True)
        rep = self.energy.get_report(live_snapshot=snap, days=30)
        self.assertIn("per_node", rep)
        self.assertEqual(len(rep["per_node"]), 3)
        # AGX Xavier should be highest monthly cost
        self.assertEqual(rep["per_node"][0]["id"], "jetson_agx")
        self.assertGreater(rep["per_node"][0]["monthly_cost_twd"], 0)
        self.assertAlmostEqual(sum(n["share_pct"] for n in rep["per_node"]), 100.0, delta=0.5)

        csv_out = self.energy.export_csv(live_snapshot=snap, days=30)
        self.assertTrue(csv_out.startswith("\ufeff"))
        self.assertIn("Jetson AGX Xavier", csv_out)
        self.assertIn("預估月電費 (TWD)", csv_out)

    def test_02_thermal_guard_hysteresis_and_validation(self):
        cfg = self.infra.save_thermal_config({
            "enabled": True,
            "agx_warn_temp_c": 70,
            "agx_throttle_temp_c": 78,
            "agx_recover_temp_c": 65,
            "throttle_nvp_mode": 2,
            "ha_fan_entity": "switch.rack_fan",
            "cooldown_secs": 30,
        })
        self.assertEqual(cfg["agx_throttle_temp_c"], 78.0)

        with self.assertRaises(ValueError):
            self.infra.save_thermal_config({"throttle_nvp_mode": 99})

        # Mock SSH for nvpmodel switching
        self.infra._ssh_exec = MagicMock(return_value=(0, "", ""))
        self.infra._thermal_state["last_action_ts"] = 0.0

        # Trigger throttle at 80°C
        res_hot = self.infra.evaluate_thermal_guard({"nodes": {"jetson_agx": {"name": "Jetson AGX", "temp_c": 80.5}}})
        self.assertEqual(res_hot["status"], "throttled")
        self.assertTrue(self.infra._thermal_state["throttled"])
        self.mock_ha.call_service.assert_called_with("switch", "turn_on", {"entity_id": "switch.rack_fan"})

        # Simulate cooldown passed & temp cooled to 62°C -> recover MAXN
        self.infra._thermal_state["last_action_ts"] = 0.0
        res_cool = self.infra.evaluate_thermal_guard({"nodes": {"jetson_agx": {"name": "Jetson AGX", "temp_c": 62.0}}})
        self.assertEqual(res_cool["status"], "recovered")
        self.assertFalse(self.infra._thermal_state["throttled"])
        self.mock_ha.call_service.assert_called_with("switch", "turn_off", {"entity_id": "switch.rack_fan"})

    def test_03_restic_security_validation_and_r2_secret_masking(self):
        with self.assertRaises(ValueError):
            self.infra.list_snapshot_files("bad;rm -rf /")
        with self.assertRaises(ValueError):
            self.infra.restore_snapshot_item("b21e5739", "/etc/passwd")
        with self.assertRaises(ValueError):
            self.infra.restore_snapshot_item("b21e5739", "/mnt/Xavier/../../etc/shadow")

        saved = self.infra.save_r2_settings({
            "enabled": True,
            "account_id": "acc123",
            "bucket": "my-bucket",
            "access_key_id": "AKIA_TEST",
            "secret_access_key": "SUPER_SECRET_R2_KEY",
        })
        self.assertTrue(saved["has_secret"])
        self.assertEqual(saved["secret_access_key"], "")
        full = self.infra.get_r2_settings(include_secret=True)
        self.assertEqual(full["secret_access_key"], "SUPER_SECRET_R2_KEY")

    def test_04_trusted_proxy_defaults_to_loopback_only(self):
        import server
        from routers import nas_portal_router
        self.assertIn("127.0.0.1", server.TRUSTED_PROXY_IPS)
        self.assertIn("::1", server.TRUSTED_PROXY_IPS)
        self.assertNotIn("192.168.50.12", server.TRUSTED_PROXY_IPS)
        self.assertNotIn("192.168.50.239", server.TRUSTED_PROXY_IPS)
        self.assertIn("127.0.0.1", nas_portal_router.TRUSTED_PROXY_IPS)
        self.assertNotIn("192.168.50.12", nas_portal_router.TRUSTED_PROXY_IPS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
