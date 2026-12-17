"""
Rack Master v10.1 - 全機櫃 8 節點卡片服務校準 & Auto-OTA v2 驗證測試套件
"""

import asyncio
import os
import sys
import tempfile
import unittest
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.ota_manager import OTAManager
from services.workload_tracker import ClusterWorkloadTracker


class TestV101NodeAuditAndAutoOta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)

    def tearDown(self):
        self.db = None
        self.tmp.cleanup()

    def test_01_all_8_nodes_workloads_calibrated(self):
        class _FakeUptime:
            _last_results = {
                "nas_portal": {"up": 1, "latency_ms": 8.0},
                "home_assistant": {"up": 1, "latency_ms": 14.0},
                "matter_hub": {"up": 0, "latency_ms": 4000.0},  # 模擬 Matter 離線
                "openclaw": {"up": 1, "latency_ms": 12.0},
            }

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

        wt = ClusterWorkloadTracker(uptime=_FakeUptime(), docker_fleet=_FakeDocker())
        wt._ai_cache = {"ollama": {"online": True, "models": [{"name": "gemma3:4b"}], "running": []}, "open_webui": {"online": True}, "openclaw": {"online": True}}
        wt._ai_cache_ts = 9999999999.0

        nodes = {
            "master_pi": {"id": "master_pi", "name": "Raspberry Pi 4 (4GB) - Controller", "type": "master", "online": True},
            "jetson_agx": {
                "id": "jetson_agx", "name": "Jetson AGX Xavier Developer Kit", "type": "jetson", "online": True,
                "managed_services": {"rack-sd-worker": True, "rack-restic-backup": True},
                "storage": {"disks": [{"device": "/dev/nvme0n1", "type": "nvme", "used_gb": 100, "total_gb": 1000}]},
            },
            "jetson_nano": {
                "id": "jetson_nano", "name": "Nono-Jetson_Nano", "type": "jetson", "online": True,
                "managed_services": {"openclaw-auto-pair": True},
            },
            "kali_pi4_8g": {
                "id": "kali_pi4_8g", "name": "Kali Linux (Pi 4 8GB)", "type": "rpi_worker", "online": True,
                "managed_services": {"rack-canary-honeypot": True, "cloudflared": True},
            },
            "rpi_4g_ha": {
                "id": "rpi_4g_ha", "name": "Nono-PI4-4g", "type": "rpi_worker", "online": True,
                "managed_services": {"cloudflared": True},
            },
            "pc_rtx4070": {
                "id": "pc_rtx4070", "name": "Nono RTX 4070 PC", "type": "x86_minipc", "online": True,
                "cpu_percent": 22.0, "memory": {"percent": 48.0, "used_gb": 15.3, "total_gb": 32.0},
                "gpu": {"vram_used_mb": 2048, "vram_total_mb": 12288, "temp_c": 44},
                "compute_pool": {"enabled": True, "models": ["qwen2.5:14b"]},
            },
            "asus_router": {
                "id": "asus_router", "name": "ASUS 路由器", "type": "router", "online": True,
                "cpu_percent": 15.0, "clients": {"total_count": 14},
            },
            "cm754": {
                "id": "cm754", "name": "Nono-Switch", "type": "switch", "online": True,
                "ports": [{"port": 1, "status": "Up"}, {"port": 2, "status": "Down"}],
            },
        }
        summary = wt.build_summary(nodes)
        by_node = summary["by_node"]

        # Master 應含 Cloud NAS, TFT, AI 看門狗
        master_ids = [p["id"] for p in by_node["master_pi"]]
        self.assertIn("master_cloud_nas", master_ids)
        self.assertIn("master_tft_ui", master_ids)
        self.assertIn("master_watchdog_failover", master_ids)

        # AGX 應含 Ollama, SD 文生圖, NVMe NAS, Restic
        agx_ids = [p["id"] for p in by_node["jetson_agx"]]
        self.assertIn("xavier_ollama", agx_ids)
        self.assertIn("xavier_sd_worker", agx_ids)
        self.assertIn("xavier_nvme_nas", agx_ids)
        self.assertIn("xavier_restic_backup", agx_ids)

        # Kali 應含 8 項服務（蜜罐與 Cloudflare/熱備獨立呈現）
        self.assertEqual(len(by_node["kali_pi4_8g"]), 8)

        # HA 應含 3 項，且 Matter 離線時狀態必須為 alert（不再誤顯綠燈）
        ha_map = {p["id"]: p for p in by_node["rpi_4g_ha"]}
        self.assertIn("ha_cloudflared_primary", ha_map)
        self.assertEqual(ha_map["google_home_matter"]["status"], "alert")

        # PC 應含彈性算力池且 RAM 不再為 0%
        pc_map = {p["id"]: p for p in by_node["pc_rtx4070"]}
        self.assertIn("pc_compute_pc_rtx4070", pc_map)
        self.assertIn("RAM 48%", pc_map["agent_pc_rtx4070"]["detail"])

        # Router & Switch 顯示專屬名稱而非「節點核心遙測代理」
        self.assertIn("ASUS", by_node["asus_router"][0]["name"])
        self.assertIn("交換器", by_node["cm754"][0]["name"])

    def test_02_ota_real_bundle_versions_and_sha256_eval(self):
        ota = OTAManager(self.db, repo_root=ROOT)
        self.assertTrue(len(ota.get_local_version().split(".")) >= 3)

        b_rpi = ota.resolve_agent_bundle("rpi_worker")
        b_jet = ota.resolve_agent_bundle("jetson")
        b_uni = ota.resolve_agent_bundle("x86_minipc")
        self.assertGreaterEqual(tuple(int(x) for x in b_rpi["version"].split(".")[:3]), (2, 3, 0))
        self.assertGreaterEqual(tuple(int(x) for x in b_jet["version"].split(".")[:3]), (2, 3, 0))
        self.assertGreaterEqual(tuple(int(x) for x in b_uni["version"].split(".")[:3]), (5, 3, 0))
        self.assertEqual(b_rpi["transport"], "ssh")
        self.assertEqual(b_uni["transport"], "pull_http")
        self.assertTrue(bool(b_rpi["storage_ops_sha256"]))

        dev = {"id": "jetson_nano", "name": "Nano", "ip": "192.168.50.229", "type": "jetson", "paired": True}
        # 舊版 2.0.0 -> needs_upgrade True
        st_old = ota._evaluate_node_ota(dev, {"online": True, "agent_version": "2.0.0"})
        self.assertTrue(st_old["needs_upgrade"])

        # 同版但 SHA256 不同 -> needs_upgrade True
        st_drift = ota._evaluate_node_ota(dev, {"online": True, "agent_version": b_jet["version"], "agent_sha256": "deadbeef12345678"})
        self.assertTrue(st_drift["needs_upgrade"])

        # 版本與 SHA256 完全一致 -> needs_upgrade False
        st_ok = ota._evaluate_node_ota(dev, {
            "online": True,
            "agent_version": b_jet["version"],
            "agent_sha256": b_jet["sha256_short"],
            "storage_ops_sha256": b_jet["storage_ops_sha256_short"],
        })
        self.assertFalse(st_ok["needs_upgrade"])

    def test_03_ota_policy_window_and_canary_order(self):
        ota = OTAManager(self.db, repo_root=ROOT)
        pol = ota.get_policy()
        self.assertEqual(pol["mode"], "auto_window")
        self.assertTrue(pol["include_windows_pc"])

        saved = ota.update_policy({"mode": "auto_immediate", "window_start": "03:30", "window_end": "04:30"})
        self.assertEqual(saved["mode"], "auto_immediate")
        self.assertEqual(ota.get_policy()["window_start"], "03:30")

        self.assertTrue(ota._in_maintenance_window(datetime(2026, 12, 15, 4, 15), "04:00", "05:00"))
        self.assertFalse(ota._in_maintenance_window(datetime(2026, 12, 15, 6, 0), "04:00", "05:00"))

        order = sorted(["pc_rtx4070", "jetson_agx", "rpi_4g_ha", "kali_pi4_8g", "jetson_nano"], key=ota._canary_sort_key)
        self.assertEqual(order, ["jetson_nano", "kali_pi4_8g", "rpi_4g_ha", "jetson_agx", "pc_rtx4070"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
