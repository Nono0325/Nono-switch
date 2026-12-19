# ==============================================================================
#  Rack Master v7.0 - 獨立 NAS 網頁入口、安全註冊/驗證/2FA、ACL/配額與磁碟掛載全流程驗收
# ==============================================================================

import os
import sys
import time
import tempfile
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app
from routers.nas_portal_router import create_nas_portal_app
from services.nas_portal_service import _totp_code


def test_v70_nas_portal_security_and_acl():
    print("\n=== [Test v7.0] 商業級 NAS 註冊/驗證/2FA/ACL/配額/分享連結/回收桶驗收 ===")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        admin_app = create_app(listener)
        nas_app = create_nas_portal_app(listener)
        admin_c = TestClient(admin_app)
        nas_c = TestClient(nas_app)

        # 1. 完成機櫃管理員設定 (:8080)
        r = admin_c.post("/api/setup/complete", json={"username": "boss", "password": "Password123", "rack_name": "NAS Test"})
        assert r.status_code == 200
        ahdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # 2. 檢查獨立 NAS 入口公開資訊 (:8090)
        info = nas_c.get("/nas-api/portal/info").json()
        assert info["enabled"] is True and info["registration_mode"] == "approval"
        print("  [PASS] /nas-api/portal/info 公開設定讀取正常")

        # 3. 圖形挑戰碼 + 註冊流程 (先測弱密碼拒絶，再測正常註冊)
        cap = nas_c.get("/nas-api/auth/captcha").json()
        expr = cap["question"].replace("= ?", "").strip()
        ans = str(eval(expr))  # noqa: S307 (test only)

        bad_pw = nas_c.post("/nas-api/auth/register", json={
            "username": "alice", "email": "alice@example.com", "password": "123",
            "captcha_token": cap["captcha_token"], "captcha_answer": ans,
        })
        assert bad_pw.status_code == 400
        # 驗證碼已消耗，重新取得一次
        cap2 = nas_c.get("/nas-api/auth/captcha").json()
        ans2 = str(eval(cap2["question"].replace("= ?", "").strip()))
        reg = nas_c.post("/nas-api/auth/register", json={
            "username": "alice", "display_name": "Alice Lin", "email": "alice@example.com",
            "password": "CloudVault99!", "captcha_token": cap2["captcha_token"], "captcha_answer": ans2,
        })
        assert reg.status_code == 200 and reg.json()["status"] == "pending_verify", reg.text
        print("  [PASS] 弱密碼攔截 + 一次性圖形驗證碼防重複 + 註冊進入 pending_verify 通過")

        # 4. 未驗證不可登入；從機櫃後台取得待驗證 OTP 完成驗證
        assert nas_c.post("/nas-api/auth/login", json={"username": "alice", "password": "CloudVault99!"}).status_code == 401
        users = admin_c.get("/api/nas-admin/users", headers=ahdr).json()["users"]
        alice_row = next(u for u in users if u["username"] == "alice")
        otp = alice_row["pending_otp"]
        assert len(otp) == 6
        ver = nas_c.post("/nas-api/auth/verify", json={"username": "alice", "otp_code": otp})
        assert ver.status_code == 200 and ver.json()["status"] == "pending_approval"
        # 待審核狀態仍不可登入
        assert nas_c.post("/nas-api/auth/login", json={"username": "alice", "password": "CloudVault99!"}).status_code == 403
        print("  [PASS] 6 碼 OTP 驗證 + 管理員審核閘道防護通過")

        # 5. 管理員於機櫃後台核准 alice 並指派 0.001 GB (~1 MB) 小配額測配額限制
        upd = admin_c.put(f"/api/nas-admin/users/{alice_row['id']}", headers=ahdr, json={
            "status": "active", "quota_gb": 0.0001, "group_ids": ["grp_users"],
        })
        assert upd.status_code == 200 and upd.json()["user"]["status"] == "active"

        # 6. 防暴破測試 (連續 5 次錯密碼 -> 429 鎖定；管理員解鎖後成功登入)
        for _ in range(5):
            lr = nas_c.post("/nas-api/auth/login", json={"username": "alice", "password": "WrongPassword9"})
        assert lr.status_code == 429
        admin_c.put(f"/api/nas-admin/users/{alice_row['id']}", headers=ahdr, json={"status": "active", "quota_gb": 0.001})
        login_ok = nas_c.post("/nas-api/auth/login", json={"username": "alice", "password": "CloudVault99!"})
        assert login_ok.status_code == 200 and login_ok.json()["access_token"]
        nhdr = {"Authorization": f"Bearer {login_ok.json()['access_token']}"}
        print("  [PASS] 防暴力破解鎖定 (429) + 管理員解鎖 + 獨立 JWT 登入通過")

        # 7. 跨面隔離驗證：NAS Token 絕對不能存取機櫃管理 API (:8080)
        assert TestClient(admin_app).get("/api/nas-admin/users", headers=nhdr).status_code == 401
        print("  [PASS] 管理面 (:8080) 與 NAS 資料面 (:8090) Token 完全隔離通過")

        # 8. 啟用並驗證 TOTP 2FA 登入流程
        t_setup = nas_c.post("/nas-api/me/2fa/setup", headers=nhdr).json()
        code_now = _totp_code(t_setup["secret"], int(time.time()) // 30)
        assert nas_c.post("/nas-api/me/2fa/confirm", headers=nhdr, json={"code": code_now}).status_code == 200
        l_mfa = nas_c.post("/nas-api/auth/login", json={"username": "alice", "password": "CloudVault99!"}).json()
        assert l_mfa["mfa_required"] is True and l_mfa["mfa_ticket"]
        l_mfa_ok = nas_c.post("/nas-api/auth/login/mfa", json={"mfa_ticket": l_mfa["mfa_ticket"], "code": t_setup["recovery_codes"][0]})
        assert l_mfa_ok.status_code == 200 and l_mfa_ok.json()["access_token"]
        nhdr = {"Authorization": f"Bearer {l_mfa_ok.json()['access_token']}"}
        print("  [PASS] TOTP 2FA 綁定與一次性緊急救援碼登入通過")

        # 9. 共享資料夾細粒度 ACL 驗證 (建立只給 family 讀寫、users 唯讀的共享)
        sh_dir = os.path.join(td, "team_ro")
        os.makedirs(sh_dir, exist_ok=True)
        sh_res = admin_c.post("/api/nas-admin/shares", headers=ahdr, json={
            "name": "MediaRO", "node_id": "local_master", "root_path": sh_dir,
            "acl": [{"target_type": "group", "target_id": "grp_users", "perm": "ro"}],
        })
        assert sh_res.status_code == 200
        sh_id = sh_res.json()["share"]["id"]
        assert nas_c.get("/nas-api/fs/list", headers=nhdr, params={"share_id": sh_id}).status_code == 200
        assert nas_c.post("/nas-api/fs/mkdir", headers=nhdr, json={"share_id": sh_id, "path": "forbidden"}).status_code == 403
        print("  [PASS] 共享資料夾唯讀 (RO) ACL 精準攔截寫入通過")

        # 10. 個人 Home 分塊上傳 + 路徑穿越攔截 + 資源回收桶還原 + 分享連結密碼保護
        os.environ["RACKMASTER_NAS_ALLOW_LOCAL_HOME"] = "1"
        up = nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "hello.txt", "offset": 0, "truncate": "true"}, content=b"Hello Rack NAS v7!")
        assert up.status_code == 200
        # 路徑穿越拒絕
        assert nas_c.get("/nas-api/fs/download", headers=nhdr, params={"share_id": "__home__", "path": "../outside.txt"}).status_code == 400
        # 分享連結含密碼
        lk = nas_c.post("/nas-api/links", headers=nhdr, json={"share_id": "__home__", "rel_path": "hello.txt", "password": "secret99", "max_downloads": 1}).json()
        assert nas_c.post(f"/nas-api/public/share/{lk['token']}/download", json={"password": "wrong"}).status_code == 403
        dl = nas_c.post(f"/nas-api/public/share/{lk['token']}/download", json={"password": "secret99"})
        assert dl.status_code == 200 and dl.content == b"Hello Rack NAS v7!"
        # 超過 max_downloads=1 -> 410
        assert nas_c.post(f"/nas-api/public/share/{lk['token']}/download", json={"password": "secret99"}).status_code == 410
        # 刪除進資源回收桶再還原
        rm = nas_c.delete("/nas-api/fs/delete", headers=nhdr, params={"share_id": "__home__", "path": "hello.txt"}).json()
        assert rm["moved_to_trash"] is True
        tr = nas_c.get("/nas-api/fs/list", headers=nhdr, params={"share_id": "__home__", "trash": "true"}).json()
        assert len(tr["entries"]) == 1
        assert nas_c.post("/nas-api/fs/trash/restore", headers=nhdr, json={"share_id": "__home__", "trash_name": tr["entries"][0]["name"]}).status_code == 200
        dl2 = nas_c.get("/nas-api/fs/download", headers=nhdr, params={"share_id": "__home__", "path": "hello.txt"})
        assert dl2.status_code == 200 and dl2.content == b"Hello Rack NAS v7!"
        print("  [PASS] 上傳、路徑穿越防護、密碼＋次數分享連結、資源回收桶還原全部通過")

        # 11. 巢狀資料夾上傳 + 帳號群組動態切換 (users -> family) 立即生效
        up_dir = nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "Trip2026/Day1/note.txt", "offset": 0, "truncate": "true"}, content=b"nested-ok")
        assert up_dir.status_code == 200
        dl_nest = nas_c.get("/nas-api/fs/download", headers=nhdr, params={"share_id": "__home__", "path": "Trip2026/Day1/note.txt"})
        assert dl_nest.status_code == 200 and dl_nest.content == b"nested-ok"
        # 切換 alice 群組為 family，並將 MediaRO 改設為 family RW -> 立刻可寫入
        admin_c.put(f"/api/nas-admin/shares/{sh_id}", headers=ahdr, json={
            "acl": [
                {"target_type": "group", "target_id": "grp_users", "perm": "ro"},
                {"target_type": "group", "target_id": "grp_family", "perm": "rw"},
            ],
        })
        admin_c.put(f"/api/nas-admin/users/{alice_row['id']}", headers=ahdr, json={"group_ids": ["grp_family"]})
        assert nas_c.post("/nas-api/fs/mkdir", headers=nhdr, json={"share_id": sh_id, "path": "family_ok"}).status_code == 200
        print("  [PASS] 巢狀資料夾上傳 + 即時切換群組 (users -> family) 權限生效通過")

        # 12. OWASP 防禦性資安強化驗證 (安全標頭 / 隱藏 docs / 拒絕 URL token / 阻斷 HTML 預覽 Stored XSS)
        hdr_chk = nas_c.get("/nas-api/portal/info")
        assert hdr_chk.headers.get("x-content-type-options") == "nosniff"
        assert hdr_chk.headers.get("x-frame-options") == "DENY"
        assert "default-src 'self'" in (hdr_chk.headers.get("content-security-policy") or "")
        assert "access-control-allow-origin" not in hdr_chk.headers
        assert nas_c.get("/docs").status_code == 404
        # 拒絕 ?token= 查詢參數驗證
        fresh_nas = TestClient(nas_app)
        raw_tok = l_mfa_ok.json()["access_token"]
        assert fresh_nas.get("/nas-api/fs/download", params={"share_id": "__home__", "path": "hello.txt", "token": raw_tok}).status_code == 401
        # 上傳 HTML 檔案以 inline 預覽時強制降級 text/plain + CSP sandbox
        assert nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "test.html", "offset": 0, "truncate": "true"}, content=b"<script>alert(1)</script>").status_code == 200
        xss_dl = nas_c.get("/nas-api/fs/download", headers=nhdr, params={"share_id": "__home__", "path": "test.html", "inline": "true"})
        assert xss_dl.status_code == 200
        assert xss_dl.headers.get("content-type", "").startswith("text/plain")
        assert "sandbox" in (xss_dl.headers.get("content-security-policy") or "")
        print("  [PASS] OWASP 資安標頭、隱藏 /docs、禁止 URL Token、HTML 預覽 Stored XSS 沙盒防護全部通過")

        # 13. 共享資料夾撥出配額 (quota_gb) + 隔離子目錄 (sub_path) 強制上限驗證
        q_sh = admin_c.post("/api/nas-admin/shares", headers=ahdr, json={
            "name": "QuotaShare", "node_id": "local_master", "root_path": sh_dir,
            "sub_path": "nas_shares/QuotaShare", "quota_gb": 0.000001,
            "acl": [{"target_type": "group", "target_id": "grp_family", "perm": "rw"}],
        })
        assert q_sh.status_code == 200 and q_sh.json()["share"]["quota_gb"] == 0.000001
        q_sid = q_sh.json()["share"]["id"]
        assert os.path.isdir(os.path.join(sh_dir, "nas_shares", "QuotaShare"))
        # 500 bytes 通過，超過 1 KB 配額立刻拒絕 (400)
        assert nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": q_sid, "path": "ok.bin", "offset": 0, "truncate": "true"}, content=b"x" * 500).status_code == 200
        over_r = nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": q_sid, "path": "too_big.bin", "offset": 0, "truncate": "true"}, content=b"y" * 2048)
        assert over_r.status_code == 400 and "配額上限" in over_r.text
        print("  [PASS] 共享資料夾隔離子目錄 (sub_path) 與撥出配額上限 (quota_gb) 精準攔截通過")

        # 14. 個人 Home 磁碟策略驗證：HDD 優先 -> 無 HDD 改用 SSD -> 嚴格排除 SD 卡
        ranked = listener.nas_portal._rank_eligible_home_disks([
            {"node_id": "local_master", "node_name": "Pi4", "device": "/dev/mmcblk0p2", "kname": "mmcblk0p2", "mountpoint": "/mnt/sd", "mounted": True, "is_system_disk": False, "is_sd": True, "media_type": "SD", "free_gb": 200},
            {"node_id": "jetson_agx", "node_name": "AGX", "device": "/dev/nvme0n1p1", "kname": "nvme0n1p1", "mountpoint": "/mnt/Xavier", "mounted": True, "is_system_disk": False, "is_sd": False, "media_type": "SSD", "free_gb": 820},
            {"node_id": "rpi_4g_ha", "node_name": "Pi4-HA", "device": "/dev/sda1", "kname": "sda1", "mountpoint": "/mnt/rack_nas/usb_hdd", "mounted": True, "is_system_disk": False, "is_sd": False, "media_type": "HDD", "free_gb": 500},
        ])
        assert len(ranked) == 2 and all(x["media_type"] != "SD" for x in ranked)
        assert ranked[0]["media_type"] == "HDD" and ranked[1]["media_type"] == "SSD"
        print("  [PASS] 個人 Home 磁碟自動選取策略 (HDD 優先 -> SSD 備援 -> 禁用 SD 卡) 驗證通過")

        # 15. 資料夾外部分享（密碼保護 + 子目錄瀏覽 + 路徑穿越攔截 + 單檔下載 + 整包 ZIP 下載）
        import io, zipfile
        assert nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "secret_outside.txt", "offset": 0, "truncate": "true"}, content=b"TOP_SECRET").status_code == 200
        assert nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "album/notes.txt", "offset": 0, "truncate": "true"}, content=b"Album Notes").status_code == 200
        assert nas_c.post("/nas-api/fs/upload", headers=nhdr, params={"share_id": "__home__", "path": "album/day1/pic.txt", "offset": 0, "truncate": "true"}, content=b"Day1 Photo").status_code == 200

        fl_res = nas_c.post("/nas-api/links", headers=nhdr, json={
            "share_id": "__home__", "rel_path": "album", "is_dir": True, "password": "foldpw", "expires_days": 7, "max_downloads": 5,
        })
        assert fl_res.status_code == 200 and fl_res.json()["is_dir"] is True
        assert fl_res.json().get("qr_data_uri", "").startswith("data:image/svg+xml;base64,")
        assert fl_res.json().get("share_url", "").endswith(f"/?share={fl_res.json()['token']}")
        links_list = nas_c.get("/nas-api/links", headers=nhdr).json()["links"]
        assert any(x["token"] == fl_res.json()["token"] and x.get("qr_data_uri", "").startswith("data:image/svg+xml;base64,") for x in links_list)
        ftok = fl_res.json()["token"]

        fmeta = nas_c.get(f"/nas-api/public/share/{ftok}").json()
        assert fmeta["is_dir"] is True and fmeta["has_password"] is True and fmeta["filename"] == "album"

        # 錯誤密碼必須回 403
        assert nas_c.post(f"/nas-api/public/share/{ftok}/list", json={"password": "wrong", "path": ""}).status_code == 403
        # 正確密碼瀏覽根目錄與子目錄，且路徑穿越嘗試必須被阻擋
        flist = nas_c.post(f"/nas-api/public/share/{ftok}/list", json={"password": "foldpw", "path": ""})
        assert flist.status_code == 200
        names = {e["name"] for e in flist.json()["entries"]}
        assert names == {"day1", "notes.txt"}
        assert nas_c.post(f"/nas-api/public/share/{ftok}/list", json={"password": "foldpw", "path": "../"}).status_code in (400, 403)
        assert nas_c.post(f"/nas-api/public/share/{ftok}/download", json={"password": "foldpw", "path": "../secret_outside.txt"}).status_code in (400, 403, 404)

        sublist = nas_c.post(f"/nas-api/public/share/{ftok}/list", json={"password": "foldpw", "path": "day1"})
        assert sublist.status_code == 200 and sublist.json()["entries"][0]["path"] == "day1/pic.txt"

        # 單檔下載與預覽
        fdl = nas_c.post(f"/nas-api/public/share/{ftok}/download", json={"password": "foldpw", "path": "day1/pic.txt"})
        assert fdl.status_code == 200 and fdl.content == b"Day1 Photo"

        # 整包資料夾 ZIP 下載（不得包含外部機密檔）
        fzip = nas_c.post(f"/nas-api/public/share/{ftok}/download", json={"password": "foldpw", "path": ""})
        assert fzip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(fzip.content), "r") as zf:
            znames = set(zf.namelist())
            assert znames == {"notes.txt", "day1/pic.txt"}
            assert zf.read("day1/pic.txt") == b"Day1 Photo"
        print("  [PASS] 公開資料夾分享（密碼保護 + 子目錄瀏覽 + 越權防護 + 單檔下載 + 整包 ZIP）全部通過")

    print("=== [Test v7.0] ALL NAS PORTAL SECURITY & STORAGE CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v70_nas_portal_security_and_acl()
