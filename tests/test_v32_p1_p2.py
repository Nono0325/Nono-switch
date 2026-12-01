# ==============================================================================
#  Rack Master v3.2 - P1/P2 完整自動化驗證套件
#  涵蓋：
#    1. P1-2 Docker 容器名稱防指令注入驗證 + 跨機容器 API 權限保護
#    2. P2-2 純標準庫 RFC 6238 TOTP 2FA 完整登入攔截、驗證與停用閉環
#    3. P2-2 全站安全稽核軌跡 (Audit Trail) 持久化紀錄與搜尋
#    4. P2-1 FastAPI 現代 lifespan 啟動與模組化 APIRouter 零 DeprecationWarning
# ==============================================================================

import os
import gc
import sys
import shutil
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from fastapi.testclient import TestClient
from listener import RackListener
from server import create_app
from services.docker_service import validate_container_name
from services.audit_2fa_service import generate_totp_secret, compute_totp, verify_totp


class TestV32P1P2(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="rm_v32_test_")

    def tearDown(self):
        gc.collect()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_01_docker_container_name_injection_blocked(self):
        """驗證 Docker 容器名稱嚴格白名單攔截任何 Shell 指令注入字元"""
        self.assertEqual(validate_container_name("open-webui"), "open-webui")
        self.assertEqual(validate_container_name("homeassistant_2026.8"), "homeassistant_2026.8")
        for bad in ("openclaw; rm -rf /", "$(whoami)", "foo | cat /etc/passwd", "../bad", ""):
            with self.assertRaises(ValueError):
                validate_container_name(bad)

    def test_02_totp_rfc6238_and_full_2fa_login_flow(self):
        """驗證純標準庫 RFC 6238 TOTP 演算法與完整 2FA 啟用 -> 登入挑戰 -> 驗證通過 -> 停用流程"""
        sec = generate_totp_secret()
        code = compute_totp(sec, for_time=1700000000)
        self.assertEqual(len(code), 6)
        self.assertTrue(verify_totp(sec, code, for_time=1700000000))
        self.assertFalse(verify_totp(sec, "000000" if code != "000000" else "999999", for_time=1700000000))

        listener = RackListener(data_dir=self.tmpdir, strict_pairing=True)
        listener.db.upsert_user("admin", "secret123", role="admin")
        listener.db.set_meta("setup_completed", "true")
        app = create_app(listener)
        client = TestClient(app)

        # 1. 未啟用 2FA 時直接登入成功並寫入 Audit Trail
        r1 = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"})
        self.assertEqual(r1.status_code, 200)
        tok = r1.json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        # 2. 開始 2FA 設定 -> 故意輸錯 6 位碼應被拒 -> 輸入正確 6 位碼成功啟用
        st_setup = client.post("/api/auth/2fa/setup", headers=hdr).json()
        real_secret = st_setup["secret"]
        bad_en = client.post("/api/auth/2fa/enable", headers=hdr, json={"code": "000000" if compute_totp(real_secret) != "000000" else "999999"})
        self.assertEqual(bad_en.status_code, 400)

        live_code = compute_totp(real_secret)
        ok_en = client.post("/api/auth/2fa/enable", headers=hdr, json={"code": live_code})
        self.assertEqual(ok_en.status_code, 200)
        self.assertTrue(ok_en.json()["enabled"])

        # 3. 啟用 2FA 後登入：未帶 totp_code 應回傳 requires_2fa=True（不發 JWT）
        r2 = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json().get("requires_2fa"))
        self.assertNotIn("access_token", r2.json())

        # 4. 帶錯 totp_code 應回 401
        r3 = client.post("/api/auth/login", json={"username": "admin", "password": "secret123", "totp_code": "111111" if live_code != "111111" else "222222"})
        self.assertEqual(r3.status_code, 401)

        # 5. 帶正確 totp_code 登入成功並簽發 JWT
        r4 = client.post("/api/auth/login", json={"username": "admin", "password": "secret123", "totp_code": compute_totp(real_secret)})
        self.assertEqual(r4.status_code, 200)
        self.assertIn("access_token", r4.json())

        # 6. 驗證 Audit Trail 已記錄所有安全事件
        audit_r = client.get("/api/audit/logs?limit=20", headers=hdr)
        self.assertEqual(audit_r.status_code, 200)
        actions = [x["action"] for x in audit_r.json().get("logs", [])]
        self.assertIn("login_success", actions)
        self.assertIn("2fa_enabled", actions)
        self.assertIn("login_2fa_failed", actions)

        # 7. 驗證停用 2FA
        dis_r = client.post("/api/auth/2fa/disable", headers=hdr, json={"code": compute_totp(real_secret)})
        self.assertEqual(dis_r.status_code, 200)
        self.assertFalse(dis_r.json()["enabled"])

    def test_03_docker_fleet_api_and_lifespan_modern(self):
        """驗證 Docker Fleet API 受 JWT 保護、攔截無效操作，且 server.py 已完全移除棄用之 on_event"""
        with open(os.path.join(MASTER_DIR, "server.py"), "r", encoding="utf-8") as f:
            server_src = f.read()
        self.assertNotIn("@app.on_event", server_src)
        self.assertIn("lifespan=lifespan", server_src)

        listener = RackListener(data_dir=self.tmpdir, strict_pairing=True)
        listener.db.upsert_user("admin", "secret123", role="admin")
        listener.db.set_meta("setup_completed", "true")
        app = create_app(listener)
        client = TestClient(app)

        self.assertEqual(client.get("/api/docker/fleet").status_code, 401)
        tok = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        fl = client.get("/api/docker/fleet", headers=hdr)
        self.assertEqual(fl.status_code, 200)
        self.assertIn("containers", fl.json())

        # 不合法動作與注入名稱均應回 400
        bad_act = client.post("/api/docker/jetson_nano/openclaw/destroy", headers=hdr)
        self.assertEqual(bad_act.status_code, 400)
        bad_name = client.post("/api/docker/jetson_nano/bad;rm/restart", headers=hdr)
        self.assertEqual(bad_name.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
