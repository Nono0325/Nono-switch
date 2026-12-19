import os
import sys
import tempfile
import unittest
from fastapi.testclient import TestClient

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT_DIR, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app, _extract_client_ip, _is_trusted_proxy
from routers.nas_portal_router import create_nas_portal_app


class TestV74SecurityHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["RACKMASTER_DATA_DIR"] = cls.tmpdir.name
        cls.listener = RackListener()
        cls.listener.db.upsert_user("admin_sec", "StrongPass!2026", role="admin")
        cls.listener.db.set_meta("setup_completed", "true")
        cls.listener.db.set_meta("public_origin", "https://rack.nono.me.uk")
        cls.app = create_app(cls.listener)
        cls.nas_app = create_nas_portal_app(cls.listener)
        cls.client = TestClient(cls.app)
        cls.nas_client = TestClient(cls.nas_app)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.tmpdir.cleanup()
        except Exception:
            pass

    def _login(self):
        r = self.client.post("/api/auth/login", json={"username": "admin_sec", "password": "StrongPass!2026"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"], r.cookies.get("rm_session")

    def test_01_cors_blocks_untrusted_origin(self):
        r = self.client.get("/api/health", headers={"Origin": "https://evil.example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.headers.get("access-control-allow-origin"))

        r_ok = self.client.get("/api/health", headers={"Origin": "https://rack.nono.me.uk"})
        self.assertEqual(r_ok.headers.get("access-control-allow-origin"), "https://rack.nono.me.uk")
        self.assertEqual(r_ok.headers.get("access-control-allow-credentials"), "true")

    def test_02_swagger_docs_disabled_by_default(self):
        for p in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self.client.get(p).status_code, 404, f"{p} should be disabled")
            self.assertEqual(self.nas_client.get(p).status_code, 404, f"NAS {p} should be disabled")

    def test_03_query_token_rejected_on_http_and_ws(self):
        tok, _ = self._login()
        fresh = TestClient(self.app)
        # Query ?token= MUST be rejected (401) when no Cookie/Bearer is present
        r_q = fresh.get(f"/api/status?token={tok}")
        self.assertEqual(r_q.status_code, 401)
        # Bearer header still works
        r_b = fresh.get("/api/status", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(r_b.status_code, 200)
        # Cookie still works
        r_c = fresh.get("/api/status", cookies={"rm_session": tok})
        self.assertEqual(r_c.status_code, 200)

        # WebSocket ?token= MUST be rejected (no Cookie)
        with self.assertRaises(Exception):
            with fresh.websocket_connect(f"/ws/rack?token={tok}") as ws:
                ws.receive_json()

    def test_04_ollama_pool_blocks_cloudflare_proxied_traffic(self):
        # Direct LAN request (testclient without CF headers) -> allowed
        r_lan = self.client.get("/api/ollama-pool/api/tags")
        self.assertEqual(r_lan.status_code, 200)
        # Cloudflare Tunnel forwarded request (with CF-Connecting-IP / CF-Ray) -> BLOCKED (403)
        r_cf = self.client.get(
            "/api/ollama-pool/api/tags",
            headers={"CF-Connecting-IP": "1.2.3.4", "CF-Ray": "abc123-TPE"},
        )
        self.assertEqual(r_cf.status_code, 403)
        r_xff = self.client.get("/api/ollama-pool/api/tags", headers={"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(r_xff.status_code, 403)

    def test_05_trusted_proxy_ip_extraction(self):
        # By default (v13.0+ zero-hardcode security), only loopback proxies are trusted unless RACKMASTER_TRUSTED_PROXIES is set
        self.assertTrue(_is_trusted_proxy("127.0.0.1"))
        self.assertTrue(_is_trusted_proxy("::1"))
        self.assertFalse(_is_trusted_proxy("192.168.50.12"))
        self.assertFalse(_is_trusted_proxy("192.168.50.99"))
        self.assertFalse(_is_trusted_proxy("8.8.8.8"))

    def test_06_security_headers_and_hsts_over_cloudflare(self):
        r = self.client.get(
            "/api/health",
            headers={"X-Forwarded-Proto": "https", "CF-Connecting-IP": "203.0.113.5"},
        )
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r.headers.get("x-frame-options"), "SAMEORIGIN")
        self.assertIn("camera=()", r.headers.get("permissions-policy", ""))
        self.assertIn("default-src 'self'", r.headers.get("content-security-policy", ""))
        self.assertIn("max-age=31536000", r.headers.get("strict-transport-security", ""))

        rn = self.nas_client.get(
            "/nas-api/portal/info",
            headers={"X-Forwarded-Proto": "https", "CF-Connecting-IP": "203.0.113.5"},
        )
        self.assertEqual(rn.headers.get("x-frame-options"), "DENY")
        self.assertEqual(rn.headers.get("referrer-policy"), "no-referrer")
        self.assertIn("max-age=31536000", rn.headers.get("strict-transport-security", ""))

    def test_07_token_version_revocation_invalidates_old_jwt(self):
        tok, _ = self._login()
        self.assertEqual(self.client.get("/api/status", headers={"Authorization": f"Bearer {tok}"}).status_code, 200)
        self.listener.db.bump_user_token_version("admin_sec")
        self.assertEqual(self.client.get("/api/status", headers={"Authorization": f"Bearer {tok}"}).status_code, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
