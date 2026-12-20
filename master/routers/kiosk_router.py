# ==============================================================================
#  Rack Master v14.1 - iPhone 6 副屏 Kiosk 與越獄節點管理 API (/api/kiosk/* & /kiosk)
# ==============================================================================

import asyncio
import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse


def create_kiosk_router(listener) -> APIRouter:
    router = APIRouter(tags=["IPhoneKiosk"])
    kiosk_html_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "kiosk",
        "kiosk.html",
    )

    @router.get("/kiosk")
    @router.get("/kiosk/")
    def serve_ios12_kiosk_page():
        """提供 100% 相容 iOS 12.5.7 Safari (ES5) 的 4.7 吋全螢幕機櫃副屏"""
        if not os.path.exists(kiosk_html_path):
            raise HTTPException(status_code=404, detail="Kiosk 頁面檔案不存在")
        return FileResponse(
            kiosk_html_path,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @router.get("/api/kiosk/overview")
    async def get_kiosk_overview():
        snap = await listener.get_latest_snapshot()
        return listener.iphone_kiosk.build_kiosk_overview(listener, snap=snap)

    @router.post("/api/kiosk/issue-token")
    def issue_kiosk_long_token(request: Request):
        """簽發 365 天長效副屏 JWT（受既有 token_version 登出全部裝置機制保護）"""
        user = getattr(request.state, "user", None) or {}
        username = str(user.get("sub") or "admin")
        tv = listener.db.get_user_token_version(username) or 1
        token = listener.db.security.issue_jwt(
            username=username,
            role="kiosk",
            ttl_seconds=86400 * 365,
            token_version=tv,
        )
        cfg = listener.iphone_kiosk.get_config(include_secret=False)
        return {
            "status": "ok",
            "token": token,
            "expires_days": 365,
            "kiosk_url": cfg["kiosk_url"],
        }

    @router.post("/api/kiosk/action")
    async def run_kiosk_quick_action(payload: dict):
        act = str((payload or {}).get("action") or "").strip().lower()
        if act == "toggle_ha":
            entity_id = str(payload.get("entity_id") or "").strip()
            if not entity_id or "." not in entity_id:
                raise HTTPException(status_code=400, detail="無效的 Home Assistant entity_id")
            res = await listener.ha.toggle_entity(entity_id, state="toggle")
            return {"status": "ok", "action": act, "entity_id": entity_id, "result": res}
        if act == "toggle_night_mode":
            snap = await listener.get_latest_snapshot()
            currently_on = bool((snap.get("night_mode") or {}).get("active"))
            if currently_on:
                res = await listener.night_mode.wake_all()
            else:
                res = await listener.night_mode.sleep_all()
            return {"status": "ok", "action": act, "night_mode": not currently_on, "result": res}
        if act == "sync_okx":
            if hasattr(listener, "quant") and listener.quant:
                res = await listener.quant.test_okx_demo_connection()
                return {"status": "ok", "action": act, "result": res}
            raise HTTPException(status_code=404, detail="量化模組未啟用")
        raise HTTPException(status_code=400, detail=f"不支援的 Kiosk 指令：{act}")

    @router.get("/api/kiosk/iphone/status")
    async def get_iphone_status(force: bool = False):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.iphone_kiosk.get_full_status, force)

    @router.post("/api/kiosk/iphone/config")
    def save_iphone_config(payload: dict):
        try:
            cfg = listener.iphone_kiosk.save_config(payload or {})
            return {"status": "saved", "config": cfg}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/kiosk/iphone/command")
    async def run_iphone_remote_command(payload: dict):
        action = str((payload or {}).get("action") or "").strip()
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.iphone_kiosk.run_remote_action, action)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"iPhone 遠端執行失敗：{e}")

    @router.post("/api/kiosk/iphone/guard-check")
    async def run_iphone_battery_guard():
        return await listener.iphone_kiosk.evaluate_battery_guard_async(force=True)

    return router
