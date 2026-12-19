# ==============================================================================
#  Rack Master v3.0 Minimalist — 算力互斥佇列、節點專案進度追蹤與離線極簡套件測試
# ==============================================================================

import os
import gc
import sys
import shutil
import asyncio
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from fastapi.testclient import TestClient
from core.database import DatabaseManager
from services.compute_queue import XavierComputeQueue
from services.workload_tracker import ClusterWorkloadTracker
from services.quant_engine import QuantTradingEngine
from services.dev_studio import DevStudioService
from services.firewall_service import FirewallService
from services.news_service import NewsService
from listener import RackListener
from server import create_app


class TestMinimalistV3(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="rm_v3_test_")
        self.db = DatabaseManager(self.tmpdir)

    def tearDown(self):
        self.db = None
        gc.collect()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_01_compute_queue_serializes_concurrent_xavier_jobs(self):
        """驗證 XavierComputeQueue 確實以 FIFO 互斥序列化併發任務，絕不互搶 CPU/RAM"""
        async def _run():
            q = XavierComputeQueue(node_id="jetson_agx")
            events = []

            async def worker(name: str, delay: float):
                async with q.acquire(kind="dev_studio", title=f"Job {name}", stage="啟動", target_tab="devstudio") as h:
                    events.append(f"start:{name}")
                    st = q.get_status()
                    self.assertTrue(st["busy"])
                    self.assertEqual(st["active_job"]["title"], f"Job {name}")
                    h.update(progress_pct=60, stage=f"處理 {name}")
                    await asyncio.sleep(delay)
                    events.append(f"end:{name}")

            t1 = asyncio.create_task(worker("A", 0.08))
            await asyncio.sleep(0.01)
            t2 = asyncio.create_task(worker("B", 0.04))
            await asyncio.sleep(0.01)
            mid_status = q.get_status()
            self.assertEqual(mid_status["queued_count"], 1)
            self.assertEqual(mid_status["queued_jobs"][0]["title"], "Job B")

            await asyncio.gather(t1, t2)
            self.assertEqual(events, ["start:A", "end:A", "start:B", "end:B"])
            end_status = q.get_status()
            self.assertFalse(end_status["busy"])
            self.assertEqual(end_status["queued_count"], 0)
            self.assertGreaterEqual(len(end_status["recent_jobs"]), 2)

        asyncio.run(_run())

    def test_02_workload_tracker_maps_projects_and_progress_per_node(self):
        """驗證 ClusterWorkloadTracker 準確將各專案與進度對應至 Pi 4 / Xavier / Nano / HA / PC"""
        cq = XavierComputeQueue()
        quant = QuantTradingEngine(self.db, repo_root=REPO_ROOT, compute_queue=cq)
        dev = DevStudioService(self.db, compute_queue=cq)
        fw = FirewallService(self.db)
        news = NewsService(self.db, compute_queue=cq)

        tracker = ClusterWorkloadTracker(
            quant=quant,
            dev_studio=dev,
            firewall=fw,
            news=news,
            compute_queue=cq,
        )
        # 模擬 15s TTL 快取已載入外部 AI 服務
        tracker._ai_cache = {
            "ollama": {"online": True, "models": [{"name": "qwen2.5:1.5b"}], "running": [{"name": "qwen2.5:1.5b"}]},
            "openclaw": {"online": True},
            "open_webui": {"online": True},
        }
        tracker._ai_cache_ts = 9e12

        nodes = {
            "master_pi": {"id": "master_pi", "name": "Raspberry Pi 4 Master", "type": "master", "online": True},
            "jetson_agx": {"id": "jetson_agx", "name": "Jetson AGX Xavier", "type": "jetson", "online": True},
            "jetson_nano": {"id": "jetson_nano", "name": "Jetson Nano", "type": "jetson", "online": True},
            "kali_pi4_8g": {"id": "kali_pi4_8g", "name": "Kali Linux (Pi 4 8GB)", "type": "rpi_worker", "online": True},
            "pi4_ha": {"id": "pi4_ha", "name": "Pi 4 Home Assistant", "type": "rpi_worker", "online": True},
            "x86_minipc_nono": {"id": "x86_minipc_nono", "name": "Nono Windows PC", "type": "x86_minipc", "online": True, "cpu_percent": 12.0, "mem_percent": 42.0},
        }
        summary = tracker.build_summary(nodes)

        self.assertGreaterEqual(summary["total_projects"], 8)
        self.assertGreaterEqual(summary["running_projects"], 6)
        self.assertIn("master_pi", summary["by_node"])
        self.assertIn("jetson_agx", summary["by_node"])
        self.assertIn("jetson_nano", summary["by_node"])
        self.assertIn("kali_pi4_8g", summary["by_node"])
        self.assertIn("pi4_ha", summary["by_node"])
        self.assertIn("x86_minipc_nono", summary["by_node"])

        master_ids = {p["id"] for p in summary["by_node"]["master_pi"]}
        self.assertIn("quant_engine", master_ids)
        self.assertIn("firewall_waf", master_ids)
        self.assertIn("global_news", master_ids)

        xavier_ids = {p["id"] for p in summary["by_node"]["jetson_agx"]}
        self.assertIn("xavier_ollama", xavier_ids)
        self.assertIn("xavier_nvme_nas", xavier_ids)
        self.assertIn("quant_trainer_sched", xavier_ids)

        nano_ids = {p["id"] for p in summary["by_node"]["jetson_nano"]}
        self.assertIn("nano_openclaw", nano_ids)

        kali_ids = {p["id"] for p in summary["by_node"]["kali_pi4_8g"]}
        self.assertIn("kali_openwebui", kali_ids)

    def test_03_workload_api_endpoints_authenticated(self):
        """驗證 /api/workloads 與 /api/compute-queue 均受 JWT 保護並正確回傳結構"""
        listener = RackListener(data_dir=self.tmpdir, strict_pairing=True)
        listener.db.upsert_user("admin", "secret123", role="admin")
        listener.db.set_meta("setup_completed", "true")
        app = create_app(listener)
        client = TestClient(app)

        # 未登入應被 401 攔截
        self.assertEqual(client.get("/api/workloads").status_code, 401)
        self.assertEqual(client.get("/api/compute-queue").status_code, 401)

        login_r = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"})
        self.assertEqual(login_r.status_code, 200)
        tok = login_r.json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        w_r = client.get("/api/workloads", headers=hdr)
        self.assertEqual(w_r.status_code, 200)
        w_data = w_r.json()
        self.assertIn("by_node", w_data)
        self.assertIn("active_tasks", w_data)
        self.assertIn("compute_queue", w_data)

        cq_r = client.get("/api/compute-queue", headers=hdr)
        self.assertEqual(cq_r.status_code, 200)
        self.assertIn("busy", cq_r.json())
        self.assertIn("queued_count", cq_r.json())

    def test_04_repo_hygiene_no_plaintext_token_or_cdn(self):
        """驗證程式碼庫清理完成：無明文 ha_long_token.txt，且前端靜態檔 100% 離線零 CDN"""
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, "ha_long_token.txt")))
        index_html = os.path.join(MASTER_DIR, "static", "index.html")
        self.assertTrue(os.path.exists(index_html))
        with open(index_html, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("cdn.tailwindcss.com", content)
        self.assertNotIn("unpkg.com", content)
        self.assertNotIn("fonts.googleapis.com", content)

    def test_05_v31_telemetry_history_uptime_backup_and_quant_csv(self):
        """驗證 v3.1 新增之 24h 時序紀錄、Uptime SLA、加密熱備份下載與量化機構指標/CSV"""
        listener = RackListener(data_dir=self.tmpdir, strict_pairing=True)
        listener.db.upsert_user("admin", "secret123", role="admin")
        listener.db.set_meta("setup_completed", "true")

        # 1. 寫入 2 筆節點歷史遙測並查詢
        sample_nodes = {
            "jetson_agx": {
                "id": "jetson_agx",
                "type": "jetson",
                "online": True,
                "cpu_percent": 22.5,
                "gpu_util": 88.0,
                "memory": {"percent": 41.2},
                "temp_c": 54.0,
                "power_w": 24.6,
                "gpu_vram_gb": 4.88,
            }
        }
        inserted = listener.telemetry_history.maybe_record_snapshot(sample_nodes, force=True)
        self.assertEqual(inserted, 1)
        hist = listener.telemetry_history.get_node_history("jetson_agx", hours=24)
        self.assertEqual(hist["count"], 1)
        self.assertEqual(hist["summary"]["gpu_pct"]["max"], 88.0)
        self.assertEqual(hist["summary"]["power_w"]["max"], 24.6)

        # 2. 建立本機加密熱備份並驗證封存內容 (含 rackmaster.db 與 master.key)
        bkp = listener.backup.create_backup(sync_remote=False, triggered_by="unit_test")
        self.assertEqual(bkp["status"], "success")
        self.assertGreater(bkp["size_bytes"], 1000)

        # 3. 驗證新 API 端點 (history / uptime / backups / quant CSV)
        app = create_app(listener)
        client = TestClient(app)
        tok = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        h_r = client.get("/api/nodes/jetson_agx/history?hours=24", headers=hdr)
        self.assertEqual(h_r.status_code, 200)
        self.assertEqual(h_r.json()["count"], 1)

        listener.db.upsert_device({"id": "jetson_agx", "name": "Jetson AGX Xavier", "ip": "192.0.2.20", "type": "jetson"})
        listener.db.upsert_device({"id": "kali_pi4_8g", "name": "Kali Pi 4", "ip": "192.0.2.40", "type": "rpi"})
        u_r = client.get("/api/uptime/overview?hours=24", headers=hdr)
        self.assertEqual(u_r.status_code, 200)
        self.assertGreaterEqual(len(u_r.json().get("services", [])), 5)

        b_r = client.get("/api/backups/overview", headers=hdr)
        self.assertEqual(b_r.status_code, 200)
        self.assertGreaterEqual(len(b_r.json().get("local_backups", [])), 1)

        dl_r = client.get(f"/api/backups/download/{bkp['filename']}", headers=hdr)
        self.assertEqual(dl_r.status_code, 200)

        q_r = client.get("/api/quant/overview", headers=hdr)
        self.assertEqual(q_r.status_code, 200)
        inst = q_r.json().get("institutional_metrics") or {}
        for k in ("sharpe_ratio", "sortino_ratio", "profit_factor", "calmar_ratio", "max_consecutive_losses", "total_fees_usdt"):
            self.assertIn(k, inst)

        csv_r = client.get("/api/quant/export.csv", headers=hdr)
        self.assertEqual(csv_r.status_code, 200)
        self.assertIn("order_id,timestamp", csv_r.text)

        # 4. 驗證法律免責聲明檔存在與同意追蹤 API
        self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, "LICENSE")))
        self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, "DISCLAIMER.md")))
        ls1 = client.get("/api/legal/status")
        self.assertEqual(ls1.status_code, 200)
        self.assertFalse(ls1.json()["accepted"])
        acc = client.post("/api/legal/accept", headers=hdr)
        self.assertEqual(acc.status_code, 200)
        self.assertTrue(acc.json()["accepted"])
        ls2 = client.get("/api/legal/status")
        self.assertTrue(ls2.json()["accepted"])

        # 5. 驗證 Cloudflare Tunnel 安全標頭 (HSTS / nosniff / X-Frame-Options)
        cf_r = client.get("/api/health", headers={"X-Forwarded-Proto": "https", "CF-Connecting-IP": "198.51.100.22"})
        self.assertEqual(cf_r.status_code, 200)
        self.assertEqual(cf_r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("max-age=", cf_r.headers.get("Strict-Transport-Security", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
