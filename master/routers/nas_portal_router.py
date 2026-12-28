# ==============================================================================
#  Rack Master v7.0 - 雙面隔離 NAS API 路由 (Admin Control :8080 + Standalone Portal :8090)
#    1. create_nas_admin_router(listener, extract_ip) -> 掛載於 :8080 機櫃管理網頁
#    2. create_nas_portal_app(listener)               -> 獨立運行於 :8090 商業級個人雲端 NAS 網頁
# ==============================================================================

import os
import re
import time
import mimetypes
from collections import defaultdict, deque
from typing import Callable, Optional
from urllib.parse import quote
from fastapi import FastAPI, APIRouter, HTTPException, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

NAS_COOKIE_NAME = "rm_nas_session"
NAS_REFRESH_COOKIE = "rm_nas_refresh"
UNSAFE_INLINE_MIMES = {
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "application/javascript",
    "text/javascript",
    "application/xml",
    "text/xml",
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


def _extract_ip(request: Request) -> str:
    direct_host = (request.client.host if request.client else "") or ""
    if _is_trusted_proxy(direct_host):
        for h in ("CF-Connecting-IP", "X-Real-IP", "X-Forwarded-For"):
            val = (request.headers.get(h) or "").split(",")[0].strip()
            if val:
                return val
    return direct_host


def _is_https(request: Request) -> bool:
    direct_host = (request.client.host if request.client else "") or ""
    if _is_trusted_proxy(direct_host):
        if (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower() == "https":
            return True
        if '"https"' in (request.headers.get("CF-Visitor") or "").lower():
            return True
    return request.url.scheme == "https"


# ==============================================================================
# 1. 機櫃管理網頁 (:8080) 集中控管路由 (/api/nas-admin/*)
# ==============================================================================
def create_nas_admin_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    def _actor(request: Request) -> str:
        return (getattr(request.state, "user", None) or {}).get("sub", "admin")

    def _require_admin(request: Request):
        role = (getattr(request.state, "user", None) or {}).get("role", "admin")
        if role != "admin":
            raise HTTPException(status_code=403, detail="僅限機櫃系統管理員 (admin) 操作")

    @router.get("/api/nas-admin/overview")
    async def nas_admin_overview():
        return await listener.nas_portal.get_admin_overview()

    @router.get("/api/nas-admin/disks")
    async def nas_admin_disks(smart: bool = Query(False)):
        return await listener.nas_portal.scan_cluster_disks(include_smart=smart)

    @router.post("/api/nas-admin/disks/mount")
    async def nas_admin_mount_disk(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            return await listener.nas_portal.mount_cluster_disk(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/api/nas-admin/disks/unmount")
    async def nas_admin_unmount_disk(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            return await listener.nas_portal.unmount_cluster_disk(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/api/nas-admin/disks/format")
    async def nas_admin_format_disk(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            return await listener.nas_portal.format_cluster_disk(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # --- 共享資料夾與 ACL ---
    @router.get("/api/nas-admin/shares")
    def nas_admin_list_shares():
        return {"shares": listener.nas_portal.list_shares()}

    @router.post("/api/nas-admin/shares")
    async def nas_admin_create_share(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            sh = listener.nas_portal.create_share(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
            await listener.nas_portal.ensure_share_dir_exists(sh)
            return {"ok": True, "share": sh}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.put("/api/nas-admin/shares/{share_id}")
    async def nas_admin_update_share(share_id: str, request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            sh = listener.nas_portal.update_share(share_id, body or {}, actor=_actor(request), ip=extract_ip_fn(request))
            return {"ok": True, "share": sh}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/nas-admin/shares/{share_id}")
    def nas_admin_delete_share(share_id: str, request: Request):
        _require_admin(request)
        try:
            return listener.nas_portal.delete_share(share_id, actor=_actor(request), ip=extract_ip_fn(request))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- NAS 帳號與審核 ---
    @router.get("/api/nas-admin/users")
    def nas_admin_list_users():
        return {"users": listener.nas_portal.list_users_admin()}

    @router.post("/api/nas-admin/users")
    async def nas_admin_create_user(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            u = listener.nas_portal.admin_create_user(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
            return {"ok": True, "user": u}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.put("/api/nas-admin/users/{user_id}")
    async def nas_admin_update_user(user_id: str, request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            u = listener.nas_portal.admin_update_user(user_id, body or {}, actor=_actor(request), ip=extract_ip_fn(request))
            return {"ok": True, "user": u}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/nas-admin/users/{user_id}")
    def nas_admin_delete_user(user_id: str, request: Request):
        _require_admin(request)
        try:
            return listener.nas_portal.admin_delete_user(user_id, actor=_actor(request), ip=extract_ip_fn(request))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- 群組與邀請碼 ---
    @router.get("/api/nas-admin/groups")
    def nas_admin_list_groups():
        return {"groups": listener.nas_portal.list_groups()}

    @router.post("/api/nas-admin/groups")
    async def nas_admin_create_group(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            return {"ok": True, "group": listener.nas_portal.create_group(body or {}, actor=_actor(request), ip=extract_ip_fn(request))}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.delete("/api/nas-admin/groups/{group_id}")
    def nas_admin_delete_group(group_id: str, request: Request):
        _require_admin(request)
        try:
            return listener.nas_portal.delete_group(group_id, actor=_actor(request), ip=extract_ip_fn(request))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/nas-admin/invites")
    def nas_admin_list_invites():
        return {"invites": listener.nas_portal.list_invites()}

    @router.post("/api/nas-admin/invites")
    async def nas_admin_create_invite(request: Request):
        _require_admin(request)
        body = await request.json()
        return {"ok": True, "invite": listener.nas_portal.create_invite(body or {}, actor=_actor(request), ip=extract_ip_fn(request))}

    @router.delete("/api/nas-admin/invites/{code}")
    def nas_admin_delete_invite(code: str, request: Request):
        _require_admin(request)
        return listener.nas_portal.delete_invite(code, actor=_actor(request), ip=extract_ip_fn(request))

    # --- 獨立 NAS 網頁設定、活躍連線與稽核 ---
    @router.post("/api/nas-admin/settings")
    async def nas_admin_save_settings(request: Request):
        _require_admin(request)
        body = await request.json()
        try:
            cfg = listener.nas_portal.update_settings(body or {}, actor=_actor(request), ip=extract_ip_fn(request))
            return {"ok": True, "settings": cfg}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/nas-admin/sessions/{session_id}/revoke")
    def nas_admin_revoke_session(session_id: str, request: Request):
        _require_admin(request)
        return listener.nas_portal.revoke_session(session_id, actor=_actor(request), ip=extract_ip_fn(request))

    @router.get("/api/nas-admin/audit")
    def nas_admin_audit(limit: int = Query(80)):
        return {"logs": listener.nas_portal.list_audit_logs(limit=limit)}

    # --- Telegram 自動備份至 NAS (Admin :8080) ---
    @router.get("/api/nas-admin/telegram-backup/status")
    def nas_admin_tg_status():
        return listener.tg_nas_backup.get_status()

    @router.post("/api/nas-admin/telegram-backup/config")
    async def nas_admin_tg_config(request: Request):
        _require_admin(request)
        body = await request.json()
        return listener.tg_nas_backup.update_config(body or {})

    @router.post("/api/nas-admin/telegram-backup/test")
    async def nas_admin_tg_test(request: Request):
        _require_admin(request)
        body = await request.json()
        return await listener.tg_nas_backup.test_bot(str((body or {}).get("bot_token") or ""))

    return router


# ==============================================================================
# 2. 獨立個人雲端 NAS 網頁應用 (預設運行於 :8090，與 :8080 完全隔離)
# ==============================================================================
def create_nas_portal_app(listener) -> FastAPI:
    nas_app = FastAPI(title="Rack Cloud NAS Portal", version="7.0.0", docs_url=None, redoc_url=None, openapi_url=None)
    nas_app.add_middleware(GZipMiddleware, minimum_size=800)

    # OWASP 防禦性安全閘道：同源隔離（移除萬用字元 CORS + credentials 誤配）、滑動視窗限流與完整安全標頭
    rate_buckets = defaultdict(deque)
    rate_rules = (
        ("/nas-api/auth/register", 6, 60),
        ("/nas-api/auth/verify", 10, 60),
        ("/nas-api/auth/resend-otp", 6, 60),
        ("/nas-api/auth/login", 20, 60),
        ("/nas-api/public/share/", 60, 60),
    )

    @nas_app.middleware("http")
    async def nas_security_middleware(request: Request, call_next):
        path = request.url.path
        ip = _extract_ip(request) or "unknown"
        now = time.time()
        for prefix, max_req, win_s in rate_rules:
            if path.startswith(prefix):
                dq = rate_buckets[(ip, prefix)]
                while dq and (now - dq[0]) > win_s:
                    dq.popleft()
                if len(dq) >= max_req:
                    return JSONResponse(status_code=429, content={"detail": f"請求過於頻繁，請於 {win_s} 秒後再試"})
                dq.append(now)
                break

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                "object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
            )
        if _is_https(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if (path == "/" or path.startswith("/nas-api/") or path.endswith((".html", ".js", ".css"))) and not path.startswith(("/nas-api/fs/thumb", "/nas-api/fs/download", "/nas-api/fs/video-compat")):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response

    def _current_user(request: Request) -> Optional[dict]:
        auth_h = request.headers.get("Authorization", "")
        tok = auth_h[7:].strip() if auth_h.lower().startswith("bearer ") else ""
        if not tok:
            tok = request.cookies.get(NAS_COOKIE_NAME) or ""
        if not tok:
            return None
        return listener.nas_portal.verify_nas_jwt(tok, expected_kind="access")

    def _require_nas_user(request: Request) -> dict:
        if not listener.nas_portal.get_settings()["enabled"]:
            raise HTTPException(status_code=503, detail="NAS 服務目前由機櫃管理員暫停維護")
        u = _current_user(request)
        if not u:
            raise HTTPException(status_code=401, detail="請先登入 NAS 帳號")
        return u

    def _set_auth_cookies(resp: Response, request: Request, access_tok: str, refresh_tok: Optional[str] = None):
        sec = _is_https(request)
        resp.set_cookie(NAS_COOKIE_NAME, access_tok, httponly=True, samesite="lax", secure=sec, max_age=3600)
        if refresh_tok:
            resp.set_cookie(NAS_REFRESH_COOKIE, refresh_tok, httponly=True, samesite="lax", secure=sec, max_age=86400 * 7)

    # --- 公開入口與認證流程 ---
    @nas_app.get("/nas-api/portal/info")
    def portal_info():
        return listener.nas_portal.get_public_portal_info()

    @nas_app.get("/nas-api/auth/captcha")
    def auth_captcha():
        return listener.nas_portal.create_captcha()

    @nas_app.post("/nas-api/auth/register")
    async def auth_register(request: Request):
        body = await request.json()
        try:
            return listener.nas_portal.register_user(body or {}, ip=_extract_ip(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/auth/verify")
    async def auth_verify(request: Request):
        body = await request.json()
        try:
            return listener.nas_portal.verify_registration_otp(
                (body or {}).get("username", ""), (body or {}).get("otp_code", ""), ip=_extract_ip(request)
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/auth/resend-otp")
    async def auth_resend_otp(request: Request):
        body = await request.json()
        try:
            return listener.nas_portal.resend_registration_otp((body or {}).get("username", ""), ip=_extract_ip(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/auth/login")
    async def auth_login(request: Request):
        body = await request.json()
        try:
            res = listener.nas_portal.login_user(
                (body or {}).get("username", ""),
                (body or {}).get("password", ""),
                ip=_extract_ip(request),
                user_agent=request.headers.get("User-Agent", ""),
            )
            resp = JSONResponse(res)
            if not res.get("mfa_required") and res.get("access_token"):
                _set_auth_cookies(resp, request, res["access_token"], res.get("refresh_token"))
            return resp
        except PermissionError as e:
            code = 429 if "鎖定" in str(e) else 403
            raise HTTPException(status_code=code, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=401, detail=str(e))

    @nas_app.post("/nas-api/auth/login/mfa")
    async def auth_login_mfa(request: Request):
        body = await request.json()
        try:
            res = listener.nas_portal.verify_login_mfa(
                (body or {}).get("mfa_ticket", ""),
                (body or {}).get("code", ""),
                ip=_extract_ip(request),
                user_agent=request.headers.get("User-Agent", ""),
            )
            resp = JSONResponse(res)
            _set_auth_cookies(resp, request, res["access_token"], res.get("refresh_token"))
            return resp
        except ValueError as e:
            raise HTTPException(status_code=401, detail=str(e))

    @nas_app.post("/nas-api/auth/refresh")
    async def auth_refresh(request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        rt = (body or {}).get("refresh_token") or request.cookies.get(NAS_REFRESH_COOKIE) or ""
        try:
            res = listener.nas_portal.refresh_session(rt, ip=_extract_ip(request))
            resp = JSONResponse(res)
            _set_auth_cookies(resp, request, res["access_token"])
            return resp
        except ValueError as e:
            raise HTTPException(status_code=401, detail=str(e))

    @nas_app.post("/nas-api/auth/logout")
    async def auth_logout(request: Request):
        rt = request.cookies.get(NAS_REFRESH_COOKIE) or ""
        if "." in rt:
            sid = rt.split(".", 1)[0]
            listener.nas_portal.revoke_session(sid, actor="self", ip=_extract_ip(request))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(NAS_COOKIE_NAME)
        resp.delete_cookie(NAS_REFRESH_COOKIE)
        return resp

    # --- 個人安全設定 (密碼 / 2FA / 工作階段) ---
    @nas_app.get("/nas-api/me")
    async def get_me(request: Request):
        u = _require_nas_user(request)
        await listener.nas_portal.ensure_disk_cache_warm()
        used_b = await listener.nas_portal.get_user_home_used_bytes(u, force=False)
        pub_u = listener.nas_portal._public_user(u)
        pub_u["used_bytes"] = used_b
        return {
            "user": pub_u,
            "shares": listener.nas_portal.list_user_accessible_shares(u),
            "favorites": listener.nas_portal.list_favorites(u["id"]),
        }

    @nas_app.post("/nas-api/me/password")
    async def change_my_password(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return listener.nas_portal.change_user_password(
                u["id"], (body or {}).get("old_password", ""), (body or {}).get("new_password", ""), ip=_extract_ip(request)
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/me/2fa/setup")
    def setup_my_2fa(request: Request):
        u = _require_nas_user(request)
        return listener.nas_portal.setup_user_totp(u["id"])

    @nas_app.post("/nas-api/me/2fa/confirm")
    async def confirm_my_2fa(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return listener.nas_portal.confirm_user_totp(u["id"], (body or {}).get("code", ""), ip=_extract_ip(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/me/2fa/disable")
    async def disable_my_2fa(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return listener.nas_portal.disable_user_totp(u["id"], (body or {}).get("password", ""), ip=_extract_ip(request))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.get("/nas-api/me/sessions")
    def list_my_sessions(request: Request):
        u = _require_nas_user(request)
        return {"sessions": listener.nas_portal.list_sessions(user_id=u["id"])}

    @nas_app.post("/nas-api/me/sessions/{session_id}/revoke")
    def revoke_my_session(session_id: str, request: Request):
        u = _require_nas_user(request)
        return listener.nas_portal.revoke_session(session_id, owner_user_id=u["id"], actor=u["username"], ip=_extract_ip(request))

    # --- 雲端檔案系統 (Home + 跨節點共享 + 串流預覽 + 分塊上傳 + 資源回收桶) ---
    @nas_app.get("/nas-api/fs/list")
    async def fs_list(request: Request, share_id: str = Query("__home__"), path: str = Query(""), trash: bool = Query(False)):
        u = _require_nas_user(request)
        try:
            rel = ".rack_trash" if trash else path
            return await listener.nas_portal.fs_list(u, share_id, rel, include_trash=trash)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError:
            if trash:
                return {"ok": True, "share_id": share_id, "current_path": ".rack_trash", "perm": "rw", "entries": []}
            raise HTTPException(status_code=404, detail="找不到指定的目錄")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    @nas_app.post("/nas-api/fs/mkdir")
    async def fs_mkdir(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return await listener.nas_portal.fs_mkdir(u, (body or {}).get("share_id", "__home__"), (body or {}).get("path", ""), ip=_extract_ip(request))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/fs/upload")
    async def fs_upload(
        request: Request,
        share_id: str = Query("__home__"),
        path: str = Query(...),
        offset: int = Query(0),
        truncate: bool = Query(False),
    ):
        u = _require_nas_user(request)
        data = await request.body()
        try:
            return await listener.nas_portal.fs_upload_chunk(u, share_id, path, data, offset=offset, truncate=truncate, ip=_extract_ip(request))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/fs/rename")
    async def fs_rename(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return await listener.nas_portal.fs_rename(
                u, (body or {}).get("share_id", "__home__"), (body or {}).get("old_path", ""), (body or {}).get("new_path", ""), ip=_extract_ip(request)
            )
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.delete("/nas-api/fs/delete")
    async def fs_delete(request: Request, share_id: str = Query("__home__"), path: str = Query(...), permanent: bool = Query(False)):
        u = _require_nas_user(request)
        try:
            return await listener.nas_portal.fs_delete(u, share_id, path, permanent=permanent, ip=_extract_ip(request))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.get("/nas-api/fs/duplicates")
    async def fs_scan_duplicates(request: Request, share_id: str = Query("__home__"), path: str = Query("")):
        u = _require_nas_user(request)
        try:
            return await listener.nas_portal.fs_scan_duplicates(u, share_id, path)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.post("/nas-api/fs/duplicates/delete")
    async def fs_delete_duplicates(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        share_id = str((body or {}).get("share_id") or "__home__")
        paths = (body or {}).get("paths") or []
        permanent = bool((body or {}).get("permanent", False))
        if not isinstance(paths, list) or not paths:
            raise HTTPException(status_code=400, detail="請選擇至少一個要刪除的重複檔案")
        deleted = 0
        errors = []
        ip = _extract_ip(request)
        for p in paths[:200]:
            try:
                await listener.nas_portal.fs_delete(u, share_id, str(p), permanent=permanent, ip=ip)
                deleted += 1
            except Exception as e:
                errors.append(f"{p}: {e}")
        return {"ok": True, "deleted": deleted, "errors": errors}

    @nas_app.post("/nas-api/fs/trash/restore")
    async def fs_trash_restore(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return await listener.nas_portal.fs_restore_trash(
                u, (body or {}).get("share_id", "__home__"), (body or {}).get("trash_name", ""), ip=_extract_ip(request)
            )
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.get("/nas-api/fs/thumb")
    async def fs_thumb(
        request: Request,
        share_id: str = Query("__home__"),
        path: str = Query(...),
        w: int = Query(240),
        mt: str = Query("0"),
        sz: str = Query("0"),
    ):
        u = _require_nas_user(request)
        try:
            thumb_path = await listener.nas_portal.get_or_build_thumbnail(share_id, path, user=u, width=w, mtime=mt, size=sz)
            if thumb_path and os.path.isfile(thumb_path):
                return FileResponse(
                    thumb_path,
                    media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=604800, immutable"},
                )
            raise HTTPException(status_code=404, detail="無法產生縮圖")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.get("/nas-api/fs/video-compat")
    async def fs_video_compat(request: Request, share_id: str = Query("__home__"), path: str = Query(...)):
        """最大相容性即時轉碼串流（H.264 Baseline + AAC），讓 MKV/AVI/MOV/WMV/HEVC 任何瀏覽器皆可順播"""
        u = _require_nas_user(request)
        try:
            cmd = listener.nas_portal.build_compat_video_ffmpeg_cmd(share_id, path, user=u)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        import asyncio as _aio
        proc = await _aio.create_subprocess_exec(*cmd, stdout=_aio.subprocess.PIPE, stderr=_aio.subprocess.DEVNULL)

        async def _stream():
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    chunk = await proc.stdout.read(65536)
                    if not chunk:
                        break
                    yield chunk
            finally:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    await proc.wait()
                except Exception:
                    pass

        return StreamingResponse(_stream(), media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @nas_app.get("/nas-api/fs/download")
    async def fs_download(request: Request, share_id: str = Query("__home__"), path: str = Query(...), inline: bool = Query(False)):
        u = _require_nas_user(request)
        # 本機檔案優先走零複製 FileResponse（原生支援 HTTP Range 206 秒拉影片進度條與 ETag 快取）
        try:
            local_fp = listener.nas_portal.resolve_local_file_path(share_id, path, user=u)
            if local_fp:
                fn = os.path.basename(local_fp)
                mt, _ = mimetypes.guess_type(fn)
                safe_mt = mt or "application/octet-stream"
                disp = "inline" if inline else "attachment"
                hdrs = {
                    "Content-Disposition": f"{disp}; filename*=UTF-8''{quote(fn)}",
                    "Cache-Control": "private, max-age=300",
                }
                if safe_mt.lower() in UNSAFE_INLINE_MIMES:
                    if inline:
                        safe_mt = "text/plain; charset=utf-8"
                    hdrs["Content-Security-Policy"] = "sandbox; default-src 'none'"
                return FileResponse(local_fp, media_type=safe_mt, headers=hdrs)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        range_hdr = request.headers.get("range") or ""
        start, end = 0, None
        partial = False
        if range_hdr.startswith("bytes="):
            m = re.match(r"bytes=(\d+)-(\d*)", range_hdr)
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else (start + 4 * 1024 * 1024 - 1)
                partial = True
        try:
            chunk, s, e_pos, total, fn = await listener.nas_portal.fs_read_bytes(share_id, path, user=u, start=start, end=end)
            mt, _ = mimetypes.guess_type(fn)
            safe_mt = mt or "application/octet-stream"
            disp = "inline" if inline else "attachment"
            hdrs = {
                "Accept-Ranges": "bytes",
                "Content-Disposition": f"{disp}; filename*=UTF-8''{quote(fn)}",
            }
            # 防止惡意 HTML / SVG 檔案透過 inline 預覽在同源觸發 Stored XSS
            if safe_mt.lower() in UNSAFE_INLINE_MIMES:
                if inline:
                    safe_mt = "text/plain; charset=utf-8"
                    hdrs["Content-Security-Policy"] = "sandbox; default-src 'none'"
                else:
                    hdrs["Content-Security-Policy"] = "sandbox; default-src 'none'"
            if partial and total > 0:
                hdrs["Content-Range"] = f"bytes {s}-{e_pos}/{total}"
                return Response(content=chunk, status_code=206, media_type=safe_mt, headers=hdrs)
            return Response(content=chunk, status_code=200, media_type=safe_mt, headers=hdrs)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # --- 收藏與分享連結 ---
    @nas_app.post("/nas-api/favorites/toggle")
    async def toggle_fav(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        return listener.nas_portal.toggle_favorite(u["id"], (body or {}).get("share_id", "__home__"), (body or {}).get("path", ""))

    def _req_origin(request: Request) -> str:
        proto = "https" if _is_https(request) else (request.url.scheme or "http")
        host = request.headers.get("Host") or request.url.netloc
        return f"{proto}://{host}" if host else ""

    @nas_app.get("/nas-api/links")
    def list_my_links(request: Request):
        u = _require_nas_user(request)
        return {"links": listener.nas_portal.list_share_links(u, base_url=_req_origin(request))}

    @nas_app.post("/nas-api/links")
    async def create_link(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        try:
            return listener.nas_portal.create_share_link(u, body or {}, ip=_extract_ip(request), base_url=_req_origin(request))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @nas_app.delete("/nas-api/links/{token}")
    def delete_link(token: str, request: Request):
        u = _require_nas_user(request)
        return listener.nas_portal.delete_share_link(u, token)

    @nas_app.get("/nas-api/public/share/{token}")
    def get_public_link(token: str):
        try:
            return listener.nas_portal.get_public_share_link_meta(token)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=410, detail=str(e))

    @nas_app.post("/nas-api/public/share/{token}/list")
    async def list_public_link_folder(token: str, request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        try:
            return await listener.nas_portal.list_public_share_folder(
                token,
                subpath=(body or {}).get("path", ""),
                password=(body or {}).get("password", ""),
                ip=_extract_ip(request),
            )
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=410 if ("過期" in str(e) or "上限" in str(e)) else 400, detail=str(e))

    @nas_app.post("/nas-api/public/share/{token}/download")
    async def download_public_link(token: str, request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        preview = bool((body or {}).get("preview", False))
        try:
            chunk, fn = await listener.nas_portal.download_public_share_link(
                token,
                password=(body or {}).get("password", ""),
                subpath=(body or {}).get("path", ""),
                ip=_extract_ip(request),
                preview=preview,
            )
            mt, _ = mimetypes.guess_type(fn)
            media_t = mt or "application/octet-stream"
            disp = "inline" if preview else "attachment"
            if preview and media_t in UNSAFE_INLINE_MIMES:
                media_t = "text/plain; charset=utf-8"
            return Response(
                content=chunk,
                media_type=media_t,
                headers={"Content-Disposition": f"{disp}; filename*=UTF-8''{quote(fn)}"},
            )
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=410 if ("過期" in str(e) or "上限" in str(e)) else 400, detail=str(e))

    # --- Telegram 自動備份至 NAS (Standalone Portal :8090) ---
    @nas_app.get("/nas-api/telegram-backup/status")
    def nas_portal_tg_status(request: Request):
        _require_nas_user(request)
        return listener.tg_nas_backup.get_status()

    @nas_app.post("/nas-api/telegram-backup/config")
    async def nas_portal_tg_config(request: Request):
        u = _require_nas_user(request)
        body = await request.json()
        p = dict(body or {})
        if not p.get("nas_username"):
            p["nas_username"] = u.get("username", "")
        return listener.tg_nas_backup.update_config(p)

    @nas_app.post("/nas-api/telegram-backup/test")
    async def nas_portal_tg_test(request: Request):
        _require_nas_user(request)
        body = await request.json()
        return await listener.tg_nas_backup.test_bot(str((body or {}).get("bot_token") or ""))

    # --- 獨立 NAS 前端靜態檔託管 ---
    static_nas_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static_nas")
    if os.path.isdir(static_nas_dir):
        nas_app.mount("/", StaticFiles(directory=static_nas_dir, html=True), name="static_nas")

    return nas_app
