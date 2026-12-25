# ==============================================================================
#  Rack Master v4.0 - 量化交易、自我學習模型與 90 天歷史回測路由 (APIRouter)
# ==============================================================================

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse
from services.okx_client import LiveTradingLockedError, DangerousApiKeyError


def create_quant_router(listener) -> APIRouter:
    router = APIRouter()

    @router.get("/api/quant/overview")
    def get_quant_overview():
        return listener.quant.get_overview()

    @router.post("/api/quant/settings")
    async def update_quant_settings(payload: dict):
        try:
            return await listener.quant.update_settings(payload or {})
        except LiveTradingLockedError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"更新量化設定失敗: {e}")

    @router.post("/api/quant/test-connection")
    async def test_quant_okx_connection():
        try:
            return await listener.quant.test_okx_demo_connection()
        except DangerousApiKeyError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"OKX 連線測試失敗: {e}")

    @router.post("/api/quant/egress-ip")
    async def detect_quant_egress_ip(payload: dict = None):
        payload = payload or {}
        proxy_override = payload.get("proxy_url") if "proxy_url" in payload else None
        try:
            return await listener.quant.detect_egress_ip(proxy_url_override=proxy_override)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"偵測出口 IP 失敗: {e}")

    @router.post("/api/quant/okx-account/refresh")
    async def refresh_okx_account_activity(hours: int = Query(24, ge=1, le=72)):
        try:
            data = await listener.quant.sync_okx_account_activity(hours=hours)
            if data is None:
                raise HTTPException(status_code=400, detail="尚未設定 OKX API 憑證")
            return {"status": "ok", "okx_account": data}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"刷新 OKX 帳戶明細失敗: {e}")

    @router.post("/api/quant/tick")
    async def trigger_quant_tick():
        try:
            res = await listener.quant.run_tick()
            return {"status": "ok", "tick": res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"量化行情輪詢失敗: {e}")

    @router.post("/api/quant/manual-order")
    async def place_quant_manual_order(payload: dict):
        inst_id = (payload or {}).get("inst_id", "BTC-USDT")
        side = (payload or {}).get("side", "buy")
        notional = float((payload or {}).get("notional_usdt", 200.0))
        try:
            res = await listener.quant.place_manual_test_order(inst_id, side, notional)
            return {"status": res.get("status"), "order": res, "overview": listener.quant.get_overview()}
        except (LiveTradingLockedError, DangerousApiKeyError) as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"模擬測試委託失敗: {e}")

    @router.post("/api/quant/kill-switch")
    async def trigger_quant_kill_switch(payload: dict = None):
        payload = payload or {}
        close_pos = bool(payload.get("close_positions", True))
        reason = str(payload.get("reason") or "管理員觸發緊急急停")
        res = await listener.quant.trigger_emergency_kill_switch(close_positions=close_pos, reason=reason)
        return {"status": "kill_switch_active", "result": res, "overview": listener.quant.get_overview()}

    @router.post("/api/quant/reset-kill-switch")
    async def reset_quant_kill_switch():
        res = await listener.quant.reset_kill_switch()
        return {"status": "reset", "result": res, "overview": listener.quant.get_overview()}

    @router.post("/api/quant/reset-paper")
    async def reset_quant_paper(payload: dict = None):
        cap = float((payload or {}).get("initial_capital_usdt", 10000.0))
        res = await listener.quant.reset_paper_account(initial_capital_usdt=cap)
        return {"status": "reset", "result": res, "overview": listener.quant.get_overview()}

    @router.post("/api/quant/train")
    async def trigger_quant_training(payload: dict = None):
        payload = payload or {}
        bars = int(payload.get("lookback_bars", 400))
        node_id = str(payload.get("node_id", "jetson_agx"))
        auto_wake = payload.get("auto_wake")
        sleep_after = payload.get("sleep_after")
        return await listener.quant.trigger_xavier_training(
            lookback_bars=bars,
            node_id=node_id,
            auto_wake=auto_wake,
            sleep_after=sleep_after,
            triggered_by="manual",
        )

    @router.post("/api/quant/backtest")
    async def run_quant_backtest(payload: dict = None):
        payload = payload or {}
        try:
            return await listener.quant.run_historical_backtest(
                inst_id=payload.get("inst_id", "BTC-USDT"),
                days=int(payload.get("days", 90)),
                stop_loss_pct=float(payload.get("stop_loss_pct", 0.03)),
                take_profit_pct=float(payload.get("take_profit_pct", 0.08)),
                position_pct=float(payload.get("position_pct", 0.25)),
                initial_capital=float(payload.get("initial_capital", 10000.0)),
                mock_candles=payload.get("mock_candles"),
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"歷史回測失敗: {e}")

    @router.post("/api/quant/schedules")
    async def update_quant_schedules(payload: dict):
        try:
            ov = await listener.quant.update_settings(payload or {})
            return {"status": "saved", "schedules": ov.get("schedules"), "overview": ov}
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"儲存量化排程失敗: {e}")

    @router.post("/api/quant/digest/generate")
    async def generate_quant_daily_digest(payload: dict = None):
        payload = payload or {}
        push_alert = bool(payload.get("push_alert", True))
        model_override = payload.get("model")
        try:
            digest = await listener.quant.generate_daily_digest(push_alert=push_alert, model_override=model_override)
            return {"status": "ok", "digest": digest, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"生成量化覆盤日報失敗: {e}")

    @router.get("/api/quant/digests")
    def list_quant_daily_digests(limit: int = Query(10)):
        return {"digests": listener.quant.list_daily_digests(limit=limit)}

    @router.get("/api/quant/arbitrage/overview")
    def get_quant_arbitrage_overview(capital_usdt: float = Query(0.0)):
        return listener.quant.get_arbitrage_and_grid_overview(capital_usdt=capital_usdt)

    @router.get("/api/quant/export.csv")
    def export_quant_orders_csv():
        csv_text = listener.quant.export_orders_csv()
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=rack-quant-orders.csv"},
        )

    @router.post("/api/quant/models/register")
    def register_quant_challenger(payload: dict):
        try:
            artifact = payload.get("artifact") or {}
            metrics = payload.get("backtest_metrics") or {}
            sha = payload.get("sha256", "")
            node = payload.get("trained_on_node", "jetson_agx")
            return listener.quant.register_challenger_model(
                artifact, metrics, trained_on_node=node, expected_sha256=sha
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/quant/models/promote")
    def promote_quant_challenger(payload: dict = None):
        force = bool((payload or {}).get("force", False))
        try:
            res = listener.quant.promote_challenger(force=force)
            return {**res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/quant/models/rollback")
    def rollback_quant_model(payload: dict = None):
        tid = (payload or {}).get("model_id")
        try:
            res = listener.quant.rollback_model(target_model_id=tid)
            return {**res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
