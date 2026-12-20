"""
Rack Master v11.1 - 10 款新插件生態 (P1–P4 原生插件 + P5–P10 Docker Plugin SDK v2) 驗證測試套件
"""

import asyncio
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.plugin_apps_service import PluginAppsService, _is_public_http_url, _extract_readable_html
from services.plugin_manager import PluginManager


class TestV111PluginEcosystem(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)
        self.apps = PluginAppsService(self.db, data_dir=self.tmp.name)
        self.pm = PluginManager(self.db)

    def tearDown(self):
        self.db = None
        self.tmp.cleanup()

    def test_01_p1_voice_notes_crud(self):
        item = asyncio.run(self.apps.create_voice_note(
            title="作業系統第 6 週",
            transcript="今天講解虛擬記憶體與分頁替換演算法 LRU，下週五前繳交實驗報告。",
        ))
        self.assertTrue(item["id"].startswith("vn_"))
        self.assertIn("作業系統", item["summary_md"])
        self.assertEqual(len(self.apps.list_voice_notes(query="LRU")), 1)
        self.apps.delete_voice_note(item["id"])
        self.assertEqual(len(self.apps.list_voice_notes()), 0)

    def test_02_p2_subscriptions_and_warranty_math(self):
        soon = (date.today() + timedelta(days=2)).isoformat()
        res = self.apps.upsert_subscription({
            "name": "Cloudflare 網域",
            "kind": "subscription",
            "amount": 10,
            "currency": "USD",
            "billing_cycle": "yearly",
            "next_due_date": soon,
            "remind_days": 3,
        })
        self.assertEqual(res["summary"]["active_subscriptions"], 1)
        self.assertEqual(res["summary"]["upcoming_due_count"], 1)
        self.assertGreater(res["summary"]["monthly_twd"], 20.0)

        res2 = self.apps.upsert_subscription({
            "name": "Samsung 970 EVO 1TB",
            "kind": "warranty",
            "amount": 2990,
            "currency": "TWD",
            "billing_cycle": "one_time",
            "next_due_date": "2030-12-01",
        })
        self.assertEqual(res2["summary"]["warranties"], 1)

    def test_03_p3_web_clipper_ssrf_guard_and_html_extract(self):
        for bad in ("http://127.0.0.1:8080/", "http://192.168.50.105/", "http://localhost/admin", "file:///etc/passwd"):
            ok, _ = _is_public_http_url(bad)
            self.assertFalse(ok, f"SSRF 防護應阻擋 {bad}")

        title, body = _extract_readable_html("<html><head><title>Test &amp; Demo</title><script>evil()</script></head><body><h1>Hello</h1><p>World offline text</p></body></html>")
        self.assertEqual(title, "Test & Demo")
        self.assertIn("World offline text", body)
        self.assertNotIn("evil()", body)

    def test_04_p4_net_diag_injection_guard(self):
        with self.assertRaises(ValueError):
            self.apps.run_ping("192.168.50.1; rm -rf /")
        with self.assertRaises(ValueError):
            self.apps.send_wol_and_log("INVALID_MAC")

    def test_05_p5_to_p10_docker_catalog_and_native_registry(self):
        reg = self.pm.list_plugins()
        for tab in ("voice_notes", "subscriptions", "web_clipper", "net_diag"):
            self.assertIn(tab, reg["enabled_tabs"])

        cat = self.pm.list_docker_catalog()
        self.assertGreaterEqual(len(cat), 8)
        codes = [c["code"] for c in cat]
        for expected in ("P5", "P6", "P7", "P8", "P9", "P10", "P11", "P12"):
            self.assertIn(expected, codes)

        # 驗證 dry-run 指令安全組合
        self.db.upsert_device({
            "id": "kali_pi4_8g",
            "name": "Kali Pi 4",
            "type": "rpi_worker",
            "ip": "192.168.50.239",
            "port": 9100,
            "ssh_user": "kali",
            "ssh_pass": "dummy",
            "paired": 1,
        })
        dr = self.pm.install_docker_plugin_sync("docker_vaultwarden", dry_run=True)
        self.assertEqual(dr["status"], "dry_run")
        self.assertIn("vaultwarden/server:latest", dr["command"])
        self.assertIn("8222:80", dr["command"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
