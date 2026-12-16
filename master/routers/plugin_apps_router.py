# ==============================================================================
#  Rack Master v11.1 - 原生插件 P1–P4 API 路由 (/api/plugin-apps/*)
# ==============================================================================

import asyncio
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Response, Query


def create_plugin_apps_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/plugin-apps", tags=["PluginApps"])

    # ---------------- P1. 本地語音轉文字 & AI 筆記 ----------------
    @router.get("/voice-notes")
    def list_voice_notes(q: str = Query("")):
        return {"items": listener.plugin_apps.list_voice_notes(query=q)}

    @router.post("/voice-notes")
    async def create_voice_note_text(payload: dict):
        p = payload or {}
        item = await listener.plugin_apps.create_voice_note(
            title=p.get("title", ""),
            transcript=p.get("transcript", ""),
            model_selection=p.get("model", ""),
        )
        return {"status": "created", "item": item}

    @router.post("/voice-notes/upload")
    async def upload_voice_note_audio(
        file: UploadFile = File(...),
        title: str = Form(""),
        transcript: str = Form(""),
        model: str = Form(""),
    ):
        raw = await file.read()
        if len(raw) > 50 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="音檔大小上限為 50 MB")
        item = await listener.plugin_apps.create_voice_note(
            title=title,
            transcript=transcript,
            audio_bytes=raw,
            filename=file.filename or "audio.wav",
            model_selection=model,
        )
        return {"status": "created", "item": item}

    @router.post("/voice-notes/{note_id}/resummarize")
    async def resummarize_voice_note(note_id: str, payload: dict = None):
        p = payload or {}
        try:
            item = await listener.plugin_apps.resummarize_voice_note(
                note_id,
                transcript=p.get("transcript"),
                title=p.get("title"),
                model_selection=p.get("model", ""),
            )
            return {"status": "updated", "item": item}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/voice-notes/{note_id}")
    def delete_voice_note(note_id: str):
        try:
            return listener.plugin_apps.delete_voice_note(note_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---------------- P2. 訂閱、帳單與硬體保固管家 ----------------
    @router.get("/subscriptions")
    def list_subscriptions():
        return listener.plugin_apps.list_subscriptions()

    @router.post("/subscriptions")
    async def create_subscription(payload: dict):
        try:
            return listener.plugin_apps.upsert_subscription(payload or {})
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.put("/subscriptions/{item_id}")
    async def update_subscription(item_id: str, payload: dict):
        try:
            return listener.plugin_apps.upsert_subscription(payload or {}, item_id=item_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/subscriptions/{item_id}")
    def delete_subscription(item_id: str):
        try:
            return listener.plugin_apps.delete_subscription(item_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---------------- P3. AI 網頁剪藏與稍後閱讀 ----------------
    @router.get("/web-clips")
    def list_web_clips(q: str = Query(""), tag: str = Query(""), unread: bool = Query(False), fav: bool = Query(False)):
        return {"items": listener.plugin_apps.list_web_clips(query=q, tag=tag, only_unread=unread, only_fav=fav)}

    @router.post("/web-clips")
    async def clip_web_url(payload: dict):
        p = payload or {}
        try:
            item = await listener.plugin_apps.clip_url(
                p.get("url", ""),
                custom_title=p.get("title", ""),
                model_selection=p.get("model", ""),
            )
            return {"status": "clipped", "item": item}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"抓取網頁失敗：{e}")

    @router.put("/web-clips/{clip_id}")
    async def update_web_clip(clip_id: str, payload: dict):
        try:
            return {"status": "updated", "item": listener.plugin_apps.update_web_clip(clip_id, payload or {})}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/web-clips/{clip_id}")
    def delete_web_clip(clip_id: str):
        try:
            return listener.plugin_apps.delete_web_clip(clip_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ---------------- P4. 全屋網路診斷與區網測速工具箱 ----------------
    @router.post("/net-diag/ping")
    async def net_diag_ping(payload: dict):
        p = payload or {}
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.plugin_apps.run_ping, p.get("host", ""), int(p.get("count") or 4))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/net-diag/ports")
    async def net_diag_ports(payload: dict):
        p = payload or {}
        loop = asyncio.get_running_loop()
        try:
            raw_ports = p.get("ports") or [22, 80, 443, 3000, 5540, 8080, 8123, 11435]
            if isinstance(raw_ports, str):
                raw_ports = [int(x.strip()) for x in raw_ports.split(",") if x.strip().isdigit()]
            return await loop.run_in_executor(None, listener.plugin_apps.run_port_scan, p.get("host", ""), raw_ports)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/net-diag/dns")
    async def net_diag_dns(payload: dict):
        p = payload or {}
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                None, listener.plugin_apps.run_dns_check, p.get("domain", ""), p.get("dns_server", "")
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/net-diag/speed-chunk")
    def net_diag_speed_chunk(mb: int = Query(4, ge=1, le=16)):
        """提供瀏覽器端測量區網實測下載頻寬用之零磁碟隨機資料流 (1–16 MB)"""
        return Response(
            content=(b"\x5a" * (mb * 1024 * 1024)),
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/net-diag/wol-logs")
    def net_diag_wol_logs():
        devices = [
            {"id": d["id"], "name": d["name"], "ip": d.get("ip", ""), "mac": d.get("mac", "")}
            for d in listener.db.list_devices(include_secrets=False)
            if d.get("mac")
        ]
        return {"devices": devices, "logs": listener.plugin_apps.list_wol_logs()}

    @router.post("/net-diag/wol")
    async def net_diag_wol(payload: dict):
        p = payload or {}
        try:
            return listener.plugin_apps.send_wol_and_log(p.get("mac", ""), p.get("target_name", ""))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
