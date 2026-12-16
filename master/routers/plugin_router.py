# ==============================================================================
#  Rack Master v11.0 - 插件化管理 API 路由 (/api/plugins)
# ==============================================================================

import asyncio
from fastapi import APIRouter, HTTPException, Query


def create_plugin_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/plugins", tags=["Plugins"])

    @router.get("")
    def get_plugins():
        data = listener.plugin_manager.list_plugins()
        data["docker_catalog"] = listener.plugin_manager.list_docker_catalog(docker_fleet=listener.docker_fleet)
        return data

    @router.get("/docker-catalog")
    def get_docker_plugin_catalog():
        return {"items": listener.plugin_manager.list_docker_catalog(docker_fleet=listener.docker_fleet)}

    @router.post("/docker-install/{plugin_id}")
    async def install_docker_plugin(plugin_id: str, payload: dict = None):
        p = payload or {}
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(
                None,
                listener.plugin_manager.install_docker_plugin_sync,
                plugin_id,
                p.get("node_id"),
                bool(p.get("dry_run", False)),
            )
            res["registry"] = listener.plugin_manager.list_plugins()
            res["docker_catalog"] = listener.plugin_manager.list_docker_catalog(docker_fleet=listener.docker_fleet)
            return res
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.delete("/docker-uninstall/{plugin_id}")
    async def uninstall_docker_plugin(plugin_id: str, node_id: str = Query(""), purge_data: bool = Query(False)):
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(
                None,
                listener.plugin_manager.uninstall_docker_plugin_sync,
                plugin_id,
                node_id or None,
                purge_data,
            )
            res["registry"] = listener.plugin_manager.list_plugins()
            res["docker_catalog"] = listener.plugin_manager.list_docker_catalog(docker_fleet=listener.docker_fleet)
            return res
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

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
