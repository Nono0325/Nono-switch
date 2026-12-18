# ==============================================================================
#  Rack Master v12.3 - Femme Soule Discord AI 陪聊機器人管理路由 (/api/femme-bot/*)
# ==============================================================================

import asyncio
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse


def create_femme_bot_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/femme-bot", tags=["FemmeBot"])

    @router.get("/overview")
    def get_femme_bot_overview():
        return listener.femme_bot.get_overview()

    @router.put("/config")
    async def save_femme_bot_config(payload: dict):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.femme_bot.save_config, payload or {})
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/service/{action}")
    async def control_femme_bot_service(action: str):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.femme_bot.control_service, action)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/logs")
    def get_femme_bot_logs(lines: int = Query(50, ge=10, le=150)):
        return listener.femme_bot.get_logs(lines=lines)

    @router.post("/users/{user_id}/update")
    def update_femme_bot_user(user_id: str, payload: dict):
        p = payload or {}
        try:
            return listener.femme_bot.update_user_profile(
                user_id=user_id,
                affection=p.get("affection"),
                tipsiness=p.get("tipsiness"),
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/users/{user_id}/memory")
    def clear_femme_bot_user_memory(user_id: str):
        return listener.femme_bot.clear_user_memory(user_id)

    @router.delete("/channels/{channel_id}")
    def remove_femme_bot_channel(channel_id: str):
        return listener.femme_bot.remove_tavern_channel(channel_id)

    @router.get("/moods")
    def list_femme_bot_moods():
        return {"items": listener.femme_bot.list_mood_gallery()}

    @router.get("/moods/{mood_id}/image")
    def get_femme_bot_mood_image(mood_id: str, idx: int = Query(0, ge=0, le=50)):
        try:
            path = listener.femme_bot.get_mood_image_path(mood_id, idx=idx)
            return FileResponse(path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/moods/{mood_id}/upload")
    async def upload_femme_bot_mood_image(mood_id: str, file: UploadFile = File(...)):
        raw = await file.read()
        try:
            return listener.femme_bot.save_custom_mood_image(mood_id, file.filename or "portrait.png", raw)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/moods/{mood_id}/custom")
    def reset_femme_bot_mood_image(mood_id: str):
        try:
            return listener.femme_bot.reset_custom_mood_image(mood_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
