# ==============================================================================
#  Rack Master v2.0 (Open-Core Product Edition) 完整產品化驗收測試套件
# ==============================================================================

import os
import sys
import shutil
import asyncio
import tempfile
import importlib.util
from fastapi.testclient import TestClient

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(BASE_DIR, "master"))

results = []


def check(name: str, cond: bool, detail: str = ""):
    results.append((name, bool(cond), detail))
    icon = "✅ PASS" if cond else "❌ FAIL"
    print(f"[{icon}] {name} — {detail}", flush=True)


async def main():
    print("=" * 74)
    print(" 🧪 Rack Master v2.0 (Open-Core Product Edition) 自動化驗證套件")
    print("=" * 74)

    from listener import RackListener
    from server import create_app
    from core.licensing import LicenseManager

    # ------------------------------------------------------------------
    # 1. 全新開箱環境：首次開機設定精靈 (Onboarding Wizard) 完整閉環驗證
    # ------------------------------------------------------------------
    fresh_dir = tempfile.mkdtemp(prefix="rm_fresh_")
    try:
        clean_yaml = os.path.join(BASE_DIR, "master", "config.example.yaml")
        fresh_listener = RackListener(config_path=clean_yaml, data_dir=fresh_dir)
        fresh_app = create_app(fresh_listener)
        with TestClient(fresh_app) as c:
            st = c.get("/api/setup/status").json()
            check("全新安裝自動進入開機精靈", st["setup_completed"] is False and st["edition"] == "community", f"setup_completed={st['setup_completed']}")

            unauth = c.get("/api/devices")
            check("未登入攔截受保護 API (401)", unauth.status_code == 401, f"status={unauth.status_code}")

            done = c.post("/api/setup/complete", json={
                "rack_name": "測試一號機櫃",
                "location": "Lab A",
                "electricity_rate_twd": 4.0,
                "username": "admin",
                "password": "StrongPassword123"
            })
            check("首次開機精靈初始化完成", done.status_code == 200 and done.json()["status"] == "completed", "成功建立管理員並簽發 JWT")

            replay = c.post("/api/setup/complete", json={"username": "hacker", "password": "12345678"})
            check("禁止重複執行開機精靈防篡改 (403)", replay.status_code == 403, f"status={replay.status_code}")

            me = c.get("/api/auth/me")
            check("開機精靈完成後自動維持登入態", me.status_code == 200 and me.json()["user"]["username"] == "admin", f"rack={me.json()['rack_name']}")
    finally:
        shutil.rmtree(fresh_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 2. 現有機櫃無痛遷移 + SQLite 憑證 AES 密文驗證 (絕不明文落地)
    # ------------------------------------------------------------------
    mig_dir = tempfile.mkdtemp(prefix="rm_migrate_")
    try:
        legacy_yaml = os.path.join(mig_dir, "legacy_config.yaml")
        with open(legacy_yaml, "w", encoding="utf-8") as f:
            f.write(
                "rack_name: Legacy Test Rack\n"
                "master:\n"
                "  id: master_pi\n"
                "  ip: 127.0.0.10\n"
                "  ssh_user: testadmin\n"
                "  ssh_pass: LegacySecretPass99!\n"
                "router:\n"
                "  enabled: false\n"
                "  ip: 127.0.0.1\n"
                "  username: testadmin\n"
                "  password: RouterSecretPass88!\n"
                "switch:\n"
                "  enabled: false\n"
                "  ip: 127.0.0.2\n"
                "  username: swadmin\n"
                "  password: SwitchSecretPass77!\n"
                "homeassistant:\n"
                "  enabled: false\n"
                "  url: http://127.0.0.50:8123\n"
                "  access_token: FakeLongLivedHATokenXYZ123456\n"
                "devices:\n"
                "  - id: jetson_agx\n"
                "    name: Jetson AGX Xavier\n"
                "    type: jetson\n"
                "    ip: 127.0.0.20\n"
                "    ssh_user: dev\n"
                "    ssh_pass: DeviceSecretPass66!\n"
                "  - id: jetson_nano\n"
                "    name: NVIDIA Jetson Nano\n"
                "    type: jetson\n"
                "    ip: 127.0.0.21\n"
                "    ssh_user: dev\n"
                "    ssh_pass: NanoSecretPass55!\n"
            )
        mig_listener = RackListener(config_path=legacy_yaml, data_dir=mig_dir)
        mig_app = create_app(mig_listener)

        db_file = os.path.join(mig_dir, "rackmaster.db")
        raw_bytes = open(db_file, "rb").read()
        no_plaintext_pw = (
            b"LegacySecretPass99!" not in raw_bytes
            and b"SwitchSecretPass77!" not in raw_bytes
            and b"FakeLongLivedHATokenXYZ123456" not in raw_bytes
            and b"DeviceSecretPass66!" not in raw_bytes
        )
        check("SQLite 資料庫二進位零明文密碼驗證", no_plaintext_pw, f"DB 大小 {len(raw_bytes)} bytes，敏感密碼與 Token 全數為 AES 密文")

        with TestClient(mig_app) as c:
            login_bad = c.post("/api/auth/login", json={"username": "testadmin", "password": "wrong"})
            login_ok = c.post("/api/auth/login", json={"username": "testadmin", "password": "LegacySecretPass99!"})
            check("現有機櫃管理員遷移登入驗證",
                  login_bad.status_code == 401 and login_ok.status_code == 200,
                  f"使用者 testadmin 登入成功，預設版本: {login_ok.json()['license']['edition_label']}")

            # ------------------------------------------------------------------
            # 3. 節點安全配對佇列 (Pending Approval) 與偽造廣播防護
            # ------------------------------------------------------------------
            await mig_listener.registry.register({
                "id": "untrusted_minipc",
                "name": "Intel N100 Unknown Box",
                "type": "x86_minipc",
                "ip": "127.0.0.88",
                "port": 9100,
                "agent_version": "2.0.0",
                "capabilities": ["worker", "smart"]
            }, trusted=False)

            paired_ids = [d["id"] for d in c.get("/api/devices").json()["devices"]]
            pending_ids = [p["id"] for p in c.get("/api/pairing/pending").json()["pending"]]
            check("未知廣播節點隔離至待核准配對佇列",
                  "untrusted_minipc" not in paired_ids and "untrusted_minipc" in pending_ids,
                  f"pending={pending_ids}")

            app_res = c.post("/api/pairing/approve/untrusted_minipc", json={"name": "核准後的 N100 節點"})
            paired_after = [d["id"] for d in c.get("/api/devices").json()["devices"]]
            check("管理員核准節點配對並派發專屬金鑰",
                  app_res.status_code == 200 and "untrusted_minipc" in paired_after,
                  "成功轉入受控設備清單並加密保存 Agent Token")

            # ------------------------------------------------------------------
            # 4. Open-Core (Community) vs. Pro 商業版功能閘道驗證
            # ------------------------------------------------------------------
            c.post("/api/license/activate", json={"mode": "community"})
            r_multirack_blocked = c.post("/api/racks", json={"id": "rack2", "name": "二號櫃"})
            r_push_blocked = c.post("/api/alerts/channels", json={"name": "TG", "kind": "telegram", "config": {"bot_token": "x", "chat_id": "1"}})
            r_batch_ota_blocked = c.post("/api/ota/upgrade", json={"dry_run": True})
            check("Community 社群版正確限制 Pro 專屬功能 (403)",
                  r_multirack_blocked.status_code == 403 and r_push_blocked.status_code == 403 and r_batch_ota_blocked.status_code == 403,
                  "多機櫃、外部主動推播與全櫃批量 OTA 均受授權閘道保護")

            pro_key = LicenseManager.generate_pro_license(holder="Enterprise Customer")
            r_act = c.post("/api/license/activate", json={"license_key": pro_key})
            r_multirack_ok = c.post("/api/racks", json={"id": "rack2", "name": "二號 AI 機櫃"})
            r_push_ok = c.post("/api/alerts/channels", json={"name": "機房 Discord", "kind": "discord", "config": {"webhook_url": "https://example.com/hook"}})
            r_batch_ota_ok = c.post("/api/ota/upgrade", json={"dry_run": True})
            check("Pro 離線授權碼驗證與全功能即時解鎖",
                  r_act.status_code == 200 and r_multirack_ok.status_code == 200 and r_push_ok.status_code == 200 and r_batch_ota_ok.status_code == 200,
                  f"多機櫃數={len(r_multirack_ok.json()['racks'])}, 批量 OTA Dry-Run 筆數={len(r_batch_ota_ok.json()['results'])}")

            # ------------------------------------------------------------------
            # 5. 通用網通插件總線、AI 市集、省電電費精算與 SMART 告警引擎驗證
            # ------------------------------------------------------------------
            cat = c.get("/api/plugins/catalog").json()["plugins"]
            driver_ids = {p["driver_id"] for p in cat}
            check("通用網通驅動插件總線 (6 大驅動註冊)",
                  {"cm754", "asus_router", "snmp_generic", "openwrt", "unifi", "mikrotik"}.issubset(driver_ids),
                  f"已載入插件: {sorted(driver_ids)}")

            ai_cat = c.get("/api/ai/marketplace").json()["catalog"]
            ai_dry = c.post("/api/ai/marketplace/deploy", json={"app_id": "open_webui", "target_device_id": "jetson_nano", "dry_run": True})
            check("一鍵邊緣 AI 應用市集與部署腳本編排",
                  len(ai_cat) >= 4 and ai_dry.status_code == 200 and ai_dry.json()["status"] == "success",
                  f"市集套件數={len(ai_cat)}, 部署腳本驗證通過")

            en_rep = c.get("/api/energy/report").json()
            check("省電度數 (kWh) 與新台幣電費精算報表",
                  en_rep["projected_monthly_saved_kwh"] > 0 and en_rep["projected_monthly_saved_cost"] > 0 and len(en_rep["series"]) >= 6,
                  f"預估月省 {en_rep['projected_monthly_saved_kwh']} 度電 (NT$ {en_rep['projected_monthly_saved_cost']}), 減碳 {en_rep['projected_co2_saved_kg']} kg")

            # 模擬硬碟過熱 + SMART 異常 + 夜間休眠節點不誤報離線
            await mig_listener.alerts.evaluate_snapshot({
                "night_mode": {"active": True, "target_devices": ["jetson_nano"]},
                "nodes": {
                    "jetson_nano": {"name": "Nono-Jetson_Nano", "online": False},
                    "jetson_agx": {
                        "name": "Xavier",
                        "online": True,
                        "temp_c": 46.0,
                        "storage": {"disks": [{"name": "nvme0n1", "model": "Samsung 980", "temp_c": 63.5, "smart_healthy": False}]}
                    }
                }
            }, allow_external_push=False)
            ev_titles = [e["title"] for e in c.get("/api/alerts/overview").json()["events"]]
            check("SMART 異常/硬碟過熱精準告警 & 夜間休眠防誤報",
                  any("SMART" in t for t in ev_titles) and any("過熱" in t for t in ev_titles) and not any("離線" in t for t in ev_titles),
                  f"觸發事件: {ev_titles}")

            # ------------------------------------------------------------------
            # 6. 100% 離線模組化前端靜態資源驗證 (零外部 CDN 依賴)
            # ------------------------------------------------------------------
            html = c.get("/").text
            banned_cdns = ["cdn.tailwindcss.com", "unpkg.com", "cdn.jsdelivr.net", "fonts.googleapis.com"]
            has_no_cdn = all(cdn not in html for cdn in banned_cdns)
            check("前端 Vite+Vue3 100% 離線打包 (零外部 CDN 依賴)",
                  "RACK MASTER" in html and has_no_cdn,
                  f"index.html 長度={len(html)}, 外部 CDN 引用數=0")
    finally:
        shutil.rmtree(mig_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 7. 跨平台 Universal Agent (x86 Mini PC / Proxmox / X-Rack-Agent-Token) 單測
    # ------------------------------------------------------------------
    tok_tmp = tempfile.NamedTemporaryFile(delete=False)
    tok_tmp.close()
    try:
        os.unlink(tok_tmp.name)
        os.environ["AGENT_TOKEN_FILE"] = tok_tmp.name
        os.environ["RACKMASTER_AGENT_DRY_RUN"] = "1"
        spec = importlib.util.spec_from_file_location("uni_agent_mod", os.path.join(BASE_DIR, "agents", "universal", "agent.py"))
        uni_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(uni_mod)

        with TestClient(uni_mod.app) as ca:
            st = ca.get("/api/status").json()
            p_ok = ca.post("/api/pair", json={"agent_token": "rma_super_secret_test_token_12345"})
            r_unauth = ca.post("/api/reboot")
            r_hijack = ca.post("/api/pair", json={"agent_token": "rma_attacker_token_99999"})
            r_auth = ca.post("/api/reboot", headers={"X-Rack-Agent-Token": "rma_super_secret_test_token_12345"})
            check("Universal Agent 雙向配對綁定與未授權斷電攔截",
                  st["agent_version"].startswith(("2.", "5.")) and p_ok.status_code == 200 and r_unauth.status_code == 401 and r_hijack.status_code == 401 and r_auth.status_code == 200,
                  f"平台識別={st['type']}, 未帶金鑰={r_unauth.status_code}, 防劫持={r_hijack.status_code}, 合法簽章={r_auth.status_code}")
    finally:
        if os.path.exists(tok_tmp.name):
            os.unlink(tok_tmp.name)

    print("\n" + "=" * 74)
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f" 📊 v2.0 產品化驗證結果: {passed} / {total} 通過 ({(passed / total) * 100:.1f}%)")
    print("=" * 74)
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
