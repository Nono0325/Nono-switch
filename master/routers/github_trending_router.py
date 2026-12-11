# ==============================================================================
#  Rack Master v8.6 - GitHub 本週熱門專案雷達 API 路由 (APIRouter)
# ==============================================================================

from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request


def create_github_trending_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/github-trending/repos")
    async def get_github_trending_repos(
        period: str = Query("weekly"),
        language: str = Query(""),
        q: str = Query(""),
        sort: str = Query("trending"),
        bookmarked_only: bool = Query(False),
        force: bool = Query(False),
    ):
        try:
            return await listener.github_trending.get_repos(
                period=period,
                language=language,
                q=q,
                sort=sort,
                bookmarked_only=bookmarked_only,
                force=force,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"抓取 GitHub 熱門專案失敗: {e}")

    @router.post("/api/github-trending/sync")
    async def sync_github_trending(payload: dict = None):
        payload = payload or {}
        period = str(payload.get("period") or "weekly")
        language = str(payload.get("language") or "")
        try:
            sync_res = await listener.github_trending.sync_repos(period=period, language=language)
            overview = await listener.github_trending.get_repos(period=period, language=language, force=False)
            return {"sync": sync_res, "overview": overview}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"同步失敗: {e}")

    @router.get("/api/github-trending/repo/{owner}/{repo}")
    async def get_github_repo_detail(owner: str, repo: str):
        try:
            return await listener.github_trending.get_repo_detail(owner, repo)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"讀取專案詳情失敗: {e}")

    @router.post("/api/github-trending/repo/{owner}/{repo}/ai-summary")
    async def summarize_github_repo(owner: str, repo: str, payload: dict = None):
        payload = payload or {}
        try:
            return await listener.github_trending.summarize_repo_with_ai(
                owner,
                repo,
                force=bool(payload.get("force", False)),
                model_override=payload.get("model"),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"AI 速讀生成失敗: {e}")

    @router.get("/api/github-trending/bookmarks")
    def list_github_bookmarks():
        return {"bookmarks": listener.github_trending.list_bookmarks()}

    @router.post("/api/github-trending/bookmarks")
    def upsert_github_bookmark(payload: dict):
        try:
            return listener.github_trending.upsert_bookmark(payload or {})
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/github-trending/bookmarks/{owner}/{repo}")
    def delete_github_bookmark(owner: str, repo: str):
        try:
            return listener.github_trending.delete_bookmark(owner, repo)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/github-trending/digests")
    def list_github_digests(limit: int = Query(8)):
        return {"digests": listener.github_trending.list_digests(limit=limit)}

    @router.post("/api/github-trending/digests")
    async def generate_github_digest(payload: dict = None):
        payload = payload or {}
        try:
            digest = await listener.github_trending.generate_weekly_digest(
                period=str(payload.get("period") or "weekly"),
                language=str(payload.get("language") or ""),
                model_override=payload.get("model"),
            )
            return {"digest": digest, "digests": listener.github_trending.list_digests(limit=8)}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"趨勢週報生成失敗: {e}")

    @router.get("/api/github-trending/settings")
    def get_github_trending_settings():
        return listener.github_trending.get_settings()

    @router.put("/api/github-trending/settings")
    def update_github_trending_settings(payload: dict, request: Request):
        try:
            res = listener.github_trending.update_settings(payload or {})
            try:
                a2 = getattr(listener, "audit_2fa", None)
                if a2 is not None:
                    user = getattr(request.state, "user", None)
                    a2.record(
                        action="github_trending_settings",
                        actor=(user or {}).get("username", "admin"),
                        ip=extract_ip_fn(request),
                        target="github_trending",
                        detail=f"auto_sync_hours={res.get('auto_sync_hours')}, digest={res.get('weekly_digest_enabled')}",
                    )
            except Exception:
                pass
            return res
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    return router
