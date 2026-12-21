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

    # ==========================================================================
    #  iOS 12 機櫃音樂點歌台 (YouTube / YouTube Music -> M4A 206 Range 串流)
    # ==========================================================================
    @router.post("/api/kiosk/music/search")
    async def search_kiosk_music(payload: dict):
        q = str((payload or {}).get("query") or "")
        limit = int((payload or {}).get("limit") or 8)
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.search_or_resolve, q, limit)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.post("/api/kiosk/music/prepare")
    async def prepare_kiosk_music(payload: dict):
        vid = str((payload or {}).get("video_id") or "")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.prepare_audio, vid)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.get("/api/kiosk/music/stream/{video_id}")
    def stream_kiosk_music(video_id: str):
        try:
            fpath = listener.kiosk_music.get_stream_file(video_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="音訊檔案尚未快取")
        return FileResponse(
            fpath,
            media_type="audio/mp4",
            headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"},
        )

    @router.get("/api/kiosk/music/favorites")
    def list_kiosk_music_favorites():
        return {"favorites": listener.kiosk_music.list_favorites()}

    @router.post("/api/kiosk/music/favorites")
    def add_kiosk_music_favorite(payload: dict):
        try:
            return {"favorites": listener.kiosk_music.add_favorite(payload or {})}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/kiosk/music/favorites/{video_id}")
    def delete_kiosk_music_favorite(video_id: str):
        try:
            return {"favorites": listener.kiosk_music.remove_favorite(video_id)}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # --- Google 帳號 YouTube Music 個人化推薦 ---
    @router.get("/api/kiosk/music/ytm/status")
    def get_ytm_status():
        return listener.kiosk_music.get_ytm_status()

    @router.post("/api/kiosk/music/ytm/auth")
    async def save_ytm_auth(payload: dict):
        raw_input = str((payload or {}).get("raw_input") or "")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.save_ytm_auth, raw_input)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"YouTube Music 帳號驗證失敗：{e}")

    @router.delete("/api/kiosk/music/ytm/auth")
    def clear_ytm_auth():
        return listener.kiosk_music.clear_ytm_auth()

    @router.get("/api/kiosk/music/ytm/home")
    async def get_ytm_home(force: bool = False):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.get_ytm_home, force)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取推薦失敗：{e}")

    @router.get("/api/kiosk/music/ytm/liked")
    async def get_ytm_liked():
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.get_ytm_liked, 40)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取喜歡音樂失敗：{e}")

    @router.get("/api/kiosk/music/ytm/playlists")
    async def get_ytm_playlists():
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.get_ytm_library_playlists, 25)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取個人歌單失敗：{e}")

    @router.get("/api/kiosk/music/ytm/playlist/{playlist_id}")
    async def get_ytm_playlist_tracks(playlist_id: str):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.get_ytm_playlist_tracks, playlist_id, 40)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取歌單曲目失敗：{e}")

    @router.get("/api/kiosk/music/lyrics/{video_id}")
    async def get_kiosk_music_lyrics(video_id: str, title: str = "", artist: str = "", duration: int = 0):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                None, listener.kiosk_music.get_synced_lyrics, video_id, title, artist, duration
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
