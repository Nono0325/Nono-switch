import os
import sys
import tempfile
import unittest
from fastapi.testclient import TestClient

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT_DIR, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from services.model_hub_service import (
    parse_size_to_gb,
    evaluate_hardware_fit,
    validate_model_name,
    parse_ollama_search_html,
    parse_ollama_tags_html,
)
from listener import RackListener
from server import create_app


class TestV79ModelHub(unittest.TestCase):
    def test_01_size_parser_and_hardware_fit(self):
        self.assertEqual(parse_size_to_gb("5.2GB"), 5.2)
        self.assertEqual(parse_size_to_gb("512 MB"), 0.5)
        self.assertEqual(parse_size_to_gb("1.5 TB"), 1536.0)
        self.assertEqual(evaluate_hardware_fit(4.7)["tier"], "dual_fast")
        self.assertEqual(evaluate_hardware_fit(9.0)["tier"], "rtx4070_main")
        self.assertEqual(evaluate_hardware_fit(13.5)["tier"], "hybrid_slow")
        self.assertEqual(evaluate_hardware_fit(42.0)["tier"], "too_large")
        self.assertFalse(evaluate_hardware_fit(42.0)["rtx4070_ok"])

    def test_02_model_name_validation_blocks_injection(self):
        self.assertEqual(validate_model_name("qwen3:8b"), "qwen3:8b")
        self.assertEqual(validate_model_name("deepseek-r1:14b-q4_K_M"), "deepseek-r1:14b-q4_K_M")
        for bad in ("", "../etc/passwd", "qwen3; rm -rf /", "http://169.254.169.254/latest", "model$(id)"):
            with self.assertRaises(ValueError):
                validate_model_name(bad)

    def test_03_parse_ollama_search_and_tags_html(self):
        sample_search = '''
        <ul>
          <li class="border-t">
            <a href="/library/qwen4" class="group">
              <div><h2 title="qwen4"><span>qwen4</span></h2>
              <span title="Updated December 3, 2026">6d</span></div>
              <div><span class="bg-indigo-50">vision</span><span class="bg-indigo-50">tools</span><span class="bg-indigo-50">thinking</span></div>
              <p class="line-clamp-2">Next-gen multilingual reasoning model.</p>
              <span>4b</span><span>8b</span><span>14b</span>
            </a>
          </li>
        </ul>
        '''
        items = parse_ollama_search_html(sample_search)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "qwen4")
        self.assertEqual(items[0]["capabilities"], ["vision", "tools", "thinking"])
        self.assertEqual(items[0]["sizes"], ["4b", "8b", "14b"])
        self.assertEqual(items[0]["updated"], "6d")
        self.assertEqual(items[0]["recommended_tag"], "qwen4:8b")

        sample_tags = '''
        <div class="group px-4 py-3">
          <input class="command hidden" value="qwen3:8b" />
          <p class="col-span-2 text-neutral-500 text-[13px]">5.2GB</p>
          <p class="col-span-2 text-neutral-500 text-[13px]">40K</p>
          <div class="col-span-2 text-neutral-500 text-[13px]">Text</div>
          <span class="font-mono text-[11px]">500a1f067a9f</span>&nbsp;·&nbsp;2 months ago
        </div>
        '''
        tags = parse_ollama_tags_html("qwen3", sample_tags)
        self.assertEqual(len(tags), 1)
        self.assertEqual(tags[0]["tag"], "qwen3:8b")
        self.assertEqual(tags[0]["size_gb"], 5.2)
        self.assertEqual(tags[0]["context"], "40K")
        self.assertEqual(tags[0]["fit"]["tier"], "dual_fast")

    def test_04_hub_api_rbac_and_curated_endpoint(self):
        tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        try:
            os.environ["RACKMASTER_DATA_DIR"] = tmpdir.name
            listener = RackListener()
            listener.db.upsert_user("boss", "StrongPass!2026", role="admin")
            listener.db.upsert_user("viewer1", "StrongPass!2026", role="viewer")
            listener.db.set_meta("setup_completed", "true")
            app = create_app(listener)
            client = TestClient(app)

            # Unauth blocked
            self.assertEqual(client.get("/api/ai/hub/discover?sort=curated").status_code, 401)

            # Viewer can read curated models but CANNOT pull or delete
            v_tok = client.post("/api/auth/login", json={"username": "viewer1", "password": "StrongPass!2026"}).json()["access_token"]
            r_cur = client.get("/api/ai/hub/discover?sort=curated", headers={"Authorization": f"Bearer {v_tok}"})
            self.assertEqual(r_cur.status_code, 200)
            self.assertTrue(len(r_cur.json()["models"]) >= 5)
            r_pull_v = client.post("/api/ai/hub/pull", headers={"Authorization": f"Bearer {v_tok}"}, json={"model": "qwen3:8b", "target": "jetson_agx"})
            self.assertEqual(r_pull_v.status_code, 403)

            # Admin gets 400 on invalid model name injection
            a_tok = client.post("/api/auth/login", json={"username": "boss", "password": "StrongPass!2026"}).json()["access_token"]
            r_bad = client.post("/api/ai/hub/pull", headers={"Authorization": f"Bearer {a_tok}"}, json={"model": "bad;rm -rf /", "target": "jetson_agx"})
            self.assertEqual(r_bad.status_code, 400)
            self.assertEqual(client.get("/api/ai/hub/pull-status", headers={"Authorization": f"Bearer {a_tok}"}).status_code, 200)
        finally:
            try:
                tmpdir.cleanup()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
