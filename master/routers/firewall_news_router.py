# ==============================================================================
#  Rack Master v4.0 - 機櫃雙層智慧防火牆 & 每日國際新聞情報中心路由 (APIRouter)
# ==============================================================================

from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request


def create_firewall_news_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------
    # 機櫃雙層智慧防火牆 (應用層防爆破 + 系統 UFW + 30s 防鎖死回滾)
    # ------------------------------------------------------------------
    @router.get("/api/firewall/overview")
    def get_firewall_overview():
        return listener.firewall.get_overview()

    @router.post("/api/firewall/settings")
    def save_firewall_settings(payload: dict):
        return listener.firewall.update_settings(payload or {})

    @router.post("/api/firewall/rules")
    def add_firewall_rule(payload: dict):
        try:
            return listener.firewall.add_rule(payload or {})
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/firewall/rules/{rule_id}")
    def delete_firewall_rule(rule_id: str):
        try:
            return listener.firewall.delete_rule(rule_id)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/api/firewall/block-ip")
    def block_firewall_ip(payload: dict, request: Request):
        payload = payload or {}
        try:
            res = listener.firewall.block_ip(
                payload.get("ip", ""),
                reason=payload.get("reason") or "管理員手動封鎖",
                requester_ip=extract_ip_fn(request),
                ban_minutes=int(payload.get("ban_minutes", 0)),
            )
            return {**res, "overview": listener.firewall.get_overview()}
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/firewall/block-ip/{ip_addr:path}")
    def unblock_firewall_ip(ip_addr: str):
        res = listener.firewall.unblock_ip(ip_addr)
        return {**res, "overview": listener.firewall.get_overview()}

    @router.post("/api/firewall/ufw/apply")
    async def apply_system_ufw(payload: dict = None):
        payload = payload or {}
        try:
            return await listener.firewall.apply_system_ufw_with_deadman(
                install_if_missing=bool(payload.get("install_if_missing", True)),
                enable=bool(payload.get("enable", True)),
                dry_run=bool(payload.get("dry_run", False)),
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/firewall/ufw/confirm")
    def confirm_system_ufw(payload: dict):
        try:
            return listener.firewall.confirm_ufw_change((payload or {}).get("token", ""))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ------------------------------------------------------------------
    # 每日國際新聞情報中心 (多源免費 RSS + 台灣繁中來源 + AI 晨報 & 單篇快譯)
    # ------------------------------------------------------------------
    @router.get("/api/news/overview")
    def get_news_overview(
        category: str = Query("all"),
        q: str = Query(""),
        bookmarked: bool = Query(False),
        focus_only: bool = Query(False),
    ):
        return listener.news.get_overview(
            category=category,
            query=q,
            bookmarked_only=bookmarked,
            focus_only=focus_only,
        )

    @router.post("/api/news/sync")
    async def sync_news_feeds():
        res = await listener.news.sync_all_sources()
        return {"sync": res, "overview": listener.news.get_overview()}

    @router.post("/api/news/briefing/generate")
    async def generate_news_briefing(payload: dict = None):
        payload = payload or {}
        brief = await listener.news.generate_daily_briefing(
            sync_first=bool(payload.get("sync_first", False)),
            push_alert=bool(payload.get("push_alert", True)),
            model_override=payload.get("model"),
        )
        return {"briefing": brief, "overview": listener.news.get_overview()}

    @router.post("/api/news/settings")
    def save_news_settings(payload: dict):
        return listener.news.update_settings(payload or {})

    @router.post("/api/news/sources")
    def add_news_source(payload: dict):
        try:
            return listener.news.add_source(payload or {})
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/news/sources/keyword")
    async def add_news_keyword_source(payload: dict):
        payload = payload or {}
        try:
            res = listener.news.add_keyword_source(
                keyword=str(payload.get("keyword") or ""),
                category=str(payload.get("category") or "tech"),
                lang=str(payload.get("lang") or "zh-TW"),
            )
            if bool(payload.get("sync_now", True)):
                await listener.news.sync_all_sources()
            return {**res, "overview": listener.news.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/news/sources/{source_id}/toggle")
    def toggle_news_source(source_id: str, payload: dict):
        return listener.news.toggle_source(source_id, bool((payload or {}).get("enabled", True)))

    @router.delete("/api/news/sources/{source_id}")
    def delete_news_source(source_id: str):
        return listener.news.delete_source(source_id)

    @router.post("/api/news/articles/{article_id}/bookmark")
    def bookmark_news_article(article_id: str):
        try:
            return listener.news.toggle_bookmark(article_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/api/news/articles/{article_id}/translate")
    async def translate_news_article(article_id: str, payload: dict = None):
        payload = payload or {}
        try:
            return await listener.news.translate_article(
                article_id=article_id,
                model_override=payload.get("model"),
                force_mock=payload.get("force_mock"),
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"繁體中文快譯失敗: {e}")

    return router
