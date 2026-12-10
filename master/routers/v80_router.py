# ==============================================================================
#  Rack Master v8.0 - 統一擴充路由 (Sprint 1: #4/#5/#9, 後續擴充 #31/#13/#14/#15/#23/#26/#29)
# ==============================================================================

import asyncio
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response


def create_v80_router(listener, extract_client_ip) -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------
    #  #4 AdGuard Home 全屋去廣告 DNS ＋ HA Cloudflare Tunnel
    # ------------------------------------------------------------------
    @router.get("/api/v80/adguard/overview")
    async def get_adguard_overview(force: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v80_infra.get_adguard_overview, force)

    @router.post("/api/v80/adguard/protection")
    async def set_adguard_protection(payload: dict, request: Request):
        enabled = bool(payload.get("enabled", True))
        pause_minutes = int(payload.get("pause_minutes", 0) or 0)
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(
                None, listener.v80_infra.set_adguard_protection, enabled, pause_minutes
            )
            listener.db.log_audit(
                "admin",
                "adguard_protection",
                "adguard",
                f"enabled={enabled}, pause_min={pause_minutes}",
                extract_client_ip(request),
            )
            return res
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"AdGuard 切換失敗: {e}")

    @router.post("/api/v80/adguard/config")
    def save_adguard_config(payload: dict, request: Request):
        try:
            res = listener.v80_infra.save_adguard_config(
                payload.get("url", ""),
                payload.get("username", "Nono"),
                payload.get("password"),
            )
            listener.db.log_audit("admin", "adguard_config", "adguard", res["url"], extract_client_ip(request))
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/v80/ha-tunnel/status")
    async def get_ha_tunnel_status(force: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v80_infra.get_ha_tunnel_status, force)

    # ------------------------------------------------------------------
    #  #5 3-2-1 跨碟 Restic 加密快照時光機 ＋ Cloudflare R2 異地冷備
    # ------------------------------------------------------------------
    @router.get("/api/v80/snapshots/overview")
    async def get_snapshots_overview(force: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v80_infra.get_snapshot_overview, force)

    @router.post("/api/v80/snapshots/run")
    def run_snapshot(payload: dict, request: Request):
        scope = str(payload.get("scope") or "all").strip().lower()
        if scope not in ("all", "fast"):
            scope = "all"
        res = listener.v80_infra.trigger_snapshot(scope=scope)
        listener.db.log_audit("admin", "restic_snapshot_run", "agx_restic", f"scope={scope}", extract_client_ip(request))
        return res

    @router.get("/api/v80/snapshots/{snap_id}/files")
    async def list_snapshot_files(snap_id: str, path: str = Query("/")):
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, listener.v80_infra.list_snapshot_files, snap_id, path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/api/v80/snapshots/{snap_id}/restore")
    async def restore_snapshot_item(snap_id: str, payload: dict, request: Request):
        target_path = str(payload.get("path") or "").strip()
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.v80_infra.restore_snapshot_item, snap_id, target_path)
            listener.db.log_audit("admin", "restic_restore", snap_id, target_path, extract_client_ip(request))
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/api/v80/r2/config")
    def get_r2_config():
        return listener.v80_infra.get_r2_settings(include_secret=False)

    @router.post("/api/v80/r2/config")
    def save_r2_config(payload: dict, request: Request):
        res = listener.v80_infra.save_r2_settings(payload)
        listener.db.log_audit("admin", "r2_config_save", res.get("bucket", "r2"), f"enabled={res.get('enabled')}", extract_client_ip(request))
        return res

    @router.post("/api/v80/r2/upload-now")
    async def upload_r2_now(request: Request):
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.v80_infra.upload_db_to_r2)
            listener.db.log_audit("admin", "r2_upload_now", "r2", res.get("object_key", ""), extract_client_ip(request))
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"R2 上傳失敗: {e}")

    # ------------------------------------------------------------------
    #  #9 主動溫控曲線、AGX nvpmodel 降頻自保與各節點電費月報 CSV
    # ------------------------------------------------------------------
    @router.get("/api/v80/thermal/overview")
    async def get_thermal_overview():
        snap = await listener.get_latest_snapshot()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.v80_infra.get_thermal_overview, snap)

    @router.post("/api/v80/thermal/config")
    def save_thermal_config(payload: dict, request: Request):
        try:
            cfg = listener.v80_infra.save_thermal_config(payload)
            listener.db.log_audit("admin", "thermal_config_save", "agx_thermal", str(cfg), extract_client_ip(request))
            return {"status": "saved", "config": cfg}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/v80/thermal/nvpmodel")
    async def set_agx_nvpmodel(payload: dict, request: Request):
        if "mode_id" not in payload:
            raise HTTPException(status_code=400, detail="缺少 mode_id")
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(
                None, listener.v80_infra.set_agx_nvp_mode, int(payload["mode_id"]), "機櫃網頁手動切換"
            )
            listener.db.log_audit("admin", "agx_nvpmodel", "jetson_agx", f"mode={payload['mode_id']}", extract_client_ip(request))
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/api/energy/export-csv")
    async def export_energy_csv(days: int = Query(30, ge=1, le=90)):
        snap = await listener.get_latest_snapshot()
        csv_text = listener.energy.export_csv(live_snapshot=snap, days=days)
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="rack_energy_report.csv"'},
        )

    return router
