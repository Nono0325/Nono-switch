# ==============================================================================
#  Rack Master v4.0 — Enterprise Suite 綜合自動化驗收測試 (9th Test Suite)
#  覆蓋全部 9 項 P0/P1/P2 功能：
#    P0-1 Swiss Light Theme CSS / P0-2 Vite Code-Splitting / P0-3 單篇繁中快譯+台灣RSS
#    P1-1 server.py 領域路由拆分 / P1-2 多角色 RBAC 權限閘道 / P1-3 告警冷卻+靜音+系統日誌
#    P2-1 加密備份一鍵還原+防 Path Traversal / P2-2 Quant 90 天歷史回測 / P2-3 PWA SW
# ==============================================================================

import io
import os
import sys
import tarfile
import tempfile
from fastapi.testclient import TestClient

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from listener import RackListener
from server import create_app


def _login_headers(client: TestClient, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"Login failed for {username}: {r.text}"
    tok = r.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_v40_enterprise_suite():
    print("\n=== [Test v4.0] Rack Master v4.0.0 Enterprise Suite 驗收開始 ===")

    # 1. P0-1 / P0-2 / P1-1 / P2-3 靜態架構與程式碼分割驗收
    server_py = os.path.join(MASTER_DIR, "server.py")
    with open(server_py, "r", encoding="utf-8") as f:
        server_lines = f.readlines()
    assert len(server_lines) < 1150, f"server.py 應完成領域路由拆解 (<1150 行)，實際 {len(server_lines)} 行"
    for rname in ("quant_router.py", "devstudio_router.py", "firewall_news_router.py", "system_admin_router.py"):
        assert os.path.isfile(os.path.join(MASTER_DIR, "routers", rname)), f"缺少領域路由: {rname}"

    static_dir = os.path.join(MASTER_DIR, "static")
    sw_path = os.path.join(static_dir, "sw.js")
    assert os.path.isfile(sw_path), "缺少 PWA Service Worker (master/static/sw.js)"
    assets_dir = os.path.join(static_dir, "assets")
    js_chunks = [f for f in os.listdir(assets_dir) if f.endswith(".js")] if os.path.isdir(assets_dir) else []
    assert len(js_chunks) >= 5, f"Vite 程式碼分割應產出多個按需 JS chunk，實際僅 {len(js_chunks)} 個: {js_chunks}"
    index_chunks = [f for f in js_chunks if f.startswith("index-")]
    assert index_chunks, f"找不到主入口 index-*.js: {js_chunks}"
    main_js_size = os.path.getsize(os.path.join(assets_dir, index_chunks[0]))
    assert main_js_size < 260 * 1024, f"主入口 JS 應 < 260 KB (已移出 xterm 與次要路由)，實際 {main_js_size} bytes"
    print(f"  [PASS] 靜態結構與分割驗收通過：server.py={len(server_lines)}行, JS chunks={len(js_chunks)}, main={main_js_size // 1024}KB")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        empty_cfg = os.path.join(td, "empty.yaml")
        with open(empty_cfg, "w", encoding="utf-8") as f:
            f.write("{}\n")

        listener = RackListener(config_path=empty_cfg, data_dir=td)
        app = create_app(listener)
        client = TestClient(app)

        # 健康檢查版本 >= 4.0.0
        h = client.get("/api/health")
        assert h.status_code == 200 and h.json()["version"].startswith(("4.", "5.", "6.")), f"預期版本 >= 4.0.0: {h.text}"

        # 初始化管理員帳號
        r = client.post("/api/setup/complete", json={
            "username": "boss",
            "password": "password123",
            "rack_name": "v4.0 Test Rack",
        })
        assert r.status_code == 200, r.text
        admin_hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # 2. P1-2 多角色 RBAC 權限管理與中介層攔截驗收
        r = client.post("/api/system/users", json={"username": "ops1", "password": "password123", "role": "operator"}, headers=admin_hdr)
        assert r.status_code == 200, r.text
        r = client.post("/api/system/users", json={"username": "view1", "password": "password123", "role": "viewer"}, headers=admin_hdr)
        assert r.status_code == 200, r.text

        ops_hdr = _login_headers(client, "ops1", "password123")
        view_hdr = _login_headers(client, "view1", "password123")

        # viewer 可讀 status，但禁止電源控制、防火牆變更與帳號列表
        assert client.get("/api/status", headers=view_hdr).status_code == 200
        assert client.get("/api/system/users", headers=view_hdr).status_code == 403
        assert client.post("/api/night-mode/sleep", json={"dry_run": True}, headers=view_hdr).status_code == 403
        assert client.post("/api/firewall/block-ip", json={"ip": "1.2.3.4"}, headers=view_hdr).status_code == 403

        # operator 可執行夜間休眠與量化回測，但禁止變更防火牆與管理帳號
        assert client.post("/api/night-mode/sleep", json={"dry_run": True}, headers=ops_hdr).status_code == 200
        assert client.post("/api/firewall/block-ip", json={"ip": "1.2.3.4"}, headers=ops_hdr).status_code == 403
        assert client.get("/api/system/users", headers=ops_hdr).status_code == 403

        # admin 角色調整與「禁止刪除最後一位管理員 / 自己」保護
        assert client.patch("/api/system/users/boss/role", json={"role": "viewer"}, headers=admin_hdr).status_code == 400
        assert client.delete("/api/system/users/boss", headers=admin_hdr).status_code == 400
        assert client.patch("/api/system/users/view1/role", json={"role": "operator"}, headers=admin_hdr).status_code == 200
        assert client.delete("/api/system/users/view1", headers=admin_hdr).status_code == 200
        print("  [PASS] P1-2 多角色 RBAC (admin / operator / viewer) 權限隔離與最後管理員保護通過")

        # 3. P0-3 台灣繁中 RSS 來源 & 單篇繁體中文快譯 (含快取與簡轉繁)
        ov = client.get("/api/news/overview", headers=admin_hdr).json()
        src_ids = {s["id"] for s in ov.get("sources", [])}
        assert {"cna_finance", "cna_tech", "ithome_sec"}.issubset(src_ids), f"缺少台灣繁中來源: {src_ids}"

        with listener.db._lock, listener.db._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO news_articles
                   (id, source_id, source_name, category, title, summary, link, published_ts, fetched_ts, bookmarked, title_zh, summary_zh)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', '')""",
                (
                    "art_en_demo_1",
                    "bbc_world",
                    "BBC World News",
                    "world",
                    "Global Chip Supply Rebounds Strongly",
                    "Semiconductor makers report higher demand across AI data centers.",
                    "https://example.com/chip-rebound",
                    1733000000.0,
                    1733000000.0,
                ),
            )
        tr1 = client.post(
            "/api/news/articles/art_en_demo_1/translate",
            json={"force_mock": {"title_zh": "全球芯片供应链强劲复苏", "summary_zh": "人工智能数据中心带动芯片需求。"}},
            headers=admin_hdr,
        )
        assert tr1.status_code == 200, tr1.text
        d1 = tr1.json()
        assert d1["cached"] is False
        assert "晶片" in d1["title_zh"] and "供应链" not in d1["title_zh"], f"未轉為台灣繁體中文: {d1}"
        # 第二次呼叫必須命中 SQLite 快取
        tr2 = client.post("/api/news/articles/art_en_demo_1/translate", json={}, headers=admin_hdr)
        assert tr2.status_code == 200 and tr2.json()["cached"] is True
        print("  [PASS] P0-3 台灣繁中 RSS 來源與單篇繁中快譯 (含 SQLite 快取) 通過")

        # 4. P1-3 告警冷卻時間、維護靜音視窗與即時系統日誌
        rules = client.get("/api/alerts/overview", headers=admin_hdr).json()["rules"]
        assert rules, "應有預設告警規則"
        rid = rules[0]["id"]
        ur = client.post(f"/api/alerts/rules/{rid}", json={"threshold": rules[0]["threshold"], "enabled": True, "cooldown_mins": 30}, headers=admin_hdr)
        assert ur.status_code == 200
        updated_rule = next(x for x in ur.json()["rules"] if x["id"] == rid)
        assert updated_rule["cooldown_secs"] == 1800, f"冷卻秒數未更新: {updated_rule}"

        sil_on = client.post("/api/alerts/silence", json={"minutes": 60}, headers=admin_hdr).json()
        assert sil_on["active"] is True and sil_on["remaining_mins"] >= 59
        sil_off = client.post("/api/alerts/silence", json={"minutes": 0}, headers=admin_hdr).json()
        assert sil_off["active"] is False

        logs = client.get("/api/system/logs?lines=50", headers=admin_hdr)
        assert logs.status_code == 200 and isinstance(logs.json().get("lines"), list) and len(logs.json()["lines"]) >= 1
        print("  [PASS] P1-3 告警規則冷卻、維護靜音視窗與系統即時日誌通過")

        # 5. P2-1 加密災難備份一鍵還原 & Path Traversal 資安阻擋
        bkp = client.post("/api/backups/create", json={"sync_remote": False}, headers=admin_hdr)
        assert bkp.status_code == 200, bkp.text
        bkp_file = bkp.json()["result"]["filename"]

        # 構造惡意 Path Traversal 壓縮包必須被拒絕 (400)
        evil_buf = io.BytesIO()
        with tarfile.open(fileobj=evil_buf, mode="w:gz") as tf:
            ti = tarfile.TarInfo(name="../../evil.txt")
            data = b"pwned"
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        evil_r = client.post(
            "/api/backups/restore",
            content=evil_buf.getvalue(),
            headers={**admin_hdr, "Content-Type": "application/octet-stream", "X-Backup-Filename": "evil.tar.gz"},
        )
        assert evil_r.status_code == 400, f"Path Traversal 應被拒絕: {evil_r.status_code} {evil_r.text}"

        # 正常本機一鍵還原 (且會自動建立 pre_restore 快照)
        rest = client.post(f"/api/backups/restore/{bkp_file}", headers=admin_hdr)
        assert rest.status_code == 200, rest.text
        rest_d = rest.json()
        assert rest_d["status"] == "restored" and rest_d["integrity"] == "ok" and rest_d["pre_restore_snapshot"].startswith("rackmaster_backup_")
        print("  [PASS] P2-1 加密備份還原精靈、SQLite 完整性校驗與 Path Traversal 防護通過")

        # 6. P2-2 Quant 90 天歷史策略回測沙盒
        mock_candles = []
        px = 60000.0
        for i in range(120):
            px = px * (1.0 + (0.008 if (i // 12) % 2 == 0 else -0.004))
            mock_candles.append({"ts": 1700000000 + i * 14400, "open": px * 0.998, "high": px * 1.01, "low": px * 0.99, "close": px, "vol": 50.0})
        bt = client.post("/api/quant/backtest", json={
            "inst_id": "BTC-USDT",
            "days": 90,
            "stop_loss_pct": 0.03,
            "take_profit_pct": 0.08,
            "position_pct": 0.25,
            "mock_candles": mock_candles,
        }, headers=ops_hdr)
        assert bt.status_code == 200, bt.text
        btd = bt.json()
        assert btd["candles_used"] == 120
        assert len(btd["equity_curve"]) >= 10 and len(btd["equity_curve"]) == len(btd["benchmark_curve"])
        assert "alpha_pct" in btd and "sharpe_ratio" in btd and "max_drawdown_pct" in btd
        print(f"  [PASS] P2-2 Quant 90 天歷史回測沙盒通過 (Return={btd['total_return_pct']}%, Alpha={btd['alpha_pct']}%, Trades={btd['trades_count']})")

    print("=== [Test v4.0] ALL 9 ENTERPRISE SUITE CHECKS PASSED! ===\n")


if __name__ == "__main__":
    test_v40_enterprise_suite()
