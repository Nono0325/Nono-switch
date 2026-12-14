# ==============================================================================
#  Rack Master v9.1 - 全機櫃本地模型自動搜尋 & AI 離線守護自動修復路由 (APIRouter)
# ==============================================================================

from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request


def create_ai_watchdog_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------
    #  1. 全機櫃本地模型自動搜尋與統一對話測試 API
    # ------------------------------------------------------------------
    @router.get("/api/local-models/discover")
    async def discover_local_models(force: bool = Query(False)):
        return await listener.local_models.discover_models(force=force)

    @router.get("/api/local-models/policy")
    def get_local_model_policy():
        return listener.local_models.get_policy()

    @router.put("/api/local-models/policy")
    def update_local_model_policy(payload: dict):
        return listener.local_models.update_policy(payload or {})

    # ------------------------------------------------------------------
    #  S6: Pi 4 Master -> Kali Pi 4 熱備援同步 API
    # ------------------------------------------------------------------
    @router.get("/api/failover/status")
    def get_failover_status():
        return listener.failover_sync.get_status()

    @router.post("/api/failover/sync")
    async def trigger_failover_sync(payload: dict = None):
        payload = payload or {}
        try:
            return await listener.failover_sync.sync_now(
                target_node_id=str(payload.get("target_node_id") or "kali_pi4_8g")
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"熱備援同步失敗: {e}")

    @router.post("/api/local-models/chat")
    async def quick_chat_local_model(payload: dict):
        payload = payload or {}
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="請輸入測試提示詞")
        selection = str(payload.get("model") or "").strip()
        try:
            res = await listener.local_models.generate_text(
                prompt,
                selection=selection,
                num_predict=int(payload.get("num_predict") or 512),
                num_ctx=4096,
                temperature=0.4,
                timeout=90.0,
                convert_tw=False,
            )
            return {
                "reply": res["text"],
                "model": res["model"],
                "node_name": res["node_name"],
                "ollama_url": res["ollama_url"],
            }
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"本地模型回應失敗: {e}")

    # ------------------------------------------------------------------
    #  2. 本地 AI 離線自動修復與智慧告警守護者 API
    # ------------------------------------------------------------------
    @router.get("/api/ai-watchdog/overview")
    def get_watchdog_overview():
        return listener.ai_watchdog.get_overview()

    @router.put("/api/ai-watchdog/settings")
    def update_watchdog_settings(payload: dict, request: Request):
        res = listener.ai_watchdog.update_settings(payload or {})
        try:
            a2 = getattr(listener, "audit_2fa", None)
            if a2 is not None:
                user = getattr(request.state, "user", None)
                a2.record(
                    action="ai_watchdog_settings",
                    actor=(user or {}).get("username", "admin"),
                    ip=extract_ip_fn(request),
                    target="ai_watchdog",
                    detail=f"enabled={res.get('enabled')}, auto_heal={res.get('auto_heal_enabled')}",
                )
        except Exception:
            pass
        return res

    @router.post("/api/ai-watchdog/audit")
    async def run_cluster_ai_audit():
        try:
            return await listener.ai_watchdog.run_cluster_ai_audit(listener._latest_snapshot)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"AI 健檢失敗: {e}")

    @router.post("/api/ai-watchdog/incidents/{incident_id}/heal")
    async def manual_heal_incident(incident_id: str):
        try:
            return await listener.ai_watchdog.manual_heal_incident(incident_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/api/ai-watchdog/incidents/{incident_id}/resolve")
    def resolve_watchdog_incident(incident_id: str):
        return listener.ai_watchdog.resolve_incident(incident_id)

    return router
