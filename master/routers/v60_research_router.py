# ==============================================================================
#  Rack Master v6.0 - 去中心化隱私感知、Dueling DDQN 調度與實驗評估 API 路由
# ==============================================================================

import os
import sys
from fastapi import APIRouter, HTTPException, Request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def create_v60_research_router(listener, extract_ip) -> APIRouter:
    router = APIRouter()
    _latest_benchmark = {"result": None}

    def _sync_caps(snap):
        pool_ov = listener.compute_pool.get_pool_overview(snapshot=snap)
        listener.cap_registry.sync_from_snapshot(snap, pool_ov)
        return listener.cap_registry.list_capabilities()

    @router.get("/api/research/overview")
    async def get_research_overview():
        snap = await listener.get_latest_snapshot()
        _sync_caps(snap)
        return {
            "version": "6.1.0",
            "consent": listener.consent.get_status(),
            "capabilities": listener.cap_registry.get_status(),
            "scheduler": listener.drl_scheduler.get_status(),
            "soft_gate": listener.soft_gate.get_adaptive_state(),
            "glossary": listener.ldp.get_glossary(),
            "ab_telemetry": listener.db.get_scheduler_ab_summary(),
            "routing_mode": listener.compute_pool.get_routing_mode(),
            "latest_benchmark": _latest_benchmark["result"],
        }

    @router.post("/api/research/consent")
    async def update_research_consent(request: Request):
        user = getattr(request.state, "user", None) or {}
        if user.get("role", "admin") not in ("admin", "operator"):
            raise HTTPException(status_code=403, detail="權限不足，需 operator 以上角色")
        body = await request.json()
        pol = listener.consent.update_policy(
            body,
            actor=user.get("username", "admin"),
            ip=extract_ip(request),
        )
        return {"ok": True, "policy": pol, "consent": listener.consent.get_status()}

    @router.post("/api/research/preview")
    async def preview_privacy_and_schedule(request: Request):
        body = await request.json()
        prompt = (body.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="請輸入欲評估之提示詞")
        snap = await listener.get_latest_snapshot()
        caps = _sync_caps(snap)
        pol = listener.consent.get_policy(include_secret=False)

        ldp_preview = listener.ldp.protect_request(
            prompt=prompt,
            tool_trace=body.get("tool_trace") or {"total_watts": (snap.get("energy_live") or {}).get("total_watts", 80.0)},
            epsilon_l1=float(body.get("epsilon_l1") or pol["epsilon_l1"]),
            epsilon_l2=float(body.get("epsilon_l2") or pol["epsilon_l2"]),
        )
        res = await listener.sketch_pipeline.execute(
            prompt=prompt,
            capabilities=caps,
            requested_model=body.get("model") or "qwen2.5:14b",
            deadline_secs=float(body.get("deadline_secs") or 10.0),
            tool_trace=body.get("tool_trace"),
            dry_run=True,
        )
        res["two_layer_ldp"] = res.get("two_layer_ldp") or ldp_preview
        return res

    @router.post("/api/research/execute")
    async def execute_three_mode_pipeline(request: Request):
        body = await request.json()
        prompt = (body.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="請輸入提示詞")
        snap = await listener.get_latest_snapshot()
        caps = _sync_caps(snap)
        return await listener.sketch_pipeline.execute(
            prompt=prompt,
            capabilities=caps,
            requested_model=body.get("model") or "qwen2.5:14b",
            deadline_secs=float(body.get("deadline_secs") or 15.0),
            history=body.get("history"),
            tool_trace=body.get("tool_trace"),
            dry_run=bool(body.get("dry_run", False)),
            use_hybrid_ner=bool(body.get("use_hybrid_ner", False)),
        )

    @router.get("/api/research/glossary")
    async def get_privacy_glossary():
        return {"items": listener.ldp.get_glossary()}

    @router.post("/api/research/glossary")
    async def add_privacy_glossary_term(request: Request):
        body = await request.json()
        term = (body.get("term") or "").strip()
        if len(term) < 2:
            raise HTTPException(status_code=400, detail="機密詞彙至少需 2 個字元")
        items = listener.ldp.add_glossary_term(
            term=term,
            category=body.get("category") or "CUSTOM_SECRET",
            hard_redact=bool(body.get("hard_redact", True)),
        )
        return {"ok": True, "items": items}

    @router.delete("/api/research/glossary/{term}")
    async def remove_privacy_glossary_term(term: str):
        items = listener.ldp.remove_glossary_term(term)
        return {"ok": True, "items": items}

    @router.post("/api/research/feedback")
    async def submit_soft_gate_feedback(request: Request):
        body = await request.json()
        return listener.soft_gate.record_user_feedback(
            selected_mode=body.get("mode") or "edge_only",
            rating=body.get("rating") or "good",
            features=body.get("features") or {},
            consent_allowed=listener.consent.authorize_training_sample(),
        )

    @router.post("/api/research/benchmark/run")
    async def run_research_benchmark(request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        from benchmarks.v60_eval.run_benchmark import run_full_v60_benchmark

        num_req = max(60, min(600, int(body.get("num_requests", 200))))
        eps = max(0.5, min(10.0, float(body.get("epsilon", listener.consent.get_policy()["epsilon_total"]))))
        res = run_full_v60_benchmark(num_requests=num_req, epsilon=eps)
        _latest_benchmark["result"] = res
        return res

    @router.get("/api/research/benchmark/latest")
    async def get_latest_benchmark():
        return {"result": _latest_benchmark["result"]}

    return router
