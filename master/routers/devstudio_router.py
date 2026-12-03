# ==============================================================================
#  Rack Master v4.0 - Rack Dev Studio 自然語言開發工廠路由 (APIRouter)
# ==============================================================================

from fastapi import APIRouter, HTTPException
from services.github_publisher import GitHubSecurityBlockError


def create_devstudio_router(listener) -> APIRouter:
    router = APIRouter()

    @router.get("/api/dev-studio/overview")
    def get_dev_studio_overview():
        return listener.dev_studio.get_overview()

    @router.post("/api/dev-studio/settings")
    def save_dev_studio_settings(payload: dict):
        try:
            return listener.dev_studio.update_settings(payload or {})
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"儲存開發工廠設定失敗: {e}")

    @router.post("/api/dev-studio/test-github")
    async def test_dev_studio_github():
        try:
            return await listener.dev_studio.test_github_connection()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"GitHub 連線驗證失敗: {e}")

    @router.post("/api/dev-studio/jobs")
    async def create_dev_studio_job(payload: dict):
        payload = payload or {}
        try:
            job = await listener.dev_studio.create_and_start_job(
                prompt=payload.get("prompt", ""),
                project_name=payload.get("project_name", ""),
                template=payload.get("template", "python_cli"),
                llm_provider=payload.get("llm_provider"),
                llm_model=payload.get("llm_model"),
                auto_push=payload.get("auto_push"),
                run_sync=False,
            )
            return {"status": "started", "job": job, "overview": listener.dev_studio.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/dev-studio/jobs/{job_id}")
    def get_dev_studio_job(job_id: str):
        job = listener.dev_studio.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="找不到該開發任務")
        return job

    @router.post("/api/dev-studio/jobs/{job_id}/reverify")
    async def reverify_dev_studio_job(job_id: str, payload: dict):
        files = (payload or {}).get("files")
        if not isinstance(files, dict) or not files:
            raise HTTPException(status_code=400, detail="請提供有效的專案檔案字典")
        try:
            job = await listener.dev_studio.update_files_and_reverify(job_id, files)
            return {"status": job["status"], "job": job, "overview": listener.dev_studio.get_overview()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/api/dev-studio/jobs/{job_id}/publish")
    async def publish_dev_studio_job(job_id: str, payload: dict = None):
        payload = payload or {}
        try:
            res = await listener.dev_studio.publish_job_to_github(
                job_id,
                repo_override=payload.get("repo_name"),
                mode_override=payload.get("github_mode"),
            )
            return {**res, "overview": listener.dev_studio.get_overview()}
        except GitHubSecurityBlockError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"推送至 GitHub 失敗: {e}")

    return router
