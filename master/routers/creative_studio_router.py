# ==============================================================================
#  Rack Master v6.2 - AI 多模態創作工廠 API 路由 (CreativeStudioRouter)
#  端點：
#    - GET  /api/creative/overview
#    - POST /api/creative/settings
#    - POST /api/creative/jobs
#    - GET  /api/creative/jobs
#    - GET  /api/creative/jobs/{job_id}
#    - DELETE /api/creative/jobs/{job_id}
#    - GET  /api/creative/files/{job_id}/{filename}
# ==============================================================================

import mimetypes
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse


def create_creative_studio_router(listener, extract_ip) -> APIRouter:
    router = APIRouter()

    @router.get("/api/creative/overview")
    async def get_creative_overview():
        return await listener.creative_studio.get_overview_async()

    @router.post("/api/creative/settings")
    async def save_creative_settings(request: Request):
        user = getattr(request.state, "user", None) or {}
        if user.get("role", "admin") not in ("admin", "operator"):
            raise HTTPException(status_code=403, detail="權限不足，需 operator 以上角色")
        body = await request.json()
        cfg = listener.creative_studio.update_config(body)
        listener.audit_2fa.record(
            action="creative_studio_settings",
            actor=user.get("username", "admin"),
            ip=extract_ip(request),
            target="creative_studio",
            detail="更新多模態 AI 創作引擎設定",
        )
        return {"ok": True, "config": cfg}

    @router.post("/api/creative/jobs")
    async def create_creative_job(request: Request):
        body = await request.json()
        try:
            job = listener.creative_studio.start_job(body)
            return {"ok": True, "job": job}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/creative/jobs")
    async def list_creative_jobs(limit: int = 24):
        return {"jobs": listener.db.list_creative_jobs(limit=limit)}

    @router.get("/api/creative/jobs/{job_id}")
    async def get_creative_job(job_id: str):
        job = listener.db.get_creative_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="找不到該創作任務")
        return {"job": job}

    @router.delete("/api/creative/jobs/{job_id}")
    async def delete_creative_job(job_id: str):
        listener.creative_studio.delete_job(job_id)
        return {"ok": True, "job_id": job_id}

    @router.get("/api/creative/files/{job_id}/{filename}")
    async def serve_creative_output_file(job_id: str, filename: str):
        path = listener.creative_studio.get_output_file_path(job_id, filename)
        if not path:
            raise HTTPException(status_code=404, detail="找不到輸出檔案")
        mt, _ = mimetypes.guess_type(path)
        return FileResponse(path, media_type=mt or "application/octet-stream", filename=filename)

    return router
