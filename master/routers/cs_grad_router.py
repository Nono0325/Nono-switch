# ==============================================================================
#  Rack Master v11.2 - 台灣資工碩士班二階報名雷達 & AI 書審顧問路由 (/api/cs-grad/*)
# ==============================================================================

import asyncio
import urllib.parse
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Response, Query


def create_cs_grad_router(listener) -> APIRouter:
    router = APIRouter(prefix="/api/cs-grad", tags=["CSGradHub"])

    @router.get("/overview")
    def get_cs_grad_overview():
        return listener.cs_grad.get_overview()

    # ---------------- 模組 A：全台資工所二階報名雷達 ----------------
    @router.get("/programs")
    def list_cs_grad_programs(
        q: str = Query(""),
        status: str = Query("all"),
        tier: str = Query("all"),
        tracked_only: bool = Query(False),
    ):
        return {
            "items": listener.cs_grad.list_programs(
                query=q,
                status_filter=status,
                tier_filter=tier,
                tracked_only=tracked_only,
            )
        }

    @router.post("/programs")
    def upsert_cs_grad_program(payload: dict):
        try:
            item = listener.cs_grad.upsert_program(payload or {})
            return {"status": "saved", "item": item}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/programs/{program_id}")
    def delete_cs_grad_program(program_id: str):
        ok = listener.cs_grad.delete_program(program_id)
        if not ok:
            raise HTTPException(status_code=404, detail="找不到該學校紀錄")
        return {"status": "deleted", "id": program_id}

    @router.post("/programs/scan")
    async def scan_cs_grad_programs(payload: dict = None):
        p = payload or {}
        return await listener.cs_grad.scan_programs(
            program_ids=p.get("program_ids"),
            use_ai=bool(p.get("use_ai", False)),
            model_selection=p.get("model", ""),
        )

    @router.post("/programs/parse-url")
    async def parse_cs_grad_brochure_url(payload: dict):
        p = payload or {}
        url = (p.get("url") or "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="請提供招生簡章網址")
        try:
            data = await listener.cs_grad.parse_brochure_url(url, model_selection=p.get("model", ""))
            return {"status": "ok", "parsed": data}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ---------------- 模組 B：書審資料整理 & 多校打包 ----------------
    @router.get("/documents")
    def list_cs_grad_documents(category: str = Query("all"), q: str = Query("")):
        return {"items": listener.cs_grad.list_documents(category=category, query=q)}

    @router.post("/documents/upload")
    async def upload_cs_grad_document(
        file: UploadFile = File(...),
        category: str = Form(""),
        tags: str = Form(""),
    ):
        raw = await file.read()
        tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()][:8]
        loop = asyncio.get_running_loop()
        try:
            item = await loop.run_in_executor(
                None,
                listener.cs_grad.upload_document,
                file.filename or "document.pdf",
                raw,
                category,
                tag_list,
            )
            return {"status": "uploaded", "item": item}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.patch("/documents/{doc_id}")
    def update_cs_grad_document(doc_id: str, payload: dict):
        try:
            item = listener.cs_grad.update_document(doc_id, payload or {})
            return {"status": "updated", "item": item}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/documents/{doc_id}")
    def delete_cs_grad_document(doc_id: str):
        ok = listener.cs_grad.delete_document(doc_id)
        if not ok:
            raise HTTPException(status_code=404, detail="找不到該書審文件")
        return {"status": "deleted", "id": doc_id}

    @router.get("/packs/{program_id}")
    def get_cs_grad_school_pack(program_id: str):
        try:
            return listener.cs_grad.get_school_pack(program_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.put("/packs/{program_id}")
    def update_cs_grad_school_pack(program_id: str, payload: dict):
        try:
            return listener.cs_grad.update_school_pack(program_id, payload or {})
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/packs/{program_id}/export-pdf")
    async def export_cs_grad_school_pdf(program_id: str, payload: dict = None):
        p = payload or {}
        loop = asyncio.get_running_loop()
        try:
            pdf_bytes, out_name = await loop.run_in_executor(
                None,
                listener.cs_grad.export_school_pdf,
                program_id,
                p.get("doc_ids"),
                bool(p.get("include_cover", True)),
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        encoded_name = urllib.parse.quote(out_name)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=\"cs_grad_pack.pdf\"; filename*=UTF-8''{encoded_name}",
                "X-Export-Size-Bytes": str(len(pdf_bytes)),
            },
        )

    # ---------------- 模組 C：本地 AI 審查委員診斷 & 二階口試模擬 ----------------
    @router.post("/ai/review")
    async def run_cs_grad_ai_review(payload: dict):
        p = payload or {}
        try:
            item = await listener.cs_grad.run_ai_review(
                program_id=p.get("program_id", ""),
                track_focus=p.get("track_focus", "系統架構 / 邊緣 AI / 資訊安全"),
                doc_ids=p.get("doc_ids"),
                extra_context=p.get("extra_context", ""),
                model_selection=p.get("model", ""),
            )
            return {"status": "ok", "review": item}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/ai/mock-interview")
    async def run_cs_grad_mock_interview(payload: dict):
        p = payload or {}
        item = await listener.cs_grad.generate_mock_interview(
            program_id=p.get("program_id", ""),
            track_focus=p.get("track_focus", "系統架構 / 邊緣 AI / 資訊安全"),
            doc_ids=p.get("doc_ids"),
            extra_context=p.get("extra_context", ""),
            model_selection=p.get("model", ""),
        )
        return {"status": "ok", "interview": item}

    @router.get("/ai/reviews")
    def list_cs_grad_reviews(limit: int = Query(20, ge=1, le=50)):
        return {"items": listener.cs_grad.list_reviews(limit=limit)}

    return router
