# ==============================================================================
#  Rack Master v3.2 - 模組化運維與資安路由 (FastAPI APIRouter)
#  收斂：跨機 Docker 容器管理、Audit Trail 稽核、TOTP 2FA、節點歷史曲線、
#        24h SLA 綠條牆、加密災難備份與工作負載追蹤
# ==============================================================================

import os
import asyncio
from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse


def create_v3_ops_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    def _actor(request: Request) -> str:
        claims = getattr(request.state, "user", None) or {}
        return claims.get("sub", "admin")

    # ------------------------------------------------------------------
    # 1. 工作負載、算力佇列與 24h/7d 節點歷史曲線
    # ------------------------------------------------------------------
    @router.get("/api/workloads")
    async def get_cluster_workloads():
        snap = await listener.get_latest_snapshot()
        return listener.workloads.build_summary(snap.get("nodes"))

    @router.get("/api/compute-queue")
    async def get_compute_queue_status():
        return listener.compute_queue.get_status()

    @router.get("/api/nodes/{device_id}/history")
    async def get_node_telemetry_history(device_id: str, hours: int = Query(24)):
        return listener.telemetry_history.get_node_history(device_id=device_id, hours=hours)

    # ------------------------------------------------------------------
    # 2. 24h 核心服務 SLA 綠條牆
    # ------------------------------------------------------------------
    @router.get("/api/uptime/overview")
    async def get_uptime_overview(hours: int = Query(24)):
        snap = await listener.get_latest_snapshot()
        return listener.uptime.get_overview(nodes=snap.get("nodes"), hours=hours)

    @router.post("/api/uptime/check")
    async def run_uptime_check_now():
        snap = await listener.get_latest_snapshot()
        await listener.uptime.check_all(nodes=snap.get("nodes"))
        return listener.uptime.get_overview(nodes=snap.get("nodes"))

    # ------------------------------------------------------------------
    # 3. 加密災難備份與 Xavier NVMe 異地同步
    # ------------------------------------------------------------------
    @router.get("/api/backups/overview")
    def get_backups_overview():
        return listener.backup.get_overview()

    @router.post("/api/backups/create")
    async def create_disaster_backup(request: Request, payload: dict = None):
        payload = payload or {}
        sync_remote = payload.get("sync_remote")
        passphrase = payload.get("passphrase")
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, listener.backup.create_backup, sync_remote, "manual", passphrase)
        listener.audit_2fa.record(
            _actor(request), "disaster_backup", res.get("filename", ""),
            "success", res.get("note", ""), ip=extract_ip_fn(request),
        )
        return {"result": res, "overview": listener.backup.get_overview()}

    @router.post("/api/backups/settings")
    def save_backup_settings(request: Request, payload: dict):
        cfg = listener.backup.update_config(payload or {})
        listener.audit_2fa.record(
            _actor(request), "backup_settings", "disaster_backup",
            "success", f"auto={cfg.get('auto_backup_enabled')}", ip=extract_ip_fn(request),
        )
        return {"status": "saved", "config": cfg, "overview": listener.backup.get_overview()}

    @router.get("/api/backups/download/{filename}")
    def download_disaster_backup(filename: str):
        path = listener.backup.get_backup_path(filename)
        if not path:
            raise HTTPException(status_code=404, detail="找不到指定的備份檔案")
        return FileResponse(path, media_type="application/gzip", filename=os.path.basename(path))

    # ------------------------------------------------------------------
    # 4. 跨機 Docker 容器控制中心 (P1-2: Portainer / CasaOS 風格)
    # ------------------------------------------------------------------
    @router.get("/api/docker/fleet")
    async def get_docker_fleet(refresh: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.docker_fleet.list_fleet, refresh)

    @router.post("/api/docker/{device_id}/{container_name}/{action}")
    async def run_docker_action(device_id: str, container_name: str, action: str, request: Request):
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(
                None, listener.docker_fleet.container_action, device_id, container_name, action
            )
            listener.audit_2fa.record(
                _actor(request), f"docker_{action}", f"{device_id}/{container_name}",
                "success", res.get("message", ""), ip=extract_ip_fn(request),
            )
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            listener.audit_2fa.record(
                _actor(request), f"docker_{action}", f"{device_id}/{container_name}",
                "failed", str(e)[:150], ip=extract_ip_fn(request),
            )
            raise HTTPException(status_code=502, detail=str(e))

    @router.get("/api/docker/{device_id}/{container_name}/logs")
    async def get_docker_logs(device_id: str, container_name: str, tail: int = Query(80)):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(
                None, listener.docker_fleet.get_container_logs, device_id, container_name, tail
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    # ------------------------------------------------------------------
    # 5. 全站安全稽核日誌 (Audit Trail) 與 TOTP 兩步驟驗證 (2FA)
    # ------------------------------------------------------------------
    @router.get("/api/audit/logs")
    def get_audit_logs(limit: int = Query(60), q: str = Query("")):
        return {"logs": listener.audit_2fa.list_logs(limit=limit, action_filter=q)}

    @router.get("/api/auth/2fa/status")
    def get_2fa_status(request: Request):
        return listener.audit_2fa.get_2fa_status(_actor(request))

    @router.post("/api/auth/2fa/setup")
    def setup_2fa(request: Request):
        return listener.audit_2fa.begin_2fa_setup(_actor(request))

    @router.post("/api/auth/2fa/enable")
    def enable_2fa(request: Request, payload: dict):
        code = str((payload or {}).get("code") or "")
        try:
            return listener.audit_2fa.confirm_2fa_enable(_actor(request), code, ip=extract_ip_fn(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/auth/2fa/disable")
    def disable_2fa(request: Request, payload: dict = None):
        code = str((payload or {}).get("code") or "")
        try:
            return listener.audit_2fa.disable_2fa(_actor(request), code=code, ip=extract_ip_fn(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
