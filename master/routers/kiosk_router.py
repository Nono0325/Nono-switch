# ==============================================================================
#  Rack Master v14.1 - iPhone 6 副屏 Kiosk 與越獄節點管理 API (/api/kiosk/* & /kiosk)
# ==============================================================================

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

_MEDIA_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kiosk-media")


def create_kiosk_router(listener) -> APIRouter:
    router = APIRouter(tags=["IPhoneKiosk"])
    kiosk_html_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "kiosk",
        "kiosk.html",
    )
    music_html_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "kiosk",
        "music.html",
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

    @router.get("/music")
    @router.get("/music/")
    def serve_ios12_standalone_music_page():
        """提供 iPhone 6 (iOS 12.5.7) 獨立背景播放音樂頁面（Safari 背景連播相容）"""
        if not os.path.exists(music_html_path):
            raise HTTPException(status_code=404, detail="獨立音樂頁面檔案不存在")
        return FileResponse(
            music_html_path,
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
            return await loop.run_in_executor(_MEDIA_EXECUTOR, listener.kiosk_music.prepare_audio, vid)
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

    @router.post("/api/kiosk/music/prepare-video")
    async def prepare_kiosk_music_video(payload: dict):
        vid = str((payload or {}).get("video_id") or "")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(_MEDIA_EXECUTOR, listener.kiosk_music.prepare_video, vid)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @router.get("/api/kiosk/music/video/{video_id}")
    def stream_kiosk_music_video(video_id: str):
        try:
            fpath = listener.kiosk_music.get_video_file(video_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="MV 影片尚未快取")
        return FileResponse(
            fpath,
            media_type="video/mp4",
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

    @router.post("/api/kiosk/music/ytm/oauth/start")
    async def start_ytm_oauth(payload: dict):
        p = payload or {}
        cid = str(p.get("client_id") or "")
        csec = str(p.get("client_secret") or "")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.start_ytm_oauth_login, cid, csec)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Google OAuth 啟動失敗：{e}")

    @router.post("/api/kiosk/music/ytm/oauth/poll")
    async def poll_ytm_oauth(payload: dict):
        sid = str((payload or {}).get("session_id") or "")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.kiosk_music.poll_ytm_oauth_login, sid)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Google OAuth 驗證失敗：{e}")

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

    # ==========================================================================
    #  Google Nest Mini / 智慧音箱遙控與 Wi-Fi 一鍵投放 (+ AirConnect 狀態)
    # ==========================================================================
    @router.get("/api/kiosk/speakers")
    async def list_kiosk_speakers():
        import shutil, subprocess
        speakers = await listener.ha.list_media_players()
        airconnect_active = False
        if shutil.which("systemctl"):
            try:
                r = subprocess.run(["systemctl", "is-active", "aircast.service"], capture_output=True, text=True, timeout=2)
                airconnect_active = (r.returncode == 0 and r.stdout.strip() == "active")
            except Exception:
                pass
        return {"speakers": speakers, "airconnect_active": airconnect_active}

    @router.post("/api/kiosk/speakers/control")
    async def control_kiosk_speaker(payload: dict):
        from core.net_env import detect_local_ip
        p = payload or {}
        entity_id = str(p.get("entity_id") or "").strip()
        action = str(p.get("action") or "").strip().lower()
        if not entity_id.startswith("media_player."):
            raise HTTPException(status_code=400, detail="無效的音箱實體 ID (需為 media_player.*)")

        try:
            if action == "play_pause":
                return await listener.ha.call_service("media_player", "media_play_pause", {"entity_id": entity_id})
            if action == "stop":
                return await listener.ha.call_service("media_player", "media_stop", {"entity_id": entity_id})
            if action == "volume_set":
                pct = max(0, min(100, int(p.get("volume_pct", 40))))
                return await listener.ha.call_service(
                    "media_player", "volume_set", {"entity_id": entity_id, "volume_level": round(pct / 100.0, 2)}
                )
            if action in ("volume_up", "volume_down"):
                cur_list = await listener.ha.list_media_players()
                cur_sp = next((s for s in cur_list if s["entity_id"] == entity_id), None)
                cur_pct = cur_sp["volume_pct"] if (cur_sp and cur_sp.get("volume_pct") is not None) else 40
                nxt = max(0, min(100, cur_pct + (8 if action == "volume_up" else -8)))
                res = await listener.ha.call_service(
                    "media_player", "volume_set", {"entity_id": entity_id, "volume_level": round(nxt / 100.0, 2)}
                )
                return {**res, "volume_pct": nxt}
            if action == "mute_toggle":
                cur_list = await listener.ha.list_media_players()
                cur_sp = next((s for s in cur_list if s["entity_id"] == entity_id), None)
                nxt_mute = not bool(cur_sp.get("is_muted")) if cur_sp else True
                return await listener.ha.call_service(
                    "media_player", "volume_mute", {"entity_id": entity_id, "is_volume_muted": nxt_mute}
                )
            if action == "cast_track":
                vid = str(p.get("video_id") or "").strip()
                loop = asyncio.get_running_loop()
                prep = await loop.run_in_executor(_MEDIA_EXECUTOR, listener.kiosk_music.prepare_audio, vid)
                local_ip = detect_local_ip()
                port = int(os.environ.get("RACKMASTER_PORT", "8080"))
                media_url = f"http://{local_ip}:{port}{prep['stream_url']}"
                meta = {
                    "metadataType": 3,
                    "title": str(p.get("title") or vid)[:80],
                    "artist": str(p.get("artist") or "YouTube Music")[:48],
                }
                if p.get("thumb"):
                    meta["images"] = [{"url": str(p["thumb"])}]
                res = await listener.ha.call_service(
                    "media_player",
                    "play_media",
                    {
                        "entity_id": entity_id,
                        "media_content_id": media_url,
                        "media_content_type": "audio/mp4",
                        "extra": {"metadata": meta},
                    },
                )
                return {**res, "video_id": vid, "media_url": media_url}
            raise HTTPException(status_code=400, detail=f"不支援的音箱操作：{action}")
        except HTTPException:
            raise
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"音箱控制失敗：{e}")

    @router.post("/api/kiosk/speakers/announce")
    async def announce_kiosk_speaker(payload: dict):
        """透過 Home Assistant TTS 向 Google Nest Mini 播報繁體中文語音訊息"""
        p = payload or {}
        message = str(p.get("message") or "").strip()[:240]
        if not message:
            raise HTTPException(status_code=400, detail="請輸入要播報的語音訊息")
        entity_id = str(p.get("entity_id") or "").strip()
        if not entity_id:
            players = await listener.ha.list_media_players()
            if not players:
                raise HTTPException(status_code=404, detail="找不到可用的智慧音箱實體")
            entity_id = players[0]["entity_id"]
        if not entity_id.startswith("media_player."):
            raise HTTPException(status_code=400, detail="無效的音箱實體 ID")

        last_err = ""
        for svc_domain, svc_name, svc_data in (
            ("tts", "google_translate_say", {"entity_id": entity_id, "message": message, "language": "zh-TW"}),
            ("tts", "cloud_say", {"entity_id": entity_id, "message": message, "language": "zh-TW"}),
            ("tts", "speak", {"entity_id": "tts.google_en_com", "media_player_entity_id": entity_id, "message": message}),
        ):
            try:
                res = await listener.ha.call_service(svc_domain, svc_name, svc_data)
                return {"status": "ok", "entity_id": entity_id, "service": f"{svc_domain}.{svc_name}", "message": message, "result": res}
            except Exception as e:
                last_err = str(e)
        raise HTTPException(status_code=502, detail=f"音箱語音播報失敗（請確認 Home Assistant 已啟用 TTS 服務）：{last_err}")

    return router
