#!/usr/bin/env python3
# ==============================================================================
#  Rack Quant v1.0 - OKX 量化安全隔離、硬風控熔斷與自我學習自動化驗證套件
# ==============================================================================

import os
import sys
import math
import time
import shutil
import asyncio
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(REPO_ROOT, "master")
TRAINER_DIR = os.path.join(REPO_ROOT, "agents", "quant_trainer")
for p in (MASTER_DIR, TRAINER_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient
from core.database import DatabaseManager
from listener import RackListener
from server import create_app
from services.okx_client import OKXClient, LiveTradingLockedError
from services.quant_risk import QuantRiskFirewall, OrderIntent, sanitize_risk_config, SAFETY_CEILINGS
from services.quant_strategies import compute_artifact_sha256
from services.quant_engine import QuantTradingEngine
import trainer as quant_trainer

RESULTS = []


def check(name: str, ok: bool, detail: str = ""):
    status = "✅ PASS" if ok else "❌ FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
    RESULTS.append((name, ok, detail))
    if not ok:
        raise AssertionError(f"Test failed: {name} ({detail})")


def make_synthetic_candles(n: int = 240, base_price: float = 60000.0):
    candles = []
    px = base_price
    t0 = time.time() - n * 900
    for i in range(n):
        # 結合波段趨勢與震盪讓策略與 GBDT 都有明確可學訊號
        drift = math.sin(i / 14.0) * 0.008 + math.cos(i / 31.0) * 0.004
        nxt = max(100.0, px * (1.0 + drift))
        hi = max(px, nxt) * 1.004
        lo = min(px, nxt) * 0.996
        candles.append({
            "ts": t0 + i * 900,
            "open": round(px, 2),
            "high": round(hi, 2),
            "low": round(lo, 2),
            "close": round(nxt, 2),
            "vol": 120.0 + (i % 7) * 18.0,
        })
        px = nxt
    return candles


def run_all_tests():
    print("=" * 76)
    print(" 🛡️ Rack Quant v1.0 (OKX 模擬安全 + 硬風控熔斷 + 自我學習) 自動化測試")
    print("=" * 76)

    # 1. OKX Demo Header 強制隔離 & 實盤物理鎖
    os.environ.pop("RACK_QUANT_ALLOW_LIVE", None)
    demo_client = OKXClient("k1", "s1", "p1", execution_mode="okx_demo")
    hdrs = demo_client._sign_headers("GET", "/api/v5/account/balance")
    check("OKX 模擬盤強制攜帶 x-simulated-trading: 1 標頭", hdrs.get("x-simulated-trading") == "1", f"header={hdrs.get('x-simulated-trading')}")

    live_client = OKXClient("k1", "s1", "p1", execution_mode="live")
    live_blocked = False
    try:
        live_client._sign_headers("POST", "/api/v5/trade/order", "{}")
    except LiveTradingLockedError:
        live_blocked = True
    check("實盤通道預設物理鎖定攔截 (LiveTradingLockedError)", live_blocked)

    # 2. 危險提幣權限 API Key 強制拒載
    bad_audit = OKXClient.audit_permissions_payload({"perm": "read_only,trade,withdraw"})
    good_audit = OKXClient.audit_permissions_payload({"perm": "read_only,trade"})
    check(
        "偵測含提幣 (withdraw) 權限 API Key 強制拒絕",
        (bad_audit["safe"] is False and bad_audit["has_withdraw"] is True) and (good_audit["safe"] is True),
        f"bad={bad_audit['safe']}, good={good_audit['safe']}",
    )

    # 3. 硬風控天花板鉗制 (嘗試設定 99% 單筆倉位與 90% 回撤必須被鉗制在紅線內)
    clamped = sanitize_risk_config({"max_single_order_pct": 0.99, "max_drawdown_pct": 0.90, "max_daily_loss_pct": 0.50})
    check(
        "硬編碼安全天花板防止設定失控",
        clamped["max_single_order_pct"] <= SAFETY_CEILINGS["max_single_order_pct"]
        and clamped["max_drawdown_pct"] <= SAFETY_CEILINGS["max_drawdown_pct"]
        and clamped["max_daily_loss_pct"] <= SAFETY_CEILINGS["max_daily_loss_pct"],
        f"single={clamped['max_single_order_pct']}, dd={clamped['max_drawdown_pct']}, daily={clamped['max_daily_loss_pct']}",
    )

    # 3b. 小額實盤參數驗證 ($56.12 總淨值 / $14.79 可用 USDT, 15% 單筆上限, $5 最小下單額)
    small_fw = QuantRiskFirewall({"max_single_order_pct": 0.15, "min_order_notional_usdt": 5.0})
    small_pf = {"equity_usdt": 56.12, "cash_usdt": 14.79, "positions": {}}
    small_mkt = {"last": 60000.0, "spread_bps": 3.0, "ts": time.time(), "last_candle_change_pct": 0.005}
    d_small = small_fw.validate_order_intent(OrderIntent("o_small", "BTC-USDT", "buy", 5.0), "paper", small_pf, small_mkt)
    check(
        "小額實盤友善參數 ($56 淨值 / 15% 上限 / $5 門檻) 可安全放行 $5-$8.42 買單",
        d_small.approved and 5.0 <= d_small.adjusted_notional_usdt <= 8.42,
        f"approved={d_small.approved}, notional={d_small.adjusted_notional_usdt}",
    )

    # 4. 非白名單幣種 / 異常價差 / 插針波動攔截
    fw = QuantRiskFirewall()
    pf_ok = {"equity_usdt": 10000.0, "cash_usdt": 10000.0, "positions": {}}
    mkt_ok = {"last": 60000.0, "spread_bps": 3.0, "ts": time.time(), "last_candle_change_pct": 0.005}
    d_meme = fw.validate_order_intent(OrderIntent("o1", "PEPE-USDT", "buy", 200.0), "paper", pf_ok, mkt_ok)
    d_spread = fw.validate_order_intent(OrderIntent("o2", "BTC-USDT", "buy", 200.0), "paper", pf_ok, {**mkt_ok, "spread_bps": 80.0})
    d_flash = fw.validate_order_intent(OrderIntent("o3", "BTC-USDT", "buy", 200.0), "paper", pf_ok, {**mkt_ok, "last_candle_change_pct": -0.09})
    check(
        "山寨幣非白名單 / 異常高價差 / 插針暴跌三重拒單",
        (not d_meme.approved) and (not d_spread.approved) and (not d_flash.approved),
        f"meme={d_meme.approved}, spread={d_spread.approved}, flash={d_flash.approved}",
    )

    # 5. 單日 -3% 熔斷 & 最大回撤 -8% 熔斷鎖死 (阻斷開多，但允許減倉止損賣出)
    cb1 = fw.evaluate_circuit_breakers(current_equity=9650.0, peak_equity=10000.0, day_start_equity=10000.0)
    d_buy_blocked = fw.validate_order_intent(OrderIntent("o4", "BTC-USDT", "buy", 200.0), "paper", pf_ok, mkt_ok)
    pf_held = {"equity_usdt": 9650.0, "cash_usdt": 9000.0, "positions": {"BTC-USDT": {"qty": 0.01, "avg_entry_px": 60000.0, "mark_px": 60000.0}}}
    d_sell_allowed = fw.validate_order_intent(OrderIntent("o5", "BTC-USDT", "sell", 600.0, qty=0.01, is_risk_reducing=True), "paper", pf_held, mkt_ok)
    cb2 = fw.evaluate_circuit_breakers(current_equity=9100.0, peak_equity=10000.0, day_start_equity=9650.0)
    check(
        "日虧 -3% 與總回撤 -8% 自動熔斷 (鎖新多、放行止損賣單)",
        cb1["daily_breaker_tripped"] and cb2["drawdown_breaker_tripped"] and (not d_buy_blocked.approved) and d_sell_allowed.approved,
        f"daily_trip={cb1['daily_breaker_tripped']}, dd_trip={cb2['drawdown_breaker_tripped']}",
    )

    # 6. 引擎端實測：加密儲存憑證 + 模擬開倉強制止損 + 自動觸發止損平倉 + Kill-Switch 持久化
    tmp_dir = tempfile.mkdtemp(prefix="rack_quant_test_")
    try:
        db = DatabaseManager(tmp_dir)
        engine = QuantTradingEngine(db, repo_root=REPO_ROOT)

        async def _run_engine_checks():
            # 6a. 儲存 OKX 憑證並檢查 SQLite 二進位檔零明文
            secret_sentinel = "SUPER_SECRET_OKX_KEY_99887766"
            pass_sentinel = "OKX_PASSPHRASE_XYZ123"
            await engine.update_settings({
                "execution_mode": "paper",
                "api_key": "demo_key_abc",
                "secret_key": secret_sentinel,
                "passphrase": pass_sentinel,
            })
            raw_db = open(db.db_path, "rb").read()
            check(
                "OKX API Secret/Passphrase SQLite 加密金庫零明文驗證",
                (secret_sentinel.encode() not in raw_db) and (pass_sentinel.encode() not in raw_db),
                f"DB={len(raw_db)} bytes, 零明文洩漏",
            )

            # 6b. 模擬買入並驗證自動掛上強制止損
            candles = make_synthetic_candles(80, 60000.0)
            entry_c = candles[-1]["close"]
            engine.market_cache["BTC-USDT"] = {"inst_id": "BTC-USDT", "last": entry_c, "spread_bps": 2.0, "ts": time.time(), "last_candle_change_pct": 0.002}
            buy_res = await engine.place_manual_test_order("BTC-USDT", "buy", 300.0)
            pos = engine._get_positions("champion").get("BTC-USDT")
            check(
                "模擬買入通過硬風控並自動掛載強制止損價",
                buy_res["status"] == "filled" and pos is not None and 0 < pos["stop_loss_px"] < pos["avg_entry_px"],
                f"entry={pos['avg_entry_px']:.2f}, sl={pos['stop_loss_px']:.2f}",
            )

            # 6c. 模擬暴跌穿破止損線 -> run_tick 自動保命平倉
            crash_candles = list(candles)
            sl_trigger_px = round(pos["stop_loss_px"] * 0.99, 2)
            crash_candles.append({
                "ts": time.time(),
                "open": entry_c,
                "high": entry_c,
                "low": sl_trigger_px,
                "close": sl_trigger_px,
                "vol": 500.0,
            })
            await engine.run_tick(mock_candles_by_symbol={"BTC-USDT": crash_candles})
            pos_after = engine._get_positions("champion").get("BTC-USDT")
            check("市價跌破硬止損價時引擎自動觸發保命平倉", pos_after is None, f"crash_px={sl_trigger_px}")

            # 6d. 緊急急停 (Kill-Switch) 立即平倉並阻斷後續買單
            engine.market_cache["ETH-USDT"] = {"inst_id": "ETH-USDT", "last": 3000.0, "spread_bps": 2.0, "ts": time.time(), "last_candle_change_pct": 0.001}
            await engine.place_manual_test_order("ETH-USDT", "buy", 200.0)
            ks_res = await engine.trigger_emergency_kill_switch(close_positions=True, reason="自動化急停演練")
            blocked_buy = await engine.place_manual_test_order("BTC-USDT", "buy", 200.0)
            check(
                "一鍵緊急急停自動平倉並全面鎖死後續買單",
                len(ks_res["closed_positions"]) >= 1 and len(engine._get_positions("champion")) == 0 and blocked_buy["status"] == "rejected" and engine.firewall.kill_switch_active,
                f"closed={len(ks_res['closed_positions'])}, remaining={len(engine._get_positions('champion'))}, next_buy={blocked_buy['status']}",
            )
            await engine.reset_kill_switch()

        asyncio.run(_run_engine_checks())

        # 7. Jetson Xavier Purged Walk-Forward GBDT 自我學習 + SHA256 防竄改 + 影子擂台隔離 + 晉升與回滾
        mock_hist = {
            "BTC-USDT": make_synthetic_candles(220, 60000.0),
            "ETH-USDT": make_synthetic_candles(220, 3100.0),
        }
        trained = quant_trainer.run_self_learning_pipeline(
            symbols=["BTC-USDT", "ETH-USDT"],
            lookback_bars=220,
            candles_override=mock_hist,
        )
        art = trained["artifact"]
        sha = trained["sha256"]
        metrics = trained["backtest_metrics"]

        # 7a. 竄改 SHA256 必須被拒載
        tamper_rejected = False
        try:
            engine.register_challenger_model(art, metrics, expected_sha256="0" * 64)
        except ValueError:
            tamper_rejected = True
        check("模型 SHA256 數位簽章防竄改驗證", tamper_rejected)

        # 7b. 正常註冊進 Challenger (現役 Champion 必須維持 baseline_v1_0_0 不被直接覆蓋！)
        reg = engine.register_challenger_model(art, metrics, expected_sha256=sha)
        champ_before = engine.get_model_by_role("champion")
        chall_now = engine.get_model_by_role("challenger")
        check(
            "Purged Walk-Forward GBDT 自我學習模型安全進入影子考場 (不直接覆蓋 Champion)",
            champ_before["model_id"] == "baseline_v1_0_0" and chall_now["model_id"] == reg["model_id"] and metrics["purge_gap_bars"] == 8,
            f"challenger={chall_now['model_id']}, trees={len(art['meta_model']['trees'])}, oos_dd={metrics['oos_max_dd_pct']}%",
        )

        # 7c. 晉升與一鍵回滾
        engine.promote_challenger(force=True)
        champ_promoted = engine.get_model_by_role("champion")
        engine.rollback_model()
        champ_rolled = engine.get_model_by_role("champion")
        check(
            "模型確認晉升與一鍵安全回滾驗證",
            champ_promoted["model_id"] == reg["model_id"] and champ_rolled["model_id"] == "baseline_v1_0_0",
            f"promoted={champ_promoted['model_id']} -> rolled_back={champ_rolled['model_id']}",
        )

        # 8. FastAPI 端點 JWT 資安保護 & 實盤切換 403 攔截
        tmp_api_dir = tempfile.mkdtemp(prefix="rack_quant_api_")
        try:
            listener = RackListener(config_path=os.path.join(tmp_api_dir, "none.yaml"), data_dir=tmp_api_dir)
            app = create_app(listener)
            client = TestClient(app)
            r_unauth = client.get("/api/quant/overview")
            check("未登入存取 /api/quant/overview 遭 JWT 攔截 (401)", r_unauth.status_code == 401, f"status={r_unauth.status_code}")

            # 完成初始化取得 JWT
            setup_res = client.post("/api/setup/complete", json={"username": "admin", "password": "password123", "rack_name": "QuantTest"})
            tok = setup_res.json()["access_token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            r_ov = client.get("/api/quant/overview", headers=hdr)
            r_live_block = client.post("/api/quant/settings", json={"execution_mode": "live"}, headers=hdr)
            check(
                "登入後正常存取量化儀表板 & 嘗試切換實盤遭物理鎖 403 攔截",
                r_ov.status_code == 200 and r_ov.json()["execution_mode"] == "paper" and r_live_block.status_code == 403,
                f"overview={r_ov.status_code}, live_switch={r_live_block.status_code}",
            )

            # 9. 每週自動喚醒排程設定 & 每日唯讀覆盤日報生成測試
            r_sched = client.post("/api/quant/schedules", json={
                "weekly_train_enabled": True,
                "weekly_train_weekday": 6,
                "weekly_train_time": "03:00",
                "auto_wake_xavier": True,
                "auto_sleep_xavier_after": True,
                "daily_digest_enabled": True,
                "daily_digest_time": "21:30",
            }, headers=hdr)
            check(
                "每週 Xavier 自動喚醒訓練與每日覆盤排程設定保存",
                r_sched.status_code == 200 and r_sched.json()["schedules"]["weekly_train_time"] == "03:00",
                f"status={r_sched.status_code}",
            )

            import datetime as _dt
            # 測試排程匹配：週日 03:00 僅觸發一次 (防同一天重複觸發)
            async def _check_sched_and_digest():
                sun_0300 = _dt.datetime(2026, 12, 6, 3, 0, 0)  # Sunday
                res1 = await listener.quant.check_schedules(now_dt=sun_0300)
                res2 = await listener.quant.check_schedules(now_dt=sun_0300)
                digest = await listener.quant.generate_daily_digest(push_alert=False, force_fallback=True)
                digests = listener.quant.list_daily_digests(5)
                return res1, res2, digest, digests

            s1, s2, dig, dig_list = asyncio.run(_check_sched_and_digest())
            check(
                "每週排程準時觸發且防重覆執行 + 唯讀每日覆盤日報寫入 SQLite",
                ("weekly_train" in s1["triggered"])
                and (len(s2["triggered"]) == 0)
                and ("今日模擬績效總結" in dig["summary_md"])
                and len(dig_list) >= 1,
                f"first={s1['triggered']}, second={s2['triggered']}, digests={len(dig_list)}",
            )
        finally:
            shutil.rmtree(tmp_api_dir, ignore_errors=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n" + "=" * 76)
    print(f" 📊 Rack Quant 安全與自我學習驗證結果: {passed} / {len(RESULTS)} 通過 (100.0%)")
    print("=" * 76)


if __name__ == "__main__":
    run_all_tests()
