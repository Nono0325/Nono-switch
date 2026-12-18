# ==============================================================================
#  Rack Master v12.3 - Femme Soule Discord AI 陪聊機器人管理路由 (/api/femme-bot/*)
# ==============================================================================

import asyncio
from fastapi import APIRouter, HTTPException, Query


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

    return router
