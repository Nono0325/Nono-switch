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
from services.v80_netsec_service import V80NetSecService


class TestV80Sprint34NetSec(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="rm_v80_s34_")
        self.db = DatabaseManager(data_dir=self.tmpdir)
        self.mock_fw = MagicMock()
        self.mock_alerts = MagicMock()
        self.svc = V80NetSecService(self.db, firewall_service=self.mock_fw, alert_service=self.mock_alerts)

    def test_01_canary_token_auth_and_auto_block_protection(self):
        self.svc.set_canary_token("secret-canary-token-xyz")
        self.assertTrue(self.svc.verify_canary_token("secret-canary-token-xyz"))
        self.assertFalse(self.svc.verify_canary_token("wrong-token"))
        self.assertFalse(self.svc.verify_canary_token(""))

        # Enable auto-block
        self.svc.save_honeypot_settings(True)
        # Attacker IP -> should auto-block & record alert
        r1 = self.svc.record_honeypot_hit({
            "source_ip": "192.168.50.199",
            "source_port": 54321,
            "decoy_port": 2323,
            "decoy_name": "telnet-decoy",
            "payload_preview": "admin",
        })
        self.assertTrue(r1["auto_blocked"])
        self.mock_fw.block_ip.assert_called_once()
        self.mock_alerts.record_event.assert_called_once()

        # Registered rack node IP must NEVER be auto-blocked even if probed
        self.db.upsert_device({"id": "master_pi", "name": "Master", "ip": "192.0.2.10", "type": "master"})
        self.mock_fw.block_ip.reset_mock()
        r2 = self.svc.record_honeypot_hit({
            "source_ip": "192.0.2.10",
            "source_port": 55555,
            "decoy_port": 2222,
            "decoy_name": "ssh-decoy",
        })
        self.assertFalse(r2["auto_blocked"])
        self.mock_fw.block_ip.assert_not_called()

        ov = self.svc.get_honeypot_overview()
        self.assertEqual(ov["hits_24h"], 2)
        self.assertEqual(ov["unique_attackers_24h"], 2)

    def test_02_speedtest_overview_and_kali_apps(self):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "INSERT INTO speedtest_samples (ts, download_mbps, upload_mbps, ping_ms, jitter_ms, packet_loss_pct) VALUES (strftime('%s','now'), 312.5, 108.4, 8.2, 1.1, 0.0)"
            )
        ov = self.svc.get_speedtest_overview(days=7)
        self.assertEqual(ov["sample_count"], 1)
        self.assertAlmostEqual(ov["avg_download_mbps"], 312.5)
        self.assertEqual(len(ov["series"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
