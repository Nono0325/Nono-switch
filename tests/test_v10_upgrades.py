"""
Rack Master v10.0 (S3 / S4 / S5 / S6) Verification Suite
"""

import asyncio
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.docker_service import ClusterDockerService
from services.local_model_registry import LocalModelRegistry
from services.failover_sync_service import FailoverSyncService
from services.workload_tracker import ClusterWorkloadTracker
from tft_ui.renderer import render_screen_png_bytes, hit_test


class TestV10Upgrades(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)

    def tearDown(self):
        self.db = None
        self.tmp.cleanup()

    def test_01_s3_tft_watchdog_alert_banner_and_hit_test(self):
        state = {
            "watchdog_open": {
                "id": "inc_demo1",
                "target_name": "Google Home Matter",
                "error_detail": "ConnectTimeout",
                "recommended_action": "restart_container",
                "severity": "critical",
            }
        }
        png = render_screen_png_bytes(state, screen="alert_banner", theme="dark")
        self.assertGreater(len(png), 1500)
        self.assertEqual(hit_test("alert_banner", 50, 190), "alert_ai_heal")
        self.assertEqual(hit_test("alert_banner", 160, 190), "alert_ack")
        self.assertEqual(hit_test("alert_banner", 260, 190), "alert_silence")

    def test_02_s4_docker_run_args_builder_safe_quoting(self):
        svc = ClusterDockerService(self.db)
        insp = {
            "Config": {
                "Image": "neosmemo/memos:stable",
                "Env": ["PATH=/usr/bin", "TZ=Asia/Taipei", "SECRET=a b;rm -rf /"],
                "Cmd": ["-k", "_"],
            },
            "HostConfig": {
                "RestartPolicy": {"Name": "unless-stopped"},
                "NetworkMode": "bridge",
                "PortBindings": {"5230/tcp": [{"HostIp": "", "HostPort": "5230"}]},
            },
            "Mounts": [
                {"Type": "bind", "Source": "/opt/memos", "Destination": "/var/opt/memos", "RW": True},
            ],
        }
        args = svc._build_docker_run_args("memos", "rack-rollback:memos", insp)
        self.assertIn("--name memos", args)
        self.assertIn("-p 5230:5230/tcp", args)
        self.assertIn("-v /opt/memos:/var/opt/memos", args)
        self.assertIn("'SECRET=a b;rm -rf /'", args)  # shlex.quote 徹底防指令注入
        self.assertIn("rack-rollback:memos", args)

    def test_03_s5_smart_fast_and_deep_routing(self):
        reg = LocalModelRegistry(self.db)
        reg._cache_ts = 9999999999.0
        reg._cache = {
            "models": [
                {
                    "value": "pc_rtx4070::qwen2.5:14b",
                    "name": "qwen2.5:14b",
                    "node_id": "pc_rtx4070",
                    "node_name": "Nono RTX 4070 PC",
                    "role": "elastic_pc",
                    "priority": 100,
                    "ollama_url": "http://192.168.50.59:11434",
                    "size_gb": 8.4,
                    "loaded": False,
                    "yielding": False,
                },
                {
                    "value": "jetson_agx::gemma3:4b",
                    "name": "gemma3:4b",
                    "node_id": "jetson_agx",
                    "node_name": "Jetson AGX Xavier",
                    "role": "base_cluster",
                    "priority": 50,
                    "ollama_url": "http://192.168.50.253:11435",
                    "size_gb": 3.1,
                    "loaded": True,
                    "yielding": False,
                },
            ]
        }
        # auto:fast -> 選輕量熱載入 gemma3:4b
        _, m_fast, _ = asyncio.run(reg.resolve_model("auto:fast"))
        self.assertEqual(m_fast, "gemma3:4b")

        # auto:deep -> 選 RTX 4070 qwen2.5:14b
        _, m_deep, _ = asyncio.run(reg.resolve_model("auto:deep"))
        self.assertEqual(m_deep, "qwen2.5:14b")

        # 策略儲存
        pol = reg.update_policy({"auto_wol_on_deep": False})
        self.assertFalse(pol["auto_wol_on_deep"])

    def test_04_s6_failover_hot_sqlite_backup(self):
        fo = FailoverSyncService(self.db)
        dst = os.path.join(self.tmp.name, "hot_copy.db")
        kb = fo._create_hot_sqlite_copy(dst)
        self.assertTrue(os.path.exists(dst))
        self.assertGreater(kb, 0.0)
        st = fo.get_status()
        self.assertIn("failover-takeover.sh", st["takeover_cmd"])

    def test_05_kali_and_nano_workloads_accuracy(self):
        class _FakeDocker:
            _cache = {
                "containers": [
                    {"device_id": "kali_pi4_8g", "name": "open-webui", "state": "running"},
                    {"device_id": "kali_pi4_8g", "name": "adguardhome", "state": "running"},
                    {"device_id": "kali_pi4_8g", "name": "uptime-kuma", "state": "running"},
                    {"device_id": "kali_pi4_8g", "name": "memos", "state": "running"},
                    {"device_id": "kali_pi4_8g", "name": "n8n", "state": "running"},
                    {"device_id": "kali_pi4_8g", "name": "rustdesk-hbbs", "state": "running"},
                ]
            }

        wt = ClusterWorkloadTracker(docker_fleet=_FakeDocker())
        wt._ai_cache = {"open_webui": {"online": True}, "openclaw": {"online": True}}
        wt._ai_cache_ts = 9999999999.0
        summary = wt.build_summary({
            "kali_pi4_8g": {"id": "kali_pi4_8g", "name": "Kali Linux (Pi 4 8GB)", "online": True},
            "jetson_nano": {"id": "jetson_nano", "name": "Jetson Nano", "online": True},
        })
        kali_ids = [p["id"] for p in summary["by_node"]["kali_pi4_8g"]]
        nano_ids = [p["id"] for p in summary["by_node"]["jetson_nano"]]
        self.assertEqual(len(kali_ids), 8)
        self.assertIn("kali_openwebui", kali_ids)
        self.assertIn("kali_adguard", kali_ids)
        self.assertIn("kali_uptime_kuma", kali_ids)
        self.assertIn("nano_openclaw", nano_ids)
        self.assertNotIn("nano_openwebui", nano_ids)


if __name__ == "__main__":
    unittest.main(verbosity=2)
