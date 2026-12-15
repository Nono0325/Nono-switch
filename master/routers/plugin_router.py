# ==============================================================================
#  Rack Master v11.0 - 插件化管理 API 路由 (/api/plugins)
# ==============================================================================

from fastapi import APIRouter, HTTPException


def create_plugin_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/plugins", tags=["Plugins"])

    @router.get("")
    def get_plugins():
        return listener.plugin_manager.list_plugins()

    @router.post("")
    async def install_plugin(payload: dict):
        try:
            item = listener.plugin_manager.install_plugin(payload or {})
            return {"status": "installed", "plugin": item, "registry": listener.plugin_manager.list_plugins()}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.put("/{plugin_id}")
    async def update_plugin(plugin_id: str, payload: dict):
        try:
            item = listener.plugin_manager.update_plugin(plugin_id, payload or {})
            return {"status": "updated", "plugin": item, "registry": listener.plugin_manager.list_plugins()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/{plugin_id}/toggle")
    async def toggle_plugin(plugin_id: str, payload: dict = None):
        try:
            en = (payload or {}).get("enabled")
            item = listener.plugin_manager.toggle_plugin(plugin_id, enabled=en)
            return {"status": "toggled", "plugin": item, "registry": listener.plugin_manager.list_plugins()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/{plugin_id}")
    def delete_plugin(plugin_id: str):
        try:
            res = listener.plugin_manager.delete_plugin(plugin_id)
            res["registry"] = listener.plugin_manager.list_plugins()
            return res
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/reset-defaults")
    def reset_default_plugins():
        return {"status": "reset", "registry": listener.plugin_manager.reset_defaults()}

    return router
