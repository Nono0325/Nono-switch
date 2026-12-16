import io
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from fastapi.testclient import TestClient

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT_DIR, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.plugin_manager import PluginManager
from services.cs_grad_service import (
    CSGradAdmissionService,
    _is_public_http_url,
    _extract_dates_from_text,
    compute_program_status,
    auto_classify_document,
)
from listener import RackListener
from server import create_app


class TestV112CSGradPlugin(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmpdir.name)
        self.svc = CSGradAdmissionService(self.db, local_models=None, alert_service=None, data_dir=self.tmpdir.name)

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        try:
            self.tmpdir.cleanup()
        except Exception:
            pass

    def test_01_plugin_registered_removable_and_20_programs_seeded(self):
        pm = PluginManager(self.db)
        listed = pm.list_plugins()
        ids = {p["id"] for p in listed["plugins"]}
        self.assertIn("addon_cs_grad_hub", ids)
        cs_plugin = next(p for p in listed["plugins"] if p["id"] == "addon_cs_grad_hub")
        self.assertTrue(cs_plugin["removable"])
        self.assertEqual(cs_plugin["tab_id"], "cs_grad")

        # 確認可自由卸載與重新安裝
        pm.delete_plugin("addon_cs_grad_hub")
        after_del = {p["id"] for p in pm.list_plugins()["plugins"]}
        self.assertNotIn("addon_cs_grad_hub", after_del)
        pm.install_plugin({"id": "addon_cs_grad_hub"})
        after_reinstall = {p["id"] for p in pm.list_plugins()["plugins"]}
        self.assertIn("addon_cs_grad_hub", after_reinstall)

        # 內建 21 所台灣指標資工所（含虎尾科大）
        progs = self.svc.list_programs()
        self.assertGreaterEqual(len(progs), 21)
        unis = {p["university"] for p in progs}
        self.assertIn("國立臺灣大學", unis)
        self.assertIn("國立清華大學", unis)
        self.assertIn("國立陽明交通大學", unis)
        self.assertIn("國立成功大學", unis)
        self.assertIn("國立虎尾科技大學", unis)

    def test_02_ssrf_guard_and_roc_date_and_status_math(self):
        for bad_url in (
            "http://127.0.0.1:8080/api/status",
            "http://localhost/admin",
            "http://192.168.50.105:8080/",
            "http://10.0.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "file:///etc/passwd",
        ):
            ok, _ = _is_public_http_url(bad_url)
            self.assertFalse(ok, f"SSRF guard MUST block {bad_url}")

        dates = _extract_dates_from_text("115年12月20日開始報名，截止日期為 115/12/25，口試為 2027-01-10")
        self.assertIn("2026-12-20", dates)
        self.assertIn("2026-12-25", dates)
        self.assertIn("2027-01-10", dates)

        today = date(2026, 12, 16)
        st_urgent = compute_program_status("2026-12-10", "2026-12-18", today=today)
        self.assertEqual(st_urgent["status"], "urgent")
        self.assertTrue(st_urgent["urgent"])
        self.assertEqual(st_urgent["days_left"], 2)

        st_open = compute_program_status("2026-12-10", "2026-12-30", today=today)
        self.assertEqual(st_open["status"], "open")

        st_closed = compute_program_status("2026-11-01", "2026-11-15", today=today)
        self.assertEqual(st_closed["status"], "closed")

    def test_03_document_upload_autoclassify_and_offline_pdf_merge(self):
        from pypdf import PdfReader

        self.assertEqual(auto_classify_document("歷年成績單_排名證明.pdf"), "02_transcript")
        self.assertEqual(auto_classify_document("研究計畫_EdgeAI.docx"), "04_research")
        self.assertEqual(auto_classify_document("自傳與報考動機.md"), "03_sop")

        d1 = self.svc.upload_document(
            "01_個人簡歷.md",
            "# Nono 個人簡歷\n國立大學資工系，實作 Rack Master 異質機櫃系統，CPU 降 58.8%，GitHub: https://github.com/Nono0325/Nono-switch".encode("utf-8"),
        )
        self.assertEqual(d1["category"], "01_cv")
        self.assertGreater(d1["word_count"], 20)

        d2 = self.svc.upload_document(
            "專題作品_EdgeRack.txt",
            "邊緣異質機櫃：採用雙層 LDP 隱私保護與 Dueling DDQN 排程器，延遲降低 49%，RAM 節省 33.2%。".encode("utf-8"),
        )
        self.assertEqual(d2["category"], "05_projects")

        pack = self.svc.update_school_pack(
            "ntu_csie",
            {
                "doc_ids": [d1["id"], d2["id"]],
                "include_cover": True,
                "recommendations": [{"professor": "王教授", "status": "requested", "due_date": "2026-12-25"}],
            },
        )
        self.assertEqual(len(pack["selected_docs"]), 2)
        self.assertGreater(pack["readiness_pct"], 0)

        pdf_bytes, out_name = self.svc.export_school_pdf("ntu_csie", include_cover=True)
        self.assertTrue(out_name.endswith(".pdf"))
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        reader = PdfReader(io.BytesIO(pdf_bytes))
        self.assertGreaterEqual(len(reader.pages), 3)  # cover + 2 docs

    def test_04_ai_review_and_mock_interview_and_auth_api(self):
        import asyncio

        self.svc.upload_document(
            "專題實作_RackMaster.md",
            "# Rack Master\n實作 Ed25519 授權與 SQLite WAL 連線池，壓測 CPU 降 58.8%、RAM 省 33.2%。https://github.com/Nono0325/Nono-switch".encode("utf-8"),
        )
        rev = asyncio.run(
            self.svc.run_ai_review(
                program_id="ntu_csie",
                track_focus="系統架構與資安",
                extra_context="GPA 3.85，想申請台大資工系統組",
            )
        )
        self.assertIn("scores", rev)
        self.assertEqual(len(rev["scores"]), 6)
        self.assertGreaterEqual(rev["overall_score"], 50)
        self.assertTrue(len(rev["rewrite_examples"]) >= 1)

        iv = asyncio.run(self.svc.generate_mock_interview(program_id="ntu_csie", track_focus="系統架構"))
        self.assertEqual(len(iv["questions"]), 10)

        # JWT 認證與 API 端點保護驗證
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td2:
            listener = RackListener(config_path=os.path.join(td2, "empty.yaml"), data_dir=td2)
            listener.db.upsert_user("admin", "StrongPass!2026", role="admin")
            listener.db.set_meta("setup_completed", "true")
            app = create_app(listener)
            try:
                with TestClient(app) as client:
                    # 未登入攔截 401
                    self.assertEqual(client.get("/api/cs-grad/overview").status_code, 401)
                    tok = client.post("/api/auth/login", json={"username": "admin", "password": "StrongPass!2026"}).json()["access_token"]
                    hdr = {"Authorization": f"Bearer {tok}"}

                    r_ov = client.get("/api/cs-grad/overview", headers=hdr)
                    self.assertEqual(r_ov.status_code, 200)
                    self.assertGreaterEqual(r_ov.json()["stats"]["total_programs"], 20)

                    # SSRF 網址匯入應回 400
                    r_ssrf = client.post("/api/cs-grad/programs/parse-url", json={"url": "http://192.168.50.105:8080/"}, headers=hdr)
                    self.assertEqual(r_ssrf.status_code, 400)
            finally:
                listener.db.close()


if __name__ == "__main__":
    unittest.main()
