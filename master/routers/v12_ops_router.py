# ==============================================================================
#  Rack Master v12.0 - 安全態勢、時序降採樣、自動備份演練與全叢集日誌路由 (/api/v12/*)
# ==============================================================================

import asyncio
from fastapi import APIRouter, HTTPException, Query


def create_v12_ops_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/v12", tags=["V12Ops"])

    @router.get("/overview")
    def get_v12_overview():
        return listener.v12_ops.get_overview()

    @router.post("/telemetry/downsample")
    async def run_v12_downsample(payload: dict = None):
        p = payload or {}
        raw_h = int(p.get("raw_keep_hours", 24))
        keep_d = int(p.get("hourly_keep_days", 90))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v12_ops.run_telemetry_downsampling, raw_h, keep_d)

    @router.post("/backup-drill/run")
    async def run_v12_backup_drill():
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v12_ops.run_backup_drill)

    @router.get("/backup-drill/history")
    def list_v12_backup_drills(limit: int = Query(12, ge=1, le=50)):
        return {"items": listener.v12_ops.list_backup_drills(limit=limit)}

    @router.get("/cluster-logs")
    async def query_v12_cluster_logs(
        node_id: str = Query("master_pi"),
        unit: str = Query("rack-master"),
        level: str = Query("all"),
        q: str = Query(""),
        lines: int = Query(80, ge=10, le=200),
    ):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                None, listener.v12_ops.query_cluster_logs, node_id, unit, level, q, lines
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.get("/storage-ha")
    def get_v12_storage_ha():
        return listener.v12_ops.get_storage_ha_status()

    @router.post("/storage-ha/sync-sd")
    async def trigger_v12_sd_sync(payload: dict = None):
        p = payload or {}
        mode = str(p.get("mode") or "fast")
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.v12_ops.trigger_sd_mirror, mode)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/storage-ha/failback-ssd")
    async def trigger_v12_ssd_failback(payload: dict = None):
        p = payload or {}
        sync_back = bool(p.get("sync_back", True))
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.v12_ops.trigger_ssd_failback, sync_back)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
