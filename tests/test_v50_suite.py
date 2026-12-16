# ==============================================================================
#  Rack Master v5.0 — 全階段演進 (v4.1 / v4.2 / v4.3 / v5.0 + 2.8" ILI9341 方案 D) 驗收測試
# ==============================================================================

import io
import os
import sys
import tempfile
from PIL import Image
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app
from tft_ui.renderer import render_screen, hit_test
from tft_ui.driver_ili9341 import (
    pil_to_rgb565_bytes,
    ALL_LCD_PINS,
    ALL_TOUCH_PINS,
    LCD_SPI_BUS,
    TOUCH_SPI_BUS,
)
from tft_ui.app import RackTouchApp


def test_v50_full_suite():
    print("\n=== [Test v5.0] v4.1 + v4.2 + v4.3 + v5.0 + 2.8\" ILI9341 方案 D 綜合驗收 ===")

    # 1. 檢查零衝突、全分開獨立雙 SPI 腳位與關鍵運維腳本 / CI
    relay_pins = {17, 27, 22}
    lcd_pins = set(ALL_LCD_PINS)
    touch_pins = set(ALL_TOUCH_PINS)
    assert LCD_SPI_BUS != TOUCH_SPI_BUS, "LCD 與 Touch 應使用完全獨立的 SPI 匯流排 (SPI0 vs SPI1)"
    assert lcd_pins.isdisjoint(touch_pins), f"LCD 與 Touch 腳位不可共用: {lcd_pins & touch_pins}"
    assert len(lcd_pins) == len(ALL_LCD_PINS) and len(touch_pins) == len(ALL_TOUCH_PINS)
    tft_pins = lcd_pins | touch_pins
    assert relay_pins.isdisjoint(tft_pins), f"TFT 腳位與繼電器衝突: {relay_pins & tft_pins}"
    for rel in ("scripts/setup-lan-https.sh", "scripts/setup_v42_ai_copilot.py", "scripts/restore-master.sh", "scripts/install-tft-service.sh", ".github/workflows/ci.yml"):
        assert os.path.isfile(os.path.join(REPO_ROOT, rel)), f"缺少關鍵檔案: {rel}"
    print("  [PASS] 2.8\" ILI9341 (SPI0) + XPT2046 (SPI1) 12 支全獨立零共用腳位檢查通過")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        app = create_app(listener)
        client = TestClient(app)

        # 版本 >= 5.x 確認
        ver = client.get("/api/health").json()["version"]
        assert int(ver.split(".")[0]) >= 5, f"unexpected version: {ver}"

        # 建立管理員
        r = client.post("/api/setup/complete", json={"username": "boss", "password": "password123", "rack_name": "v5.0 Rack"})
        assert r.status_code == 200
        tok1 = r.json()["access_token"]
        hdr1 = {"Authorization": f"Bearer {tok1}"}

        # 2. v4.1 加密備份封包 (.rmbkp AES-256-GCM) + 錯密碼攔截 + 正確密碼還原
        bkp = client.post("/api/backups/create", json={"sync_remote": False, "passphrase": "MySecretBackup99"}, headers=hdr1)
        assert bkp.status_code == 200, bkp.text
        fn = bkp.json()["result"]["filename"]
        assert fn.endswith(".rmbkp") and bkp.json()["result"]["encrypted"] is True

        # 錯密碼還原必須被攔截 (400)
        bad_r = client.post(f"/api/backups/restore/{fn}", json={"passphrase": "WrongPassword"}, headers=hdr1)
        assert bad_r.status_code == 400, f"錯誤備份密碼應拒絕: {bad_r.status_code}"
        # 正確密碼還原成功
        good_r = client.post(f"/api/backups/restore/{fn}", json={"passphrase": "MySecretBackup99"}, headers=hdr1)
        assert good_r.status_code == 200 and good_r.json()["status"] == "restored"

        # v4.1 SQLite SD 卡瘦身清理
        pr = client.post("/api/system/maintenance/prune", json={"telemetry_days": 30}, headers=hdr1)
        assert pr.status_code == 200 and pr.json()["status"] == "ok"

        # v4.1 JWT token_version 即時撤銷 (登出全部裝置 -> 舊 Token 立即 401!)
        lo = client.post("/api/auth/logout-all", headers=hdr1)
        assert lo.status_code == 200
        assert client.get("/api/auth/me", headers=hdr1).status_code == 401, "舊 JWT 應立即失效！"

        # 重新登入取得新 token_version
        login2 = client.post("/api/auth/login", json={"username": "boss", "password": "password123"})
        assert login2.status_code == 200
        hdr = {"Authorization": f"Bearer {login2.json()['access_token']}"}
        print("  [PASS] v4.1 AES-256-GCM 加密備份 (.rmbkp)、JWT 即時撤銷與 SD 卡瘦身通過")

        # 3. v4.2 統一晨間綜合簡報
        mb = client.post("/api/system/morning-briefing", headers=hdr)
        assert mb.status_code == 200 and "Rack Master 每日綜合晨報" in mb.json()["summary_text"]
        print("  [PASS] v4.2 統一晨間綜合簡報 API 通過")

        # 4. v4.3 區網陌生裝置偵測 & UPS NUT 監控
        lan_scan = listener.lan_scanner.scan(mock_neighbors=[
            {"ip": "192.168.50.250", "mac": "AA:BB:CC:11:22:33", "state": "REACHABLE"},
        ])
        assert lan_scan["unknown_count"] == 1
        tr = client.post("/api/lan/trust", json={"mac": "AA:BB:CC:11:22:33", "label": "我的 iPhone", "trusted": True}, headers=hdr)
        assert tr.status_code == 200 and tr.json()["trusted"] is True
        lan_after = listener.lan_scanner.scan(mock_neighbors=[
            {"ip": "192.168.50.250", "mac": "AA:BB:CC:11:22:33", "state": "REACHABLE"},
        ])
        assert lan_after["unknown_count"] == 0

        ups_sim = listener.ups.get_status(mock_raw="ups.status: OB DISCHRG\nbattery.charge: 20\nbattery.runtime: 240\nups.load: 38\ninput.voltage: 0\n")
        assert ups_sim["connected"] is True and ups_sim["on_battery"] is True and ups_sim["should_trigger_shutdown"] is True
        dry = client.post("/api/ups/test-sequence", headers=hdr)
        assert dry.status_code == 200 and len(dry.json()["steps"]) == 5
        print("  [PASS] v4.3 區網陌生裝置信任名單與 UPS 低電量關機觸發邏輯通過")

        # 5. v5.0 NAS 沙盒檔案總管（含目錄穿越阻擋）
        mk = client.post("/api/nas/files/mkdir", json={"path": "docs"}, headers=hdr)
        assert mk.status_code == 200
        up = client.post("/api/nas/files/upload?path=docs/hello.txt", content=b"Rack Master v5", headers=hdr)
        assert up.status_code == 200
        dl = client.get("/api/nas/files/download?path=docs/hello.txt", headers=hdr)
        assert dl.status_code == 200 and dl.content == b"Rack Master v5"
        # 目錄穿越必須被 400 阻擋
        assert client.get("/api/nas/files?path=../../etc", headers=hdr).status_code == 400
        assert client.delete("/api/nas/files?path=docs/hello.txt", headers=hdr).status_code == 200
        print("  [PASS] v5.0 安全沙盒 NAS 檔案瀏覽/上傳/下載與目錄穿越防護通過")

        # 6. 2.8" ILI9341 (320×240) 方案 D 雙態渲染 + RGB565 轉換 + 觸控熱區與二次確認測試
        for scr in ("standby", "overview", "nodes", "quant", "quick"):
            png_r = client.get(f"/api/tft/preview.png?screen={scr}", headers=hdr)
            assert png_r.status_code == 200 and png_r.headers["content-type"] == "image/png"
            im = Image.open(io.BytesIO(png_r.content))
            assert im.size == (320, 240), f"預期 320x240 實際 {im.size}"
            raw565 = pil_to_rgb565_bytes(im)
            assert len(raw565) == 320 * 240 * 2

        # 驗證方案 D 觸控狀態機：standby -> 輕觸進 overview -> 切 quick -> 點危險鍵進 confirm -> 取消回 quick
        tapp = RackTouchApp(pin_code="")
        assert tapp.screen == "standby"
        assert tapp.handle_touch(160, 120) == "wake_menu" and tapp.screen == "overview"
        assert tapp.handle_touch(280, 220) == "tab_quick" and tapp.screen == "quick"
        assert tapp.handle_touch(260, 70) == "act_kill_switch" and tapp.screen == "confirm"
        assert tapp.handle_touch(80, 190) == "confirm_cancel" and tapp.screen == "quick"
        print("  [PASS] 2.8\" ILI9341 (320×240) 方案 D 全 5 畫面渲染、RGB565 與防誤觸狀態機通過")

    print("=== [Test v5.0] ALL v4.1~v5.0 + 2.8\" TFT CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v50_full_suite()
