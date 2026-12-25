# ==============================================================================
#  Rack Master v2.0 - 產品級伺服器模組 (FastAPI, Auth Vault, Plugins, AI & OTA)
# ==============================================================================

import os
import html as _html
import time
import subprocess
import platform
import logging
import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, JSONResponse, HTMLResponse
from starlette.middleware.gzip import GZipMiddleware
import uvicorn

from listener import RackListener
from plugins.registry import PluginRegistry
from routers.v3_ops import create_v3_ops_router
from routers.embed_proxy import create_embed_proxy_router
from routers.quant_router import create_quant_router
from routers.devstudio_router import create_devstudio_router
from routers.firewall_news_router import create_firewall_news_router
from routers.system_admin_router import create_system_admin_router
from routers.v43_v50_router import create_v43_v50_router
from routers.compute_pool_router import create_compute_pool_router
from routers.v60_research_router import create_v60_research_router
from routers.creative_studio_router import create_creative_studio_router
from routers.nas_portal_router import create_nas_admin_router, create_nas_portal_app
from routers.v80_router import create_v80_router
from routers.github_trending_router import create_github_trending_router
from routers.ai_watchdog_router import create_ai_watchdog_router
from routers.plugin_router import create_plugin_router
from routers.plugin_apps_router import create_plugin_apps_router
from routers.cs_grad_router import create_cs_grad_router
from core.demo_sandbox import build_demo_snapshot, is_demo_mode, seed_demo_database
from core.net_env import detect_default_user, detect_local_ip, find_node_ip
from routers.v12_ops_router import create_v12_ops_router
from routers.femme_bot_router import create_femme_bot_router
from routers.kiosk_router import create_kiosk_router
from core.licensing import LicenseManager
from core.runtime_config import get_cors_origins
from core.ssh_security import list_pinned_hosts, reset_host_fingerprint
from services.ssh_bridge import SSHWebBridge
from services.homeassistant_service import HomeAssistantService
from services.pihole_service import PiHoleService

logger = logging.getLogger("RackMaster.Server")

SESSION_COOKIE = "rm_session"
LEGAL_NOTICE_VERSION = "1.0"
PUBLIC_API_PATHS = {
    "/api/health",
    "/api/setup/status",
    "/api/legal/status",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/v80/honeypot/report",
}


TRUSTED_PROXY_IPS = {
    ip.strip()
    for ip in (
        os.environ.get("RACKMASTER_TRUSTED_PROXIES", "127.0.0.1,::1,localhost,testclient")
    ).split(",")
    if ip.strip()
}


def _is_trusted_proxy(host: str) -> bool:
    return (host or "").strip() in TRUSTED_PROXY_IPS


def _extract_client_ip(request: Request) -> str:
    # 僅當直連來源屬於受信任 Cloudflare Tunnel / 本機反向代理節點時，才採信轉發標頭，防止偽造 IP 繞過限流與封鎖
    direct_host = (request.client.host if request.client else "") or ""
    if _is_trusted_proxy(direct_host):
        cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
        if cf_ip:
            return cf_ip
        real_ip = (request.headers.get("X-Real-IP") or "").strip()
        if real_ip:
            return real_ip
        xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if xff:
            return xff
    return direct_host


def _is_https_request(request: Request) -> bool:
    direct_host = (request.client.host if request.client else "") or ""
    if _is_trusted_proxy(direct_host):
        xfp = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if xfp == "https":
            return True
        cf_vis = (request.headers.get("CF-Visitor") or "").lower()
        if '"https"' in cf_vis:
            return True
    return request.url.scheme == "https"


def _verify_request_jwt(request: Request, db) -> Optional[dict]:
    """驗證請求 JWT（含 token_version 即時撤銷檢核；僅接受 Authorization Header 或 HttpOnly Cookie，禁用 URL ?token= 防止日誌洩漏）"""
    security = db.security

    def _check_tv(claims: Optional[dict]) -> Optional[dict]:
        if not claims:
            return None
        if "tv" in claims:
            cur_tv = db.get_user_token_version(claims.get("sub", ""))
            if cur_tv is not None and int(claims["tv"]) != int(cur_tv):
                return None
        return claims

    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok:
            claims = _check_tv(security.verify_jwt(tok))
            if claims:
                return claims
    cookie_tok = request.cookies.get(SESSION_COOKIE)
    if cookie_tok:
        claims = _check_tv(security.verify_jwt(cookie_tok))
        if claims:
            return claims
    return None


def _extract_jwt_from_ws(websocket: WebSocket) -> Optional[str]:
    cookie_tok = websocket.cookies.get(SESSION_COOKIE)
    if cookie_tok:
        return cookie_tok
    auth_hdr = websocket.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        if tok:
            return tok
    return None


def _verify_ws_jwt(websocket: WebSocket, db) -> Optional[dict]:
    tok = _extract_jwt_from_ws(websocket)
    claims = db.security.verify_jwt(tok)
    if not claims:
        return None
    if "tv" in claims:
        cur_tv = db.get_user_token_version(claims.get("sub", ""))
        if cur_tv is not None and int(claims["tv"]) != int(cur_tv):
            return None
    return claims


def _check_rbac_permission(role: str, method: str, path: str) -> Optional[str]:
    """多角色 RBAC 權限閘道 (admin / operator / viewer)"""
    r = (role or "admin").strip().lower()
    m = (method or "GET").upper()
    if r == "admin":
        return None

    # 系統使用者管理與外網反向通道憑證僅限 admin (含 GET)
    if path.startswith("/api/system/users") or path.startswith("/api/tunnel/nodes"):
        return "此功能僅限管理員 (admin) 存取"

    if r == "viewer":
        if m in ("GET", "HEAD", "OPTIONS"):
            if path.startswith("/api/backups/download/"):
                return "備份檔下載僅限管理員 (admin) 存取"
            return None
        # viewer 允許的個人操作與唯讀模擬端點
        allowed_prefixes = (
            "/api/auth/logout",
            "/api/auth/change-password",
            "/api/auth/2fa/",
            "/api/legal/accept",
            "/api/news/articles/",
            "/api/github-trending/bookmarks",
            "/api/github-trending/repo/",
            "/api/quant/backtest",
            "/embed/",
        )
        if any(path == p or path.startswith(p) for p in allowed_prefixes):
            return None
        return "唯讀檢視者 (viewer) 權限不足，禁止執行節點控制或系統設定變更"

    if r == "operator":
        if m in ("GET", "HEAD", "OPTIONS"):
            return None
        # v12.0 最小權限白名單：operator 僅允許日常維運、AI/算力、書審/筆記與個人驗證操作；
        # 所有系統核心設定、使用者/NAS帳號、磁碟掛載、Docker、防火牆、Restic/Failover、OTA 與插件皆強制僅限 admin
        operator_allowed_write_prefixes = (
            "/api/auth/logout",
            "/api/auth/change-password",
            "/api/auth/2fa/",
            "/api/legal/accept",
            "/api/control/",
            "/api/night-mode/",
            "/api/ha/",
            "/api/ai/generate",
            "/api/ai/chat",
            "/api/compute-pool/",
            "/api/news/",
            "/api/github-trending/",
            "/api/courses/",
            "/api/cs-grad/",
            "/api/plugin-apps/voice-notes",
            "/api/plugin-apps/subscriptions",
            "/api/plugin-apps/web-clipper",
            "/api/creative/",
            "/api/quant/",
            "/api/research/",
            "/api/tft/",
            "/embed/",
        )
        if any(path == p or path.startswith(p) for p in operator_allowed_write_prefixes):
            return None
        return "操作員 (operator) 權限不足，此系統安全、基礎設施或帳號配置操作需管理員 (admin) 權限"

    if r == "kiosk":
        # 最小權限副屏角色：僅允許讀取 Kiosk 總覽、音樂串流點歌台與執行預定義安全快捷動作（絕不可存取設定、SSH、帳號或 API 金鑰）
        if m in ("GET", "HEAD", "OPTIONS") and (
            path in ("/api/kiosk/overview", "/api/kiosk/iphone/status", "/api/kiosk/speakers", "/api/health")
            or path.startswith("/api/kiosk/music/")
        ):
            return None
        if m == "POST" and (
            path in ("/api/kiosk/action", "/api/kiosk/speakers/control")
            or (
                path.startswith("/api/kiosk/music/")
                and path != "/api/kiosk/music/ytm/auth"
                and not path.startswith("/api/kiosk/music/ytm/oauth")
            )
        ):
            return None
        if m == "DELETE" and path.startswith("/api/kiosk/music/favorites/"):
            return None
        return "副屏終端 (kiosk) 權限受限，僅可存取機櫃看板、點歌台與安全快捷操作"

    return "未知的使用者角色權限"


def create_app(listener: Optional[RackListener] = None) -> FastAPI:
    """工廠函數：建立並裝配 Rack Master v4.0 伺服器應用實例 (現代 FastAPI lifespan + 模組化領域路由)"""
    if listener is None:
        listener = RackListener()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await listener.start()
        try:
            yield
        finally:
            await listener.stop()

    _enable_docs = os.environ.get("RACKMASTER_ENABLE_DOCS", "").strip().lower() in ("1", "true", "yes")
    app = FastAPI(
        title="Rack Master | Modular Edge AI, NAS & Rack OS",
        description="模組化微核心邊緣 AI、私有雲 NAS 與企業級資安機櫃作業系統",
        version=listener.ota.get_local_version(),
        lifespan=lifespan,
        docs_url="/docs" if _enable_docs else None,
        redoc_url="/redoc" if _enable_docs else None,
        openapi_url="/openapi.json" if _enable_docs else None,
    )

    _cors_origins = get_cors_origins(listener.db)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?$",
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Rack-Agent-Token"],
    )

    # 智慧型 GZip 壓縮：將 API JSON / JS / CSS 壓縮至 1/6~1/8 大小，並自動繞過 /embed/* 以維持 SSE 即時串流
    class _SmartGZipMiddleware:
        def __init__(self, asgi_app):
            self.raw_app = asgi_app
            self.gzip_app = GZipMiddleware(asgi_app, minimum_size=500, compresslevel=5)

        async def __call__(self, scope, receive, send):
            p = scope.get("path") or ""
            if scope["type"] == "http" and not p.startswith(("/embed/", "/api/ollama-pool/", "/api/kiosk/music/stream/", "/api/kiosk/music/video/")):
                await self.gzip_app(scope, receive, send)
            else:
                await self.raw_app(scope, receive, send)

    app.add_middleware(_SmartGZipMiddleware)

    # v12.0 有界滑動視窗 API 速率限制器（防爆破、防高耗能 AI / 掃描濫用，並防止 bucket 記憶體無限膨脹）
    _rate_buckets: dict = defaultdict(deque)
    _RATE_LIMITS = (
        ("/api/ai/generate", 20, 60),
        ("/api/ai/marketplace/deploy", 6, 60),
        ("/api/news/briefing/generate", 10, 60),
        ("/api/quant/backtest", 30, 60),
        ("/api/auth/login", 25, 60),
        ("/api/auth/2fa", 20, 60),
        ("/api/cs-grad/programs/scan", 6, 60),
        ("/api/cs-grad/ai/", 12, 60),
        ("/api/plugin-apps/net-diag/", 25, 60),
        ("/api/v80/honeypot/report", 10, 60),
    )

    @app.middleware("http")
    async def security_and_cache_middleware(request: Request, call_next):
        path = request.url.path
        client_ip = _extract_client_ip(request)

        # Layer 1 應用層防火牆：IP / CIDR 黑名單與防爆破即時攔截
        blocked_rec = listener.firewall.is_ip_blocked(client_ip)
        if blocked_rec:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": f"來源 IP ({client_ip}) 已被機櫃防火牆封鎖：{blocked_rec.get('reason', '安全策略攔截')}",
                    "firewall_blocked": True,
                },
            )

        # v12.0 有界速率限制保護 (429 Too Many Requests)
        if request.method == "POST":
            for prefix, max_req, win_s in _RATE_LIMITS:
                if path == prefix or path.startswith(prefix):
                    bkey = f"{client_ip}:{prefix}"
                    now_ts = time.time()
                    if len(_rate_buckets) > 4096:
                        stale_keys = [k for k, v in _rate_buckets.items() if not v or (now_ts - v[-1]) > 120.0]
                        for sk in stale_keys:
                            _rate_buckets.pop(sk, None)
                    dq = _rate_buckets[bkey]
                    while dq and (now_ts - dq[0]) > win_s:
                        dq.popleft()
                    if len(dq) >= max_req:
                        return JSONResponse(
                            status_code=429,
                            content={"detail": f"請求頻率過高，請於 {win_s} 秒後再試", "rate_limited": True},
                        )
                    dq.append(now_ts)
                    break

        # API 與工作台內嵌代理資安閘道：保護所有非公開 /api/* 與 /embed/* 端點
        if (path.startswith("/api/") or path.startswith("/embed/")) and path not in PUBLIC_API_PATHS and not path.startswith("/api/ollama-pool/"):
            # 僅當尚未完成首次開機設定時，開放 setup 掃描與完成端點
            if path in ("/api/setup/scan-lan", "/api/setup/complete") and not listener.db.is_setup_completed():
                pass
            elif path.startswith("/api/ota/bundle/") and request.method == "GET" and listener.ota.verify_agent_token_any(request.headers.get("X-Rack-Agent-Token", "")):
                pass
            elif (path.startswith("/api/kiosk/music/stream/") or path.startswith("/api/kiosk/music/video/")) and request.method in ("GET", "HEAD"):
                vid = path.rsplit("/", 1)[-1]
                exp_q = request.query_params.get("exp", "0")
                sig_q = request.query_params.get("sig", "")
                if not listener.kiosk_music.verify_stream_signature(vid, exp_q, sig_q):
                    return JSONResponse(status_code=403, content={"detail": "影音串流簽章無效或已過期"})
            else:
                claims = _verify_request_jwt(request, listener.db)
                if not claims:
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "未登入或登入憑證已過期，請重新登入", "setup_completed": listener.db.is_setup_completed()},
                    )
                request.state.user = claims
                rbac_err = _check_rbac_permission(claims.get("role", "admin"), request.method, path)
                if rbac_err:
                    return JSONResponse(status_code=403, content={"detail": rbac_err, "rbac_denied": True})

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if not path.startswith("/embed/") and "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob: https:; media-src 'self' blob:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                "connect-src 'self' ws: wss:; frame-src 'self'; object-src 'none'; frame-ancestors 'self'; base-uri 'self'"
            )
        if _is_https_request(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif path.startswith("/assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    app.state.listener = listener
    app.state.config = listener.config

    # 掛載模組化領域路由 (v3 Ops / Embed Proxy / Quant / Dev Studio / Firewall & News / System Admin & RBAC)
    app.include_router(create_v3_ops_router(listener, _extract_client_ip))
    app.include_router(create_plugin_router(listener))
    app.include_router(create_plugin_apps_router(listener))
    app.include_router(create_cs_grad_router(listener))
    app.include_router(create_v12_ops_router(listener))
    app.include_router(create_femme_bot_router(listener))
    app.include_router(create_kiosk_router(listener))
    app.include_router(create_embed_proxy_router(listener))
    app.include_router(create_quant_router(listener))
    app.include_router(create_devstudio_router(listener))
    app.include_router(create_firewall_news_router(listener, _extract_client_ip))
    app.include_router(create_system_admin_router(listener, _extract_client_ip))
    app.include_router(create_v43_v50_router(listener, _extract_client_ip))
    app.include_router(create_compute_pool_router(listener))
    app.include_router(create_v60_research_router(listener, _extract_client_ip))
    app.include_router(create_creative_studio_router(listener, _extract_client_ip))
    app.include_router(create_nas_admin_router(listener, _extract_client_ip))
    app.include_router(create_v80_router(listener, _extract_client_ip))
    app.include_router(create_github_trending_router(listener, _extract_client_ip))
    app.include_router(create_ai_watchdog_router(listener, _extract_client_ip))

    # ==========================================================================
    # 1. 健康檢查、首次開機設定精靈 (Onboarding Wizard) 與登入驗證 API
    # ==========================================================================
    # 若啟用零硬體 Demo 沙盒模式，自動初始化虛擬 6 節點與示範帳號
    if is_demo_mode():
        seed_demo_database(listener.db, legal_version=LEGAL_NOTICE_VERSION)

    @app.get("/api/health")
    def api_health():
        return {
            "ok": True,
            "version": listener.ota.get_local_version(),
            "setup_completed": listener.db.is_setup_completed(),
            "demo_mode": is_demo_mode(),
        }

    @app.get("/api/setup/status")
    def get_setup_status():
        lic = listener.get_license_status()
        return {
            "setup_completed": listener.db.is_setup_completed(),
            "has_users": listener.db.count_users() > 0,
            "rack_name": listener.db.get_meta("rack_name", "Rack Master 智慧機櫃"),
            "electricity_rate_twd": float(listener.db.get_meta("electricity_rate_twd", "3.5") or 3.5),
            "currency": listener.db.get_meta("currency", "TWD"),
            "version": listener.ota.get_local_version(),
            "edition": lic["edition"],
            "edition_label": lic["edition_label"],
            "legal_version": LEGAL_NOTICE_VERSION,
            "legal_accepted": listener.db.get_meta("legal_accepted_version", "") == LEGAL_NOTICE_VERSION,
            "legal_accepted_at": listener.db.get_meta("legal_accepted_at", ""),
            "demo_mode": is_demo_mode(),
        }

    @app.get("/api/legal/status")
    def get_legal_status():
        return {
            "version": LEGAL_NOTICE_VERSION,
            "license": "MIT License",
            "accepted": listener.db.get_meta("legal_accepted_version", "") == LEGAL_NOTICE_VERSION,
            "accepted_version": listener.db.get_meta("legal_accepted_version", ""),
            "accepted_at": listener.db.get_meta("legal_accepted_at", ""),
            "accepted_by": listener.db.get_meta("legal_accepted_by", ""),
        }

    @app.post("/api/legal/accept")
    def accept_legal_notice(request: Request):
        import datetime
        claims = getattr(request.state, "user", None) or {}
        who = claims.get("sub", "admin")
        now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        listener.db.set_meta("legal_accepted_version", LEGAL_NOTICE_VERSION)
        listener.db.set_meta("legal_accepted_at", now_iso)
        listener.db.set_meta("legal_accepted_by", who)
        return {
            "status": "accepted",
            "version": LEGAL_NOTICE_VERSION,
            "accepted": True,
            "accepted_at": now_iso,
            "accepted_by": who,
        }

    @app.post("/api/setup/scan-lan")
    async def setup_scan_lan(payload: dict = None):
        payload = payload or {}
        subnet = payload.get("subnet", "192.168.50")
        found = await listener.scan_subnet(subnet_prefix=subnet, port=9100)
        pending = await listener.registry.list_pending()
        return {"status": "completed", "subnet": subnet, "discovered": found, "pending": pending}

    @app.post("/api/setup/complete")
    async def complete_onboarding(payload: dict, request: Request, response: Response):
        if listener.db.is_setup_completed():
            raise HTTPException(status_code=403, detail="系統已完成初始化設定，禁止重複執行開機精靈")

        username = (payload.get("username") or "").strip()
        password = payload.get("password") or ""
        if len(username) < 2 or len(password) < 6:
            raise HTTPException(status_code=400, detail="管理員帳號至少 2 字元，密碼至少 6 字元")

        rack_name = (payload.get("rack_name") or "Rack Master 主機櫃").strip()
        rate = float(payload.get("electricity_rate_twd") or 3.5)
        license_key = (payload.get("license_key") or "").strip()

        listener.db.upsert_user(username, password, role="admin")
        listener.db.set_meta("rack_name", rack_name)
        listener.db.set_meta("electricity_rate_twd", str(rate))
        listener.db.upsert_rack("default", rack_name, payload.get("location", "機房"), 0)

        if license_key:
            lic_check = LicenseManager.verify_license_key(license_key)
            if lic_check.get("valid"):
                listener.db.set_meta("license_key", license_key)

        # 建立主控節點紀錄
        listener.db.upsert_device({
            "id": "master_pi",
            "rack_id": "default",
            "name": f"{rack_name} - Controller",
            "category": "中控",
            "type": "master",
            "driver": "master",
            "ip": "127.0.0.1",
            "port": 8080,
            "paired": 1,
            "sort_order": 0,
        })

        # 核准精靈中勾選的新設備
        for dev_id in (payload.get("approve_device_ids") or []):
            try:
                await listener.approve_pending_device(dev_id)
            except Exception as e:
                logger.warning(f"開機精靈核准節點 {dev_id} 略過: {e}")

        listener.db.set_meta("setup_completed", "true")
        if payload.get("legal_accepted", True):
            import datetime
            listener.db.set_meta("legal_accepted_version", LEGAL_NOTICE_VERSION)
            listener.db.set_meta("legal_accepted_at", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            listener.db.set_meta("legal_accepted_by", username)
        listener.reload_config()

        token = listener.db.security.issue_jwt(username, role="admin")
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            secure=_is_https_request(request),
            samesite="lax",
            max_age=86400 * 7,
        )
        return {
            "status": "completed",
            "access_token": token,
            "user": {"username": username, "role": "admin"},
            "license": listener.get_license_status(),
        }

    @app.post("/api/auth/login")
    def auth_login(payload: dict, request: Request, response: Response):
        username = (payload.get("username") or "").strip()
        password = payload.get("password") or ""
        client_ip = _extract_client_ip(request)
        user = listener.db.authenticate_user(username, password)
        if not user:
            bf = listener.firewall.record_login_failure(client_ip, username=username)
            listener.audit_2fa.record(username or "unknown", "login_failed", username, "failed", f"attempts={bf.get('attempts', 0)}", ip=client_ip)
            if bf.get("banned"):
                raise HTTPException(
                    status_code=403,
                    detail=f"連續登入失敗過多，您的 IP ({client_ip}) 已被防火牆自動封鎖 {bf.get('ban_minutes', 30)} 分鐘",
                )
            raise HTTPException(status_code=401, detail="帳號或密碼錯誤")

        # 選配 TOTP 兩步驟驗證 (僅當該帳號已啟用 2FA 時觸發)
        if listener.audit_2fa.is_2fa_enabled(user["username"]):
            totp_code = str(payload.get("totp_code") or "").strip()
            if not totp_code:
                return {"status": "requires_2fa", "requires_2fa": True, "username": user["username"]}
            if not listener.audit_2fa.verify_user_login_code(user["username"], totp_code):
                listener.audit_2fa.record(user["username"], "login_2fa_failed", user["username"], "failed", "驗證碼錯誤", ip=client_ip)
                raise HTTPException(status_code=401, detail="兩步驟動態驗證碼 (2FA) 錯誤或已過期")

        listener.firewall.record_login_success(client_ip)
        listener.audit_2fa.record(user["username"], "login_success", user["username"], "success", "管理員登入成功", ip=client_ip)
        token = listener.db.security.issue_jwt(
            user["username"], role=user["role"], token_version=user.get("token_version", 1)
        )
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            secure=_is_https_request(request),
            samesite="lax",
            max_age=86400 * 7,
        )
        return {
            "status": "authenticated",
            "access_token": token,
            "user": user,
            "license": listener.get_license_status(),
            "rack_name": listener.db.get_meta("rack_name", "Rack Master 智慧機櫃"),
        }

    @app.post("/api/auth/logout")
    def auth_logout(response: Response):
        response.delete_cookie(SESSION_COOKIE)
        return {"status": "logged_out"}

    @app.post("/api/auth/logout-all")
    def auth_logout_all(request: Request, response: Response):
        claims = getattr(request.state, "user", None) or {}
        uname = claims.get("sub", "")
        if uname:
            new_tv = listener.db.bump_user_token_version(uname)
            listener.audit_2fa.record(uname, "logout_all_devices", uname, "success", f"token_version={new_tv}", ip=_extract_client_ip(request))
        response.delete_cookie(SESSION_COOKIE)
        return {"status": "revoked_all", "message": "已撤銷此帳號所有裝置的登入憑證，請重新登入"}

    @app.get("/api/auth/me")
    def auth_me(request: Request):
        claims = getattr(request.state, "user", None) or {}
        return {
            "user": {"username": claims.get("sub", ""), "role": claims.get("role", "admin")},
            "license": listener.get_license_status(),
            "rack_name": listener.db.get_meta("rack_name", "Rack Master 智慧機櫃"),
        }

    @app.post("/api/auth/change-password")
    def auth_change_password(payload: dict, request: Request):
        claims = getattr(request.state, "user", {})
        username = claims.get("sub")
        old_pw = payload.get("old_password", "")
        new_pw = payload.get("new_password", "")
        if len(new_pw) < 6:
            raise HTTPException(status_code=400, detail="新密碼長度至少需 6 字元")
        if not listener.db.authenticate_user(username, old_pw):
            raise HTTPException(status_code=401, detail="目前密碼驗證失敗")
        listener.db.upsert_user(username, new_pw, role=claims.get("role", "admin"))
        return {"status": "success", "message": "管理員密碼已安全更新"}

    # ==========================================================================
    # 2. Open-Core 商業授權管理 API (Community vs. Pro)
    # ==========================================================================
    @app.get("/api/license/status")
    def get_license():
        return listener.get_license_status()

    @app.post("/api/license/activate")
    def activate_license(payload: dict):
        key = (payload.get("license_key") or "").strip()
        if payload.get("mode") == "community":
            listener.db.set_meta("license_key", "")
            return {"status": "switched", "license": listener.get_license_status()}
        if key == "DEMO-PRO" or payload.get("mode") == "pro_demo":
            key = LicenseManager.generate_pro_license(holder=payload.get("holder", "Rack Master Pro User"))
        res = LicenseManager.verify_license_key(key)
        if not res.get("valid"):
            raise HTTPException(status_code=400, detail=res.get("reason", "無效的授權碼"))
        listener.db.set_meta("license_key", key)
        return {"status": "activated", "license_key": key, "license": listener.get_license_status()}

    # ==========================================================================
    # 3. 節點安全配對 (Pending Approval) 與多機櫃 (Multi-Rack) API
    # ==========================================================================
    @app.get("/api/pairing/pending")
    async def list_pending_nodes():
        return {"pending": await listener.registry.list_pending()}

    @app.post("/api/pairing/approve/{device_id}")
    async def approve_node(device_id: str, payload: dict = None):
        try:
            return await listener.approve_pending_device(device_id, overrides=payload or {})
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e))

    @app.post("/api/pairing/reject/{device_id}")
    async def reject_node(device_id: str):
        await listener.registry.reject_pending(device_id)
        return {"status": "rejected", "device_id": device_id}

    @app.get("/api/racks")
    def get_racks():
        return {"racks": listener.db.list_racks()}

    @app.post("/api/racks")
    def save_rack(payload: dict):
        lic = listener.get_license_status()
        existing_racks = listener.db.list_racks()
        rack_id = (payload.get("id") or "").strip()
        if not rack_id:
            raise HTTPException(status_code=400, detail="缺少機櫃 ID")
        is_new = all(r["id"] != rack_id for r in existing_racks)
        if is_new and len(existing_racks) >= 1 and not lic["features"]["unlimited_nodes"]:
            raise HTTPException(status_code=403, detail="多機櫃分組管理 (Multi-Rack) 為 Pro 專業版專屬功能")
        listener.db.upsert_rack(rack_id, payload.get("name", rack_id), payload.get("location", ""), int(payload.get("sort_order", len(existing_racks))))
        return {"status": "success", "racks": listener.db.list_racks()}

    @app.delete("/api/racks/{rack_id}")
    def remove_rack(rack_id: str):
        try:
            listener.db.delete_rack(rack_id)
            return {"status": "deleted", "racks": listener.db.list_racks()}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ==========================================================================
    # 4. 通用網通插件目錄與即時連線測試 API
    # ==========================================================================
    @app.get("/api/plugins/catalog")
    def get_plugins_catalog():
        lic = listener.get_license_status()
        return {"plugins": PluginRegistry.list_catalog(is_pro=lic["is_pro"])}

    @app.post("/api/plugins/test")
    async def test_plugin_connection(payload: dict):
        driver_id = payload.get("driver", "snmp_generic")
        lic = listener.get_license_status()
        cat = {p["driver_id"]: p for p in PluginRegistry.list_catalog(is_pro=lic["is_pro"])}
        if driver_id not in cat:
            raise HTTPException(status_code=400, detail=f"未知驅動: {driver_id}")
        if not cat[driver_id]["available"]:
            raise HTTPException(status_code=403, detail=f"{cat[driver_id]['display_name']} 需啟用 Pro 專業版授權")
        drv = PluginRegistry.create_driver(driver_id, payload)
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, drv.test_connection)
        return res

    # ==========================================================================
    # 5. 既有設備、狀態、控制、夜間模式與外部整合 API (100% 向後相容)
    # ==========================================================================
    @app.get("/api/devices")
    async def get_devices():
        devices = listener.db.list_devices(include_secrets=False)
        if not devices:
            devices = await listener.registry.get_all_devices()
        master_pub = listener.db.get_service_config("master", include_secrets=False) or listener.config.get("master")
        return {"master": master_pub, "devices": devices, "racks": listener.db.list_racks()}

    @app.get("/api/status")
    async def get_status_snapshot():
        snap = await listener.get_latest_snapshot()
        snap["license"] = listener.get_license_status()
        snap["rack_name"] = listener.db.get_meta("rack_name", "Rack Master 智慧機櫃")
        snap["storage_ha"] = listener.v12_ops.get_storage_ha_status()
        if is_demo_mode():
            snap = build_demo_snapshot(snap)
        return snap

    @app.get("/api/ha/status")
    async def get_ha_status():
        return await listener.ha.get_status()

    @app.post("/api/ha/toggle")
    async def toggle_ha_entity(payload: dict):
        return await listener.ha.toggle_entity(payload.get("entity_id"), payload.get("state", "toggle"))

    @app.get("/api/ha/yaml-sensors", response_class=PlainTextResponse)
    def get_ha_yaml_sensors():
        return HomeAssistantService.get_ha_yaml_template()

    @app.get("/api/ha/compose", response_class=PlainTextResponse)
    def get_ha_compose():
        return HomeAssistantService.get_docker_compose_template()

    @app.get("/api/tailscale/status")
    async def get_tailscale_status():
        return await listener.tailscale.get_status()

    @app.post("/api/tailscale/{action}")
    async def control_tailscale(action: str, subnet: str = Query("192.168.1.0/24")):
        return await listener.tailscale.control(action=action, params={"subnet": subnet})

    @app.get("/api/pihole/summary")
    async def get_pihole_summary():
        return await listener.pihole.get_summary()

    @app.post("/api/pihole/{action}")
    async def control_pihole(action: str, duration: int = Query(0)):
        return await listener.pihole.control(action=action, duration=duration)

    @app.get("/api/pihole/compose", response_class=PlainTextResponse)
    def get_pihole_compose():
        return PiHoleService.get_docker_compose_template()

    @app.post("/api/discovery/scan")
    async def trigger_subnet_scan(subnet: str = Query("192.168.50")):
        asyncio.create_task(listener.scan_subnet(subnet_prefix=subnet, port=9100))
        return {"status": "scanning", "subnet": f"{subnet}.1 ~ 254"}

    @app.get("/api/nas/overview")
    async def get_nas_overview():
        data = await listener.get_latest_snapshot()
        return data.get("nas_overview", {})

    @app.post("/api/control/{device_id}/{action}")
    async def control_device(device_id: str, action: str, request: Request, payload: dict = None):
        actor = (getattr(request.state, "user", None) or {}).get("sub", "admin")
        if is_demo_mode():
            return {
                "status": "simulated",
                "demo_mode": True,
                "device_id": device_id,
                "action": action,
                "message": f"Demo 沙盒模式：已安全模擬 {device_id} 的 {action} 操作，不會異動真實硬體。",
            }
        try:
            res = await listener.execute_control(device_id, action, payload)
            listener.audit_2fa.record(actor, f"device_{action}", device_id, "success", str(payload or ""), ip=_extract_client_ip(request))
            return res
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            listener.audit_2fa.record(actor, f"device_{action}", device_id, "failed", str(e)[:120], ip=_extract_client_ip(request))
            raise HTTPException(status_code=502, detail=f"控制請求失敗: {str(e)}")

    @app.get("/api/night-mode/status")
    async def get_night_mode_status():
        snap = await listener.get_latest_snapshot()
        return listener.night_mode.get_status(snap.get("nodes"))

    @app.post("/api/night-mode/sleep")
    async def trigger_night_mode_sleep(payload: dict = None):
        payload = payload or {}
        snap = await listener.get_latest_snapshot()
        return await listener.night_mode.sleep_all(
            strategy=payload.get("strategy"),
            target_ids=payload.get("target_devices"),
            current_nodes=snap.get("nodes"),
            dry_run=bool(payload.get("dry_run", False)),
        )

    @app.post("/api/night-mode/wake")
    async def trigger_night_mode_wake(payload: dict = None):
        payload = payload or {}
        snap = await listener.get_latest_snapshot()
        return await listener.night_mode.wake_all(
            target_ids=payload.get("target_devices"),
            current_nodes=snap.get("nodes"),
            dry_run=bool(payload.get("dry_run", False)),
        )

    @app.post("/api/night-mode/settings")
    async def update_night_mode_settings(payload: dict):
        snap = await listener.get_latest_snapshot()
        updated = listener.night_mode.update_settings(payload or {})
        return {"status": "success", "night_mode": listener.night_mode.get_status(snap.get("nodes")) or updated}

    @app.get("/api/remote/rdp/{device_id}")
    async def download_rdp_file(device_id: str):
        device = listener.db.get_device(device_id, include_secrets=False) or await listener.registry.get_device(device_id)
        if not device and device_id != "master_pi":
            raise HTTPException(status_code=404, detail="設備不存在")
        host = device.get("ip") if device else detect_local_ip()
        username = device.get("ssh_user", "root") if device else detect_default_user()
        rdp_content = (
            f"full address:s:{host}:3389\nprompt for credentials:i:1\n"
            f"administrative session:i:1\nusername:s:{username}\nscreen mode id:i:2\nuse multimon:i:0\nsession bpp:i:32\n"
        )
        return PlainTextResponse(
            content=rdp_content,
            media_type="application/x-rdp",
            headers={"Content-Disposition": f"attachment; filename=remote-{device_id}.rdp"},
        )

    # ==========================================================================
    # 6. 一鍵邊緣 AI 應用市集與推論代理 API (v3 運維路由已移至 routers/v3_ops.py)
    # ==========================================================================
    @app.get("/api/ai/status")
    @app.get("/api/ai/marketplace")
    async def get_ai_marketplace(refresh: bool = Query(False)):
        snap = await listener.get_latest_snapshot()
        lic = listener.get_license_status()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None,
            listener.ai_marketplace.get_cached_status,
            snap.get("nodes"),
            lic["is_pro"],
            refresh,
        )

    @app.post("/api/ai/marketplace/deploy")
    async def deploy_ai_app(payload: dict):
        app_id = payload.get("app_id")
        target_id = payload.get("target_device_id")
        if not app_id or not target_id:
            raise HTTPException(status_code=400, detail="請指定 app_id 與 target_device_id")
        lic = listener.get_license_status()
        if app_id in ("openclaw", "faster_whisper") and not lic["is_pro"]:
            raise HTTPException(status_code=403, detail="此進階 AI 套件需啟用 Pro 專業版授權")
        try:
            return await listener.ai_marketplace.deploy_app(
                app_id=app_id,
                target_device_id=target_id,
                options=payload.get("options") or {},
                dry_run=bool(payload.get("dry_run", False)),
            )
        except (KeyError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ai/generate")
    async def ai_generate_proxy(payload: dict):
        snap = await listener.get_latest_snapshot()
        xavier_ip = find_node_ip(snap.get("nodes"), ("jetson_agx", "xavier", "ollama"), fallback=os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1"))
        model = payload.get("model", "qwen2.5:1.5b")
        prompt = payload.get("prompt", "你好")
        import httpx
        try:
            async with listener.compute_queue.acquire(
                kind="ai_chat",
                title=f"AI 對話推論 · {model}",
                stage="呼叫 Jetson Xavier Ollama 生成回覆",
                target_tab="ai",
                progress_pct=45,
            ):
                async with httpx.AsyncClient(timeout=120.0) as client:
                    resp = await client.post(
                        f"http://{xavier_ip}:11435/api/generate",
                        json={"model": model, "prompt": prompt, "stream": False},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        if isinstance(data, dict) and isinstance(data.get("response"), str):
                            from core.zh_traditional import to_traditional_tw
                            data["response"] = to_traditional_tw(data["response"])
                        return data
                    raise HTTPException(status_code=resp.status_code, detail=resp.text)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Ollama 推論失敗: {str(e)}")

    @app.post("/api/ai/pull")
    async def ai_pull_proxy(payload: dict):
        snap = await listener.get_latest_snapshot()
        xavier_ip = find_node_ip(snap.get("nodes"), ("jetson_agx", "xavier", "ollama"), fallback=os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1"))
        model_name = payload.get("name")
        if not model_name:
            raise HTTPException(status_code=400, detail="請指定模型名稱")

        async def _do_pull():
            import httpx
            try:
                async with httpx.AsyncClient(timeout=600.0) as client:
                    await client.post(f"http://{xavier_ip}:11435/api/pull", json={"name": model_name, "stream": False})
            except Exception as e:
                logger.error(f"Failed to pull model {model_name}: {e}")

        asyncio.create_task(_do_pull())
        return {"status": "pulling", "model": model_name, "message": f"模型 {model_name} 已開始在 {xavier_ip} 背景下載中"}

    # ==========================================================================
    # 7. 省電電費儀表板、SMART 主動推播告警與全機櫃批量 OTA 更新 API
    # ==========================================================================
    @app.get("/api/energy/report")
    async def get_energy_report(days: int = Query(30)):
        snap = await listener.get_latest_snapshot()
        report = listener.energy.get_report(live_snapshot=snap, days=days)
        lic = listener.get_license_status()
        report["pro_unlocked"] = lic["features"]["energy_cost_analytics"]
        return report

    @app.post("/api/energy/settings")
    def save_energy_settings(payload: dict):
        if "electricity_rate_twd" in payload:
            listener.db.set_meta("electricity_rate_twd", str(float(payload["electricity_rate_twd"])))
        if "currency" in payload:
            listener.db.set_meta("currency", str(payload["currency"]))
        if "rack_name" in payload:
            listener.db.set_meta("rack_name", str(payload["rack_name"]))
        return {"status": "success", "electricity_rate_twd": float(listener.db.get_meta("electricity_rate_twd", "3.5"))}

    @app.get("/api/alerts/overview")
    def get_alerts_overview():
        lic = listener.get_license_status()
        return {
            "pro_unlocked": lic["features"]["active_push_alerts"],
            "rules": listener.alerts.list_rules(),
            "channels": listener.alerts.list_channels(include_secrets=False),
            "events": listener.alerts.list_events(50),
            "silence": listener.alerts.get_silence_status(),
        }

    @app.post("/api/alerts/channels")
    def save_alert_channel(payload: dict):
        lic = listener.get_license_status()
        if not lic["features"]["active_push_alerts"]:
            raise HTTPException(status_code=403, detail="外部主動推播通道 (Telegram/LINE/Discord) 為 Pro 專業版專屬功能")
        cid = listener.alerts.upsert_channel(payload)
        return {"status": "saved", "id": cid, "channels": listener.alerts.list_channels(include_secrets=False)}

    @app.delete("/api/alerts/channels/{cid}")
    def delete_alert_channel(cid: str):
        listener.alerts.delete_channel(cid)
        return {"status": "deleted", "id": cid}

    @app.post("/api/alerts/channels/{cid}/test")
    def test_alert_channel(cid: str):
        try:
            return listener.alerts.test_channel(cid)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"測試推播失敗: {e}")

    @app.post("/api/alerts/rules/{rule_id}")
    def save_alert_rule(rule_id: str, payload: dict):
        listener.alerts.update_rule(rule_id, payload)
        return {"status": "updated", "rules": listener.alerts.list_rules()}

    @app.post("/api/alerts/acknowledge")
    def ack_alerts():
        listener.alerts.acknowledge_all()
        return {"status": "acknowledged"}

    @app.get("/api/security/hardening-status")
    def get_security_hardening_status():
        lic = listener.get_license_status()
        return {
            "ed25519_license_supported": bool(lic.get("ed25519_supported")),
            "license_signature_scheme": lic.get("signature_scheme", "none"),
            "strict_ed25519_mode": bool(lic.get("strict_ed25519")),
            "ota_ed25519_pubkey": listener.ota.signer.public_key_b64,
            "ssh_tofu_enabled": True,
            "ssh_pinned_hosts": list_pinned_hosts(listener.db),
            "safe_stdin_sudo": True,
            "owasp_headers_enabled": True,
            "cors_origins": get_cors_origins(listener.db),
        }

    @app.post("/api/security/ssh-pins/reset")
    async def reset_ssh_tofu_pin(payload: dict = None):
        host = str((payload or {}).get("host") or "").strip()
        if not host:
            raise HTTPException(status_code=400, detail="請指定要重置指紋的主機 IP 或名稱")
        removed = reset_host_fingerprint(listener.db, host)
        return {"status": "ok", "host": host, "removed": removed}

    @app.get("/api/ota/overview")
    async def get_ota_overview():
        snap = await listener.get_latest_snapshot()
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(None, listener.ota.get_fleet_overview, snap.get("nodes"))
        data["pro_unlocked"] = listener.get_license_status()["features"]["batch_ota_rollback"]
        return data

    @app.get("/api/ota/policy")
    def get_ota_policy():
        return listener.ota.get_policy()

    @app.post("/api/ota/policy")
    async def update_ota_policy(payload: dict = None):
        return listener.ota.update_policy(payload or {})

    @app.get("/api/ota/bundle/{dev_type}")
    def download_ota_bundle(dev_type: str):
        bundle = listener.ota.resolve_agent_bundle(dev_type)
        with open(bundle["path"], "rb") as f:
            raw = f.read()
        return Response(
            content=raw,
            media_type="text/x-python; charset=utf-8",
            headers={
                "X-Bundle-Version": bundle["version"],
                "X-Bundle-SHA256": bundle["sha256"],
                "X-Bundle-Signature": bundle.get("ed25519_sig", ""),
                "X-Bundle-PubKey": bundle.get("ed25519_pubkey", ""),
            },
        )

    @app.post("/api/ota/upgrade")
    async def trigger_ota_upgrade(payload: dict = None):
        payload = payload or {}
        target_ids = payload.get("target_ids")
        dry_run = bool(payload.get("dry_run", False))
        canary = bool(payload.get("canary", True))
        snap = await listener.get_latest_snapshot()
        live_nodes = snap.get("nodes") or {}
        lic = listener.get_license_status()
        if (not target_ids or len(target_ids) > 1) and not lic["features"]["batch_ota_rollback"]:
            raise HTTPException(status_code=403, detail="全機櫃一鍵批量 OTA 升級與自動回滾為 Pro 專業版專屬功能")
        if target_ids and len(target_ids) == 1:
            res = await listener.ota.upgrade_single_node(target_ids[0], dry_run=dry_run, live_nodes=live_nodes)
            return {"status": "completed", "results": [res]}
        return await listener.ota.batch_upgrade(
            target_ids=target_ids,
            dry_run=dry_run,
            canary=canary,
            live_nodes=live_nodes,
            compute_queue=listener.compute_queue,
            quant=listener.quant,
            respect_busy=bool(payload.get("respect_busy", False)),
        )

    # ==========================================================================
    # 8. 受保護的即時 WebSocket 串流與加密憑證庫 Web SSH 橋接
    #    (註：Quant / Dev Studio / Firewall / News / RBAC 均已拆分為獨立領域路由)
    # ==========================================================================
    @app.websocket("/ws/rack")
    async def websocket_rack_stream(websocket: WebSocket):
        claims = _verify_ws_jwt(websocket, listener.db)
        if not claims or claims.get("role", "admin") not in ("admin", "operator"):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        interval = listener.config.get("server", {}).get("refresh_interval", 2.0)
        try:
            while True:
                data = await listener.get_latest_snapshot()
                data["license"] = listener.get_license_status()
                if is_demo_mode():
                    data = build_demo_snapshot(data)
                await websocket.send_json(data)
                await asyncio.sleep(interval)
        except (WebSocketDisconnect, Exception):
            pass

    @app.websocket("/ws/ssh/{device_id}")
    async def websocket_ssh_terminal(
        websocket: WebSocket,
        device_id: str,
        username: str = Query(""),
        cols: int = Query(100),
        rows: int = Query(30),
    ):
        claims = _verify_ws_jwt(websocket, listener.db)
        if not claims or claims.get("role", "") != "admin":
            await websocket.close(code=1008)
            return

        dev = listener.db.get_device(device_id, include_secrets=True) or await listener.registry.get_device(device_id)
        if device_id == "master_pi":
            master_sec = listener.db.get_service_config("master", include_secrets=True)
            target_ip = "127.0.0.1"
            eff_user = username if (username and username != "root") else (master_sec.get("ssh_user") or (dev or {}).get("ssh_user") or detect_default_user())
            eff_pass = master_sec.get("ssh_pass") or (dev or {}).get("ssh_pass") or ""
        else:
            if not dev:
                await websocket.accept()
                await websocket.send_text(f"\r\n\x1b[31m[錯誤]: 找不到設備 {device_id}\x1b[0m\r\n")
                await websocket.close()
                return
            target_ip = dev.get("ip")
            eff_user = username if (username and username != "root") else dev.get("ssh_user", "root")
            eff_pass = dev.get("ssh_pass", "")

        await SSHWebBridge.handle_ssh_session(
            websocket=websocket,
            host=target_ip,
            port=22,
            username=eff_user,
            password=eff_pass,
            cols=cols,
            rows=rows,
        )

    # ==========================================================================
    # 9. 加密設備管理與服務設定 API (全部寫入加密 SQLite，不再明文落地 YAML)
    # ==========================================================================
    @app.get("/api/settings")
    async def get_settings():
        return {
            "rack_name": listener.db.get_meta("rack_name", "Rack Master 智慧機櫃"),
            "electricity_rate_twd": float(listener.db.get_meta("electricity_rate_twd", "3.5") or 3.5),
            "racks": listener.db.list_racks(),
            "devices": listener.db.list_devices(include_secrets=False),
            "pending_devices": await listener.registry.list_pending(),
            "plugins": PluginRegistry.list_catalog(is_pro=listener.get_license_status()["is_pro"]),
            "services": {
                "switch": listener.db.get_service_config("switch", include_secrets=False),
                "router": listener.db.get_service_config("router", include_secrets=False),
                "homeassistant": listener.db.get_service_config("homeassistant", include_secrets=False),
                "pihole": listener.db.get_service_config("pihole", include_secrets=False),
            },
        }

    @app.get("/api/switch/{device_id}/port-labels")
    async def get_switch_port_labels(device_id: str):
        return {"device_id": device_id, "labels": listener.get_switch_port_labels(device_id)}

    @app.post("/api/switch/{device_id}/port-labels")
    async def update_switch_port_labels(device_id: str, payload: dict, request: Request):
        user = getattr(request.state, "user", None) or {}
        if user.get("role", "admin") not in ("admin", "operator"):
            raise HTTPException(status_code=403, detail="權限不足（需 operator 以上角色）")
        labels = listener.set_switch_port_labels(
            device_id=device_id,
            port=payload.get("port"),
            label=payload.get("label"),
            labels=payload.get("labels"),
        )
        listener.audit_2fa.record(
            action="switch_port_label",
            actor=user.get("username", "admin"),
            ip=request.client.host if request.client else "",
            target=f"{device_id}:P{payload.get('port', '*')}",
            detail=f"更新交換機端口裝置名稱 -> {payload.get('label') or '(清除/批次)'}",
        )
        return {"ok": True, "device_id": device_id, "labels": labels}

    @app.post("/api/settings/device")
    async def add_or_update_device(payload: dict):
        device_id = (payload.get("id") or "").strip()
        if not device_id or not payload.get("name") or not payload.get("ip"):
            raise HTTPException(status_code=400, detail="缺少必要欄位 (id, name, ip)")

        existing = listener.db.get_device(device_id, include_secrets=False)
        lic = listener.get_license_status()
        if not existing:
            cur_count = len(listener.db.list_devices(include_secrets=False))
            if cur_count >= lic["node_limit"]:
                raise HTTPException(status_code=403, detail=f"Community 社群版上限為 {lic['node_limit']} 台設備，請升級 Pro 版")

        dev_record = {
            "id": device_id,
            "rack_id": payload.get("rack_id", (existing or {}).get("rack_id", "default")),
            "name": payload.get("name"),
            "hostname": payload.get("hostname", (existing or {}).get("hostname", "")),
            "ip": payload.get("ip"),
            "port": int(payload.get("port", 9100)),
            "mac": payload.get("mac", (existing or {}).get("mac", "")),
            "gpio_pin": payload.get("gpio_pin"),
            "category": payload.get("category", "節點"),
            "type": payload.get("type", "universal_agent"),
            "driver": payload.get("driver", "agent"),
            "ssh_user": payload.get("ssh_user", "root"),
            "ssh_pass": payload.get("ssh_pass"),
            "agent_token": payload.get("agent_token"),
            "extra_config": payload.get("extra_config"),
            "ephemeral": payload.get("ephemeral"),
            "suppress_offline_alert": payload.get("suppress_offline_alert"),
            "compute_pool_enabled": payload.get("compute_pool_enabled"),
            "ollama_port": payload.get("ollama_port"),
            "paired": 1,
        }
        listener.db.upsert_device(dev_record)
        listener.reload_config()
        full_dev = listener.db.get_device(device_id, include_secrets=True)
        await listener.registry.add_or_update(full_dev)
        return {
            "status": "success",
            "device": listener.db.get_device(device_id, include_secrets=False),
            "action": "updated" if existing else "added",
        }

    @app.delete("/api/settings/device/{device_id}")
    async def remove_device(device_id: str):
        listener.db.delete_device(device_id)
        listener.reload_config()
        await listener.registry.remove_device(device_id)
        return {"status": "deleted", "id": device_id}

    @app.post("/api/settings/devices/reorder")
    async def reorder_devices(payload: dict):
        order_ids = payload.get("order", [])
        if not isinstance(order_ids, list):
            raise HTTPException(status_code=400, detail="order 必須為字串列表")

        listener.db.reorder_devices(order_ids)
        await listener.registry.reorder_devices(order_ids)
        listener.reload_config()

        if listener._latest_snapshot and "nodes" in listener._latest_snapshot:
            raw_nodes = listener._latest_snapshot["nodes"]
            new_nodes = {did: raw_nodes[did] for did in order_ids if did in raw_nodes}
            for did, node in raw_nodes.items():
                if did not in new_nodes:
                    new_nodes[did] = node
            listener._latest_snapshot["nodes"] = new_nodes

        return {
            "status": "success",
            "message": "設備順序已加密保存至 SQLite",
            "order": [d["id"] for d in listener.db.list_devices(include_secrets=False)],
        }

    @app.post("/api/settings/services")
    async def save_services(payload: dict):
        if "switch" in payload:
            sw = dict(payload["switch"])
            pw = sw.pop("password", None)
            comm = sw.pop("community", None)
            en = sw.pop("enabled", True)
            listener.db.set_service_config("switch", en, sw, {"password": pw, "community": comm})
        if "router" in payload:
            rt = dict(payload["router"])
            pw = rt.pop("password", None)
            en = rt.pop("enabled", True)
            listener.db.set_service_config("router", en, rt, {"password": pw})
        if "homeassistant" in payload:
            ha = dict(payload["homeassistant"])
            tok = ha.pop("access_token", None)
            en = ha.pop("enabled", True)
            listener.db.set_service_config("homeassistant", en, ha, {"access_token": tok})
        if "pihole" in payload:
            ph = dict(payload["pihole"])
            tok = ph.pop("api_token", None)
            en = ph.pop("enabled", True)
            listener.db.set_service_config("pihole", en, ph, {"api_token": tok})

        listener.reload_config()
        return {"status": "success", "message": "外部整合服務設定已加密儲存並立即生效"}

    # ==========================================================================
    # 10. 系統版本與主控自我更新 API
    # ==========================================================================
    @app.get("/api/system/version")
    async def get_system_version():
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        commit, commit_date, commit_msg, branch = "v2.0.0", "", "Rack Master v2.0 Open-Core", "product-v2"
        try:
            res = subprocess.run(
                ["git", "log", "-1", "--format=%h|%cd|%s", "--date=short"],
                cwd=repo_root, capture_output=True, text=True, timeout=3,
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = res.stdout.strip().split("|", 2)
                commit = parts[0]
                if len(parts) > 1:
                    commit_date = parts[1]
                if len(parts) > 2:
                    commit_msg = parts[2]
            b_res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, capture_output=True, text=True, timeout=2)
            if b_res.returncode == 0 and b_res.stdout.strip():
                branch = b_res.stdout.strip()
        except Exception:
            pass

        return {
            "version": listener.ota.get_local_version(),
            "commit": commit,
            "date": commit_date,
            "message": commit_msg,
            "branch": branch,
            "edition": listener.get_license_status()["edition"],
            "repo_url": "https://github.com/Nono0325/Nono-switch",
            "mdns_url": "http://rackmaster.local:8080",
            "install_master_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash",
            "update_master_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash",
            "install_agent_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash",
            "update_agent_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update-agent.sh | bash",
        }

    @app.post("/api/system/update")
    async def trigger_system_update():
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        update_script = os.path.join(repo_root, "update.sh")
        if os.path.exists(update_script) and platform.system().lower() != "windows":
            log_fp = open("/tmp/rack_master_update.log", "ab")
            subprocess.Popen(
                ["nohup", "bash", update_script],
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                cwd=repo_root,
            )
            return {"status": "success", "message": "已觸發主控端平滑更新！您的加密資料庫 master/data/rackmaster.db 將完整保留。"}
        return {"status": "success", "message": f"目前版本 v{listener.ota.get_local_version()} 已處於最新開發狀態"}

    @app.get("/api/tunnel/nodes")
    def list_remote_tunnel_nodes():
        return {"nodes": listener.remote_tunnel.list_nodes()}

    @app.post("/api/tunnel/nodes")
    async def create_remote_tunnel_node(request: Request, payload: dict = None):
        try:
            origin = (request.headers.get("origin") or "").strip()
            if not origin:
                scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
                host = request.headers.get("host") or ""
                if host:
                    origin = f"{scheme}://{host}"
            node = listener.remote_tunnel.create_node(payload or {}, default_public_url=origin)
            return {"status": "ok", "node": node}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/tunnel/nodes/{node_id}/rotate")
    def rotate_remote_tunnel_token(node_id: str):
        try:
            node = listener.remote_tunnel.rotate_token(node_id)
            return {"status": "ok", "node": node}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.delete("/api/tunnel/nodes/{node_id}")
    async def delete_remote_tunnel_node(node_id: str):
        ok = await listener.remote_tunnel.delete_node(node_id)
        if not ok:
            raise HTTPException(status_code=404, detail="找不到指定的遠端通道節點")
        return {"status": "ok", "deleted": node_id}

    @app.get("/api/tunnel/nodes/{node_id}/package.zip")
    def download_remote_tunnel_package(node_id: str, request: Request):
        try:
            scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
            host = request.headers.get("host") or ""
            fallback_url = f"{scheme}://{host}" if host else ""
            raw_zip, filename = listener.remote_tunnel.build_client_package_zip(node_id, fallback_public_url=fallback_url)
            return Response(
                content=raw_zip,
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Cache-Control": "no-store",
                },
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/tunnel/nodes/{node_id}/screen.jpg")
    async def proxy_remote_tunnel_screen(node_id: str):
        nodes = listener.remote_tunnel._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg:
            raise HTTPException(status_code=404, detail="找不到指定的遠端節點")
        sess = listener.remote_tunnel._sessions.get(node_id)
        if not sess or sess.closed:
            raise HTTPException(status_code=503, detail="遠端節點目前離線")
        token = listener.db.security.decrypt_secret(cfg.get("token_enc") or "")
        port = int(cfg["agent_proxy_port"])
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
                r = await client.get(
                    f"http://127.0.0.1:{port}/api/remote/screen.jpg",
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return Response(content=r.content, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端畫面擷取失敗：{e}")

    @app.post("/api/tunnel/nodes/{node_id}/exec")
    async def proxy_remote_tunnel_exec(node_id: str, payload: dict = None):
        nodes = listener.remote_tunnel._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg:
            raise HTTPException(status_code=404, detail="找不到指定的遠端節點")
        sess = listener.remote_tunnel._sessions.get(node_id)
        if not sess or sess.closed:
            raise HTTPException(status_code=503, detail="遠端節點目前離線")
        token = listener.db.security.decrypt_secret(cfg.get("token_enc") or "")
        port = int(cfg["agent_proxy_port"])
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=40.0) as client:
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/exec",
                    json=payload or {},
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return r.json()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端指令執行失敗：{e}")

    @app.post("/api/tunnel/nodes/{node_id}/lock-screen")
    async def proxy_remote_tunnel_lock_screen(node_id: str):
        nodes = listener.remote_tunnel._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg:
            raise HTTPException(status_code=404, detail="找不到指定的遠端節點")
        sess = listener.remote_tunnel._sessions.get(node_id)
        if not sess or sess.closed:
            raise HTTPException(status_code=503, detail="遠端節點目前離線")
        token = listener.db.security.decrypt_secret(cfg.get("token_enc") or "")
        port = int(cfg["agent_proxy_port"])
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
                # 優先嘗試專用 lock-screen 端點，若為舊版 Agent 則自動降級走已授權的 exec 呼叫原生 LockWorkStation
                r = await client.post(
                    f"http://127.0.0.1:{port}/api/remote/lock-screen",
                    headers={"X-Rack-Agent-Token": token},
                )
                if r.status_code == 404:
                    r = await client.post(
                        f"http://127.0.0.1:{port}/api/remote/exec",
                        json={"command": "rundll32.exe user32.dll,LockWorkStation", "timeout": 10},
                        headers={"X-Rack-Agent-Token": token},
                    )
                if r.status_code >= 400:
                    raise HTTPException(status_code=502, detail=r.text[:200])
                return {"status": "locked", "node_id": node_id, "name": cfg.get("name") or node_id}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"遠端鎖屏失敗：{e}")

    @app.websocket("/api/tunnel/ws")
    async def remote_tunnel_websocket(websocket: WebSocket):
        direct_host = (websocket.client.host if websocket.client else "") or ""
        client_ip = direct_host
        if _is_trusted_proxy(direct_host):
            cf_ip = (websocket.headers.get("cf-connecting-ip") or "").strip()
            xff = (websocket.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            client_ip = cf_ip or xff or direct_host
        if listener.firewall.is_ip_blocked(client_ip):
            await websocket.close(code=1008)
            return
        await listener.remote_tunnel.handle_tunnel_ws(
            websocket,
            client_ip=client_ip,
            on_auth_fail=lambda ip, nid: listener.firewall.record_login_failure(ip, username=f"tunnel:{nid or 'unknown'}"),
            on_auth_ok=lambda ip: listener.firewall.record_login_success(ip),
        )

    # --- 公開靜態政策頁 (/privacy, /terms — 免登入，供 Google OAuth 同意畫面連結使用) ---
    def _render_editorial_legal_page(title: str, subtitle: str, body_html: str) -> HTMLResponse:
        rack_title = _html.escape(str(listener.db.get_meta("rack_name") or "Rack Master"))
        ver = _html.escape(str(listener.ota.get_local_version()))
        doc = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_html.escape(title)} · {rack_title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 48px 20px; background: #F8F9FA; color: #111827;
      font-family: -apple-system, BlinkMacSystemFont, "Noto Sans TC", "Segoe UI", sans-serif;
      line-height: 1.75; -webkit-font-smoothing: antialiased;
    }}
    .wrap {{
      max-width: 720px; margin: 0 auto; background: #FFFFFF;
      border: 1px solid #E5E7EB; border-radius: 8px; padding: 40px 36px;
    }}
    .eyebrow {{
      font-size: 11px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      color: #6B7280; letter-spacing: 0.12em; text-transform: uppercase;
    }}
    h1 {{ font-size: 24px; font-weight: 600; margin: 8px 0 6px 0; letter-spacing: -0.02em; }}
    .sub {{ font-size: 13px; color: #4B5563; margin: 0 0 28px 0; padding-bottom: 20px; border-bottom: 1px solid #E5E7EB; }}
    h2 {{ font-size: 15px; font-weight: 600; margin: 26px 0 8px 0; color: #111827; }}
    p, li {{ font-size: 14px; color: #374151; margin: 0 0 10px 0; }}
    ul {{ padding-left: 20px; margin: 0 0 12px 0; }}
    a {{ color: #111827; text-underline-offset: 3px; }}
    .foot {{
      margin-top: 32px; padding-top: 18px; border-top: 1px solid #E5E7EB;
      display: flex; justify-content: space-between; flex-wrap: wrap; gap: 12px;
      font-size: 12px; color: #6B7280;
    }}
  </style>
</head>
<body>
  <main class="wrap">
    <div class="eyebrow">{rack_title} · v{ver}</div>
    <h1>{_html.escape(title)}</h1>
    <p class="sub">{_html.escape(subtitle)}</p>
    {body_html}
    <footer class="foot">
      <span>{rack_title} (Self-Hosted Private Instance)</span>
      <span><a href="/">返回首頁</a> · <a href="/privacy">隱私權政策</a> · <a href="/terms">服務條款</a></span>
    </footer>
  </main>
</body>
</html>"""
        return HTMLResponse(content=doc, headers={"Cache-Control": "public, max-age=300"})

    @app.get("/showcase", response_class=HTMLResponse)
    @app.get("/showcase/", response_class=HTMLResponse)
    def public_product_showcase():
        body = """
        <h2>核心能力總覽</h2>
        <ul>
          <li><strong>跨平台異質算力池</strong>：整合 Raspberry Pi 4、Jetson AGX Xavier、桌機 RTX GPU 與異地電腦（內建免 VPN WSS 反向加密通道），單一 <code>/api/ollama-pool</code> 智慧調度與批次佇列。</li>
          <li><strong>企業級本機資安</strong>：AES-GCM 加密 Vault、RBAC 最小權限角色、Layer 1 自動封鎖防火牆、2FA 與雙 SD 熱備援鏡像。</li>
          <li><strong>極簡編輯風全端工作台</strong>：硬體遙測、OKX 量化風控與期現套利雷達、NAS 私有雲與 Restic/R2 3-2-1 備份、iOS 12 舊機床頭終端與智慧音箱中控。</li>
        </ul>
        <h2>Open-Core 社群版 vs Pro 專業版</h2>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin:12px 0 18px 0;">
          <thead>
            <tr style="border-bottom:1px solid #111827;text-align:left;">
              <th style="padding:8px 6px;">功能項目</th>
              <th style="padding:8px 6px;">Community 開源版（免費）</th>
              <th style="padding:8px 6px;">Pro 專業版（離線買斷授權）</th>
            </tr>
          </thead>
          <tbody>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">單機櫃監控與彈性 Ollama 算力池</td><td style="padding:8px 6px;">支援（上限 8 節點）</td><td style="padding:8px 6px;">無節點與多機櫃上限</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">外網免 VPN 反向加密通道與遠端畫面</td><td style="padding:8px 6px;">單節點基礎支援</td><td style="padding:8px 6px;">多異地節點＋跨節點批次排程</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">全機櫃一鍵批量 OTA 升級與自動回滾</td><td style="padding:8px 6px;">單台手動更新</td><td style="padding:8px 6px;">支援 Canary 灰階＋自動回滾</td></tr>
            <tr style="border-bottom:1px solid #E5E7EB;"><td style="padding:8px 6px;">主動推播告警與合規稽核報表</td><td style="padding:8px 6px;">站內紀錄</td><td style="padding:8px 6px;">完整外部推播＋定期備援演練</td></tr>
          </tbody>
        </table>
        <h2>一鍵部署（MIT Open Source）</h2>
        <p style="font-family:ui-monospace,Consolas,monospace;font-size:12px;background:#F8F9FA;border:1px solid #E5E7EB;border-radius:6px;padding:10px 12px;overflow-x:auto;">curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash</p>
        <p>開源專案位置：<a href="https://github.com/Nono0325/Nono-switch" target="_blank" rel="noopener">github.com/Nono0325/Nono-switch</a>。所有 Pro 授權金鑰採 100% 離線非對稱簽章驗證，無雲端追蹤、無訂閱綁架。</p>
        """
        return _render_editorial_legal_page(
            "Rack Master · Modular Edge AI & Rack OS",
            "把樹莓派、Jetson 與閒置電腦整合成極簡、安全、可自架的邊緣 AI 算力與機櫃作業系統。",
            body,
        )

    @app.get("/about", response_class=HTMLResponse)
    @app.get("/about/", response_class=HTMLResponse)
    def public_app_about():
        body = """
        <h2>應用程式用途說明 (Application Purpose)</h2>
        <p>本系統為個人自建之家庭伺服器與機櫃管理平台（Rack Master / Home Assistant Private Companion），部署於擁有者自有之樹莓派與區域網路設備，用於硬體監控、智慧家庭控制與自有裝置之個人音樂播放整合。</p>
        <h2>Google OAuth 2.0 與 YouTube API 整合說明</h2>
        <ul>
          <li>本應用程式僅在擁有者主動完成 Google OAuth 2.0 授權後，使用唯讀權限讀取擁有者本人的 YouTube / YouTube Music 按讚清單與個人歌單，以便於家用區域網路內之自有裝置（如床頭控制終端與客廳音箱）同步顯示與播放。</li>
          <li>本應用程式不向公眾開放註冊、不收集第三方使用者資料，且嚴格遵守 Google API Services User Data Policy（含 Limited Use 規範）。</li>
        </ul>
        <h2>About This Application (English)</h2>
        <p>This is a private, self-hosted homelab and smart-home companion application operated solely by its owner on local hardware. When authorized via Google OAuth 2.0, it reads the owner's own YouTube / YouTube Music liked tracks and personal playlists for playback on local household devices. It does not offer public accounts, does not collect third-party user data, and strictly complies with the Google API Services User Data Policy (Limited Use).</p>
        <p>Review our <a href="/privacy">Privacy Policy (隱私權政策)</a> and <a href="/terms">Terms of Service (服務條款)</a> for full details on local AES-GCM credential storage and one-click revocation.</p>
        """
        return _render_editorial_legal_page(
            "Home Assistant · 應用程式簡介",
            "私人自建家庭機櫃與個人音樂整合系統之公開說明頁。",
            body,
        )

    @app.get("/privacy", response_class=HTMLResponse)
    @app.get("/privacy/", response_class=HTMLResponse)
    def public_privacy_policy():
        body = """
        <h2>1. 適用範圍與部署模式</h2>
        <p>本系統為私人自建部署之機櫃與家庭伺服器管理介面（Self-Hosted），所有運算、資料庫與設定皆保存於系統擁有者自有硬體中，不對不特定公眾提供雲端代管服務。</p>
        <h2>2. Google API 與 YouTube 資料使用說明</h2>
        <ul>
          <li>本系統僅在系統擁有者主動完成 Google OAuth 2.0 授權後，透過 YouTube Data API 讀取該帳號之個人化音樂推薦、按讚曲目與播放清單，以便於區域網路內自有裝置播放與同步顯示。</li>
          <li>本系統嚴格遵守 <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noopener">Google API Services User Data Policy</a>（含 Limited Use 規範），不將任何 Google 使用者資料用於廣告投放、第三方分析、資料轉售或模型訓練。</li>
        </ul>
        <h2>3. 資料儲存、加密與存取控制</h2>
        <p>所有 OAuth 權杖（Access Token / Refresh Token）與系統憑證皆以 AES-GCM 加密儲存於本機 SQLite Vault 資料庫中，並受 JWT 與最小權限角色控管（RBAC）保護，絕不以明文傳輸或分享予第三方。</p>
        <h2>4. 資料刪除與權限撤銷</h2>
        <p>您可隨時透過下列任一方式立即撤銷授權並刪除本機保存之憑證：</p>
        <ul>
          <li>在系統內「YouTube Music 沉浸音樂 → Google 帳號」點擊「解除綁定」，立即清除本機加密憑證。</li>
          <li>前往 <a href="https://myaccount.google.com/permissions" target="_blank" rel="noopener">Google 帳戶安全性與第三方存取權</a> 移除本應用程式授權。</li>
        </ul>
        <h2>Privacy Policy Summary (English)</h2>
        <p>This is a private self-hosted homelab dashboard operated solely by its owner. Google OAuth credentials are encrypted locally using AES-GCM to read the owner's personal YouTube Music library and playlists on local devices. No user data is sold, shared with third parties, or used for advertising. Access may be revoked at any time inside the dashboard or via Google Account Permissions.</p>
        """
        return _render_editorial_legal_page(
            "隱私權政策 (Privacy Policy)",
            "說明本自建系統如何保護本機資料與 Google OAuth 2.0 授權權杖。",
            body,
        )

    @app.get("/terms", response_class=HTMLResponse)
    @app.get("/terms/", response_class=HTMLResponse)
    def public_terms_of_service():
        body = """
        <h2>1. 服務性質</h2>
        <p>本系統為開源（MIT License）且由使用者自行架設於自有設備之機櫃與家庭伺服器管理工具，僅限系統擁有者與其授權之個人裝置存取使用。</p>
        <h2>2. 第三方平台規範</h2>
        <p>使用本系統連結 Google / YouTube 服務時，使用者應同時遵守 <a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener">YouTube 服務條款</a> 與 Google 相關使用規範，不得將本系統用於未經授權之自動化抓取或商業再散播。</p>
        <h2>3. 系統運作與免責聲明</h2>
        <ul>
          <li>本系統所有硬體監控、電源排程與量化工具均依現狀（AS IS）提供，僅供個人設備管理與研究用途，不構成任何形式之財務或投資建議。</li>
          <li>系統擁有者應自行妥善保管管理員密碼、API 金鑰與備援硬體，並對自有網路與操作行為負責。</li>
        </ul>
        <h2>Terms of Service Summary (English)</h2>
        <p>This self-hosted dashboard is provided under the MIT License on an "AS IS" basis for private, authorized hardware management only. Integrations with Google/YouTube services are subject to YouTube's Terms of Service. Nothing in this software constitutes financial or investment advice.</p>
        """
        return _render_editorial_legal_page(
            "服務條款 (Terms of Service)",
            "本自建系統之授權範圍、第三方平台遵守義務與免責說明。",
            body,
        )

    # --- 靜態網頁託管 (100% 離線內嵌資源之 Vite + Vue 3 儀表板) ---
    static_dir = os.path.join(os.path.dirname(__file__), "static")
    if os.path.exists(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    _listener = RackListener()
    server_app = create_app(_listener)
    nas_portal_app = create_nas_portal_app(_listener)
    port = int(os.environ.get("RACKMASTER_PORT", "8080"))
    nas_port = int(os.environ.get("RACKMASTER_NAS_PORT") or _listener.nas_portal.get_settings().get("port") or 8090)

    async def _serve_dual():
        cfg_main = uvicorn.Config(server_app, host="0.0.0.0", port=port)
        cfg_nas = uvicorn.Config(nas_portal_app, host="0.0.0.0", port=nas_port)
        srv_main = uvicorn.Server(cfg_main)
        srv_nas = uvicorn.Server(cfg_nas)
        logger.info("Rack Master Admin (:%s) + Standalone Cloud NAS Portal (:%s) starting...", port, nas_port)
        await asyncio.gather(srv_main.serve(), srv_nas.serve())

    asyncio.run(_serve_dual())
