# ==============================================================================
#  Rack Master v5.1 — 彈性電腦算力節點、零離線告警、VBS 修復與 ILI9341 P0+P1+P2 驗收測試
# ==============================================================================

import io
import os
import sys
import asyncio
import tempfile
from PIL import Image
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app
from tft_ui.renderer import render_screen
from tft_ui.driver_ili9341 import ILI9341TouchDriver
from tft_ui.app import RackTouchApp


def test_v51_elastic_compute_and_tft():
    print("\n=== [Test v5.1] 彈性 RTX 算力節點 + VBS 修復 + ILI9341 P0+P1+P2 驗收 ===")

    # 1. 驗證 install-agent.ps1 已根除 UTF-8 BOM .vbs 並採用 Task Scheduler / HKCU Run
    with open(os.path.join(REPO_ROOT, "install-agent.ps1"), "r", encoding="utf-8") as f:
        ps1 = f.read()
    assert "Register-ScheduledTask" in ps1 and "CurrentVersion\\Run" in ps1
    assert "Set-Content -Path $vbsPath" not in ps1, "不可再以 UTF-8 BOM 寫入 .vbs！"
    print("  [PASS] install-agent.ps1 已改為 Task Scheduler + HKCU Run 無 BOM 開機自啟並清除舊 VBS")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        app = create_app(listener)
        client = TestClient(app)

        ver = client.get("/api/health").json()["version"]
        assert int(ver.split(".")[0]) >= 5, f"unexpected version: {ver}"

        r = client.post("/api/setup/complete", json={"username": "boss", "password": "password123", "rack_name": "v5.1 Rack"})
        assert r.status_code == 200
        hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # 2. 註冊彈性個人電腦節點 (ephemeral=True) 並驗證下線絕不觸發告警
        listener.db.upsert_device({
            "id": "pc_rtx4070",
            "name": "Nono RTX 4070 PC",
            "type": "x86_minipc",
            "driver": "agent",
            "ip": "192.168.50.59",
            "port": 9100,
            "mac": "AA:BB:CC:DD:EE:FF",
            "ephemeral": True,
            "compute_pool_enabled": True,
        })
        dev_loaded = listener.db.get_device("pc_rtx4070", include_secrets=False)
        assert dev_loaded["ephemeral"] is True and dev_loaded["suppress_offline_alert"] is True

        # 模擬電腦離線超過 180 秒 -> 不可產生任何 node_offline 告警
        listener.alerts._offline_since["pc_rtx4070"] = 0.0
        snap_off = {
            "nodes": {
                "pc_rtx4070": {
                    "id": "pc_rtx4070",
                    "name": "Nono RTX 4070 PC",
                    "ip": "192.168.50.59",
                    "online": False,
                    "ephemeral": True,
                    "suppress_offline_alert": True,
                }
            },
            "night_mode": {"active": False, "target_devices": []},
        }
        asyncio.run(listener.alerts.evaluate_snapshot(snap_off, allow_external_push=False))
        events = listener.alerts.list_events(limit=20)
        assert not any("pc_rtx4070" in str(e) or "RTX 4070" in str(e.get("title", "")) for e in events), f"彈性電腦節點離線不應觸發告警: {events}"
        print("  [PASS] 彈性電腦節點 (ephemeral=True) 下線零告警驗證通過")

        # 3. 驗證彈性算力池智慧路由：RTX 4070 開啟併入時優先 -> 關閉時自動回退 Xavier
        listener.compute_pool._probe_ollama_tags = lambda url, ttl=4.0: (
            (True, [{"name": "qwen2.5:14b", "size": 9 * 1024**3}, {"name": "qwen2.5:7b", "size": 4.7 * 1024**3}])
            if "192.168.50.59" in url
            else (True, [{"name": "qwen2.5:7b", "size": 4.7 * 1024**3}])
        )
        snap_pc_active = {
            "nodes": {
                "pc_rtx4070": {
                    "id": "pc_rtx4070",
                    "name": "Nono RTX 4070 PC",
                    "ip": "192.168.50.59",
                    "online": True,
                    "ephemeral": True,
                    "gpu": {"name": "NVIDIA GeForce RTX 4070", "util_pct": 8.0, "vram_used_mb": 1200, "vram_total_mb": 12282, "temp_c": 42.0, "power_w": 25.0},
                    "compute_pool": {
                        "ollama_installed": True,
                        "ollama_running": True,
                        "ollama_port": 11434,
                        "compute_pool_enabled": True,
                        "compute_pool_active": True,
                        "yielding": False,
                        "models": [{"name": "qwen2.5:14b", "size_gb": 9.0}, {"name": "qwen2.5:7b", "size_gb": 4.7}],
                    },
                }
            }
        }
        chosen_14b = listener.compute_pool.select_backend("qwen2.5:14b", snapshot=snap_pc_active)
        assert chosen_14b and chosen_14b["id"] == "pc_rtx4070", f"應優先選擇 RTX 4070: {chosen_14b}"

        chosen_7b_active = listener.compute_pool.select_backend("qwen2.5:7b", snapshot=snap_pc_active)
        assert chosen_7b_active and chosen_7b_active["id"] == "pc_rtx4070"

        # 模擬電腦關機或關閉併入 -> 自動回退 Jetson AGX Xavier
        chosen_fallback = listener.compute_pool.select_backend("qwen2.5:7b", snapshot=snap_off)
        assert chosen_fallback and chosen_fallback["id"] == "jetson_agx", f"電腦離線應自動回退 Xavier: {chosen_fallback}"

        # 驗證 /api/compute-pool/overview 與區網免 Token /api/ollama-pool/api/version
        ov_r = client.get("/api/compute-pool/overview", headers=hdr)
        assert ov_r.status_code == 200 and len(ov_r.json()["elastic_pc_nodes"]) == 1
        pool_ver = client.get("/api/ollama-pool/api/version")
        assert pool_ver.status_code == 200 and "rack-pool" in pool_ver.json()["version"]
        print("  [PASS] 彈性算力池智慧路由 (RTX 4070 優先 / 離線無縫回退 Xavier) 通過")

        # 4. 驗證 ILI9341 v5.1 P0+P1+P2 全套 10 畫面渲染、4 風格待機與 4 點觸控校準
        rich_state = {
            "snapshot": snap_pc_active,
            "compute_pool": listener.compute_pool.get_pool_overview(snapshot=snap_pc_active),
            "weather_text": "台北 24°C 晴時多雲",
            "alerts_recent": [{"id": 1, "severity": "warning", "title": "測試告警", "message": "溫度測試", "acknowledged": False}],
        }
        for st_idx in range(4):
            rich_state["standby_style"] = st_idx
            im = render_screen(rich_state, screen="standby")
            assert im.size == (320, 240)
        for scr in ("overview", "nodes", "node_detail", "quant", "quick", "quick2", "settings", "qr", "alert_banner", "calibrate"):
            im = render_screen(rich_state, screen=scr, selected_node_id="pc_rtx4070", cal_step=2)
            assert im.size == (320, 240)

        tapp = RackTouchApp(pin_code="")
        tapp.state = rich_state
        assert tapp.handle_touch(60, 30) == "cycle_standby_style" and tapp.standby_style == 1
        assert tapp.handle_touch(200, 180) == "wake_menu" and tapp.screen == "overview"
        assert tapp.handle_touch(120, 220) == "tab_nodes" and tapp.screen == "nodes"
        assert tapp.handle_touch(120, 50) == "node_row_0" and tapp.screen == "node_detail"
        assert tapp.handle_touch(220, 200) == "tab_nodes" and tapp.screen == "nodes"
        assert tapp.handle_touch(280, 220) == "tab_quick" and tapp.screen == "quick"
        assert tapp.handle_touch(290, 12) == "tab_quick2" and tapp.screen == "quick2"
        assert tapp.handle_touch(160, 150) == "open_qr" and tapp.screen == "qr"
        assert tapp.handle_touch(220, 205) == "tab_quick2" and tapp.screen == "quick2"
        assert tapp.handle_touch(260, 150) == "open_settings" and tapp.screen == "settings"
        assert tapp.handle_touch(80, 60) == "set_theme_toggle" and tapp.theme == "light"
        assert tapp.handle_touch(80, 170) == "start_calibrate" and tapp.screen == "calibrate"

        # 驗證 4 點觸控校準運算
        drv = ILI9341TouchDriver()
        drv.apply_4point_calibration([(3600, 3600), (500, 3600), (500, 500), (3600, 500)])
        assert drv.invert_x is True and drv.invert_y is True
        print("  [PASS] ILI9341 v5.1 P0+P1+P2 全套 10 畫面渲染、待機風格輪播與 4 點校準通過")

    print("=== [Test v5.1] ALL ELASTIC PC COMPUTE & ILI9341 EXPANSION CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v51_elastic_compute_and_tft()
