# ==============================================================================
#  Rack Master v2.0 - 產品級伺服器模組 (FastAPI, Auth Vault, Plugins, AI & OTA)
# ==============================================================================

import os
import subprocess
import platform
import logging
import asyncio
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, JSONResponse
import uvicorn

from listener import RackListener
from plugins.registry import PluginRegistry
from routers.v3_ops import create_v3_ops_router
from routers.embed_proxy import create_embed_proxy_router
from core.licensing import LicenseManager
from services.ssh_bridge import SSHWebBridge
from services.homeassistant_service import HomeAssistantService
from services.pihole_service import PiHoleService
from services.okx_client import LiveTradingLockedError, DangerousApiKeyError
from services.github_publisher import GitHubSecurityBlockError

logger = logging.getLogger("RackMaster.Server")

SESSION_COOKIE = "rm_session"
LEGAL_NOTICE_VERSION = "1.0"
PUBLIC_API_PATHS = {
    "/api/health",
    "/api/setup/status",
    "/api/legal/status",
    "/api/auth/login",
    "/api/auth/logout",
}


def _extract_client_ip(request: Request) -> str:
    # Cloudflare Tunnel 真實來源 IP 優先，避免防火牆誤封本機 cloudflared 節點
    cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
    if cf_ip:
        return cf_ip
    real_ip = (request.headers.get("X-Real-IP") or "").strip()
    if real_ip:
        return real_ip
    xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if xff:
        return xff
    return request.client.host if request.client else ""


def _is_https_request(request: Request) -> bool:
    xfp = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
    if xfp == "https":
        return True
    cf_vis = (request.headers.get("CF-Visitor") or "").lower()
    if '"https"' in cf_vis:
        return True
    return request.url.scheme == "https"


def _extract_jwt_from_request(request: Request) -> Optional[str]:
    cookie_tok = request.cookies.get(SESSION_COOKIE)
    if cookie_tok:
        return cookie_tok
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return request.query_params.get("token")


def _extract_jwt_from_ws(websocket: WebSocket) -> Optional[str]:
    cookie_tok = websocket.cookies.get(SESSION_COOKIE)
    if cookie_tok:
        return cookie_tok
    return websocket.query_params.get("token")


def create_app(listener: Optional[RackListener] = None) -> FastAPI:
    """工廠函數：建立並裝配 Rack Master v3.2 伺服器應用實例 (現代 FastAPI lifespan + APIRouter)"""
    if listener is None:
        listener = RackListener()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await listener.start()
        try:
            yield
        finally:
            await listener.stop()

    app = FastAPI(
        title="Rack Master v3.4 | Minimalist Edge AI, Quant & Rack OS",
        description="極簡主義軟硬整合機架中控、量化模擬、AI 開發工廠與智慧家庭平台",
        version="3.4.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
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

        # API 與工作台內嵌代理資安閘道：保護所有非公開 /api/* 與 /embed/* 端點
        if (path.startswith("/api/") or path.startswith("/embed/")) and path not in PUBLIC_API_PATHS:
            # 僅當尚未完成首次開機設定時，開放 setup 掃描與完成端點
            if path in ("/api/setup/scan-lan", "/api/setup/complete") and not listener.db.is_setup_completed():
                pass
            else:
                jwt_tok = _extract_jwt_from_request(request)
                claims = listener.db.security.verify_jwt(jwt_tok)
                if not claims:
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "未登入或登入憑證已過期，請重新登入", "setup_completed": listener.db.is_setup_completed()},
                    )
                request.state.user = claims

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        if _is_https_request(request):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.state.listener = listener
    app.state.config = listener.config

    # 掛載模組化 v3 運維與資安路由 (Docker Fleet / Audit / 2FA / History / Uptime / Backup / Workloads)
    app.include_router(create_v3_ops_router(listener, _extract_client_ip))
    # 掛載工作台同源內嵌代理路由 (OpenClaw / Open WebUI 免開新分頁內嵌)
    app.include_router(create_embed_proxy_router(listener))

    # ==========================================================================
    # 1. 健康檢查、首次開機設定精靈 (Onboarding Wizard) 與登入驗證 API
    # ==========================================================================
    @app.get("/api/health")
    def api_health():
        return {"ok": True, "version": listener.ota.get_local_version(), "setup_completed": listener.db.is_setup_completed()}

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
    async def complete_onboarding(payload: dict, response: Response):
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
        response.set_cookie(key=SESSION_COOKIE, value=token, httponly=True, samesite="lax", max_age=86400 * 7)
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
        token = listener.db.security.issue_jwt(user["username"], role=user["role"])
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
        host = device.get("ip") if device else "192.168.50.105"
        username = device.get("ssh_user", "root") if device else "nono-pi4-4g-02"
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
        xavier_ip = (snap.get("nodes", {}).get("jetson_agx") or {}).get("ip", "192.168.50.253")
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
        xavier_ip = (snap.get("nodes", {}).get("jetson_agx") or {}).get("ip", "192.168.50.253")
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

    @app.get("/api/ota/overview")
    async def get_ota_overview():
        snap = await listener.get_latest_snapshot()
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(None, listener.ota.get_fleet_overview, snap.get("nodes"))
        data["pro_unlocked"] = listener.get_license_status()["features"]["batch_ota_rollback"]
        return data

    @app.post("/api/ota/upgrade")
    async def trigger_ota_upgrade(payload: dict = None):
        payload = payload or {}
        target_ids = payload.get("target_ids")
        dry_run = bool(payload.get("dry_run", False))
        lic = listener.get_license_status()
        if (not target_ids or len(target_ids) > 1) and not lic["features"]["batch_ota_rollback"]:
            raise HTTPException(status_code=403, detail="全機櫃一鍵批量 OTA 升級與自動回滾為 Pro 專業版專屬功能")
        if target_ids and len(target_ids) == 1:
            res = await listener.ota.upgrade_single_node(target_ids[0], dry_run=dry_run)
            return {"status": "completed", "results": [res]}
        return await listener.ota.batch_upgrade(target_ids=target_ids, dry_run=dry_run)

    # ==========================================================================
    # 7.5 OKX 加密貨幣自我學習量化模擬交易 & 硬風控防火牆 API
    # ==========================================================================
    @app.get("/api/quant/overview")
    def get_quant_overview():
        return listener.quant.get_overview()

    @app.post("/api/quant/settings")
    async def update_quant_settings(payload: dict):
        try:
            return await listener.quant.update_settings(payload or {})
        except LiveTradingLockedError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"更新量化設定失敗: {e}")

    @app.post("/api/quant/test-connection")
    async def test_quant_okx_connection():
        try:
            return await listener.quant.test_okx_demo_connection()
        except DangerousApiKeyError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"OKX 模擬盤連線測試失敗: {e}")

    @app.post("/api/quant/tick")
    async def trigger_quant_tick():
        try:
            res = await listener.quant.run_tick()
            return {"status": "ok", "tick": res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"量化行情輪詢失敗: {e}")

    @app.post("/api/quant/manual-order")
    async def place_quant_manual_order(payload: dict):
        inst_id = (payload or {}).get("inst_id", "BTC-USDT")
        side = (payload or {}).get("side", "buy")
        notional = float((payload or {}).get("notional_usdt", 200.0))
        try:
            res = await listener.quant.place_manual_test_order(inst_id, side, notional)
            return {"status": res.get("status"), "order": res, "overview": listener.quant.get_overview()}
        except (LiveTradingLockedError, DangerousApiKeyError) as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"模擬測試委託失敗: {e}")

    @app.post("/api/quant/kill-switch")
    async def trigger_quant_kill_switch(payload: dict = None):
        payload = payload or {}
        close_pos = bool(payload.get("close_positions", True))
        reason = str(payload.get("reason") or "管理員觸發緊急急停")
        res = await listener.quant.trigger_emergency_kill_switch(close_positions=close_pos, reason=reason)
        return {"status": "kill_switch_active", "result": res, "overview": listener.quant.get_overview()}

    @app.post("/api/quant/reset-kill-switch")
    async def reset_quant_kill_switch():
        res = await listener.quant.reset_kill_switch()
        return {"status": "reset", "result": res, "overview": listener.quant.get_overview()}

    @app.post("/api/quant/reset-paper")
    async def reset_quant_paper(payload: dict = None):
        cap = float((payload or {}).get("initial_capital_usdt", 10000.0))
        res = await listener.quant.reset_paper_account(initial_capital_usdt=cap)
        return {"status": "reset", "result": res, "overview": listener.quant.get_overview()}

    @app.post("/api/quant/train")
    async def trigger_quant_training(payload: dict = None):
        payload = payload or {}
        bars = int(payload.get("lookback_bars", 400))
        node_id = str(payload.get("node_id", "jetson_agx"))
        auto_wake = payload.get("auto_wake")
        sleep_after = payload.get("sleep_after")
        return await listener.quant.trigger_xavier_training(
            lookback_bars=bars,
            node_id=node_id,
            auto_wake=auto_wake,
            sleep_after=sleep_after,
            triggered_by="manual",
        )

    @app.post("/api/quant/schedules")
    async def update_quant_schedules(payload: dict):
        try:
            ov = await listener.quant.update_settings(payload or {})
            return {"status": "saved", "schedules": ov.get("schedules"), "overview": ov}
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"儲存量化排程失敗: {e}")

    @app.post("/api/quant/digest/generate")
    async def generate_quant_daily_digest(payload: dict = None):
        payload = payload or {}
        push_alert = bool(payload.get("push_alert", True))
        model_override = payload.get("model")
        try:
            digest = await listener.quant.generate_daily_digest(push_alert=push_alert, model_override=model_override)
            return {"status": "ok", "digest": digest, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"生成量化覆盤日報失敗: {e}")

    @app.get("/api/quant/digests")
    def list_quant_daily_digests(limit: int = Query(10)):
        return {"digests": listener.quant.list_daily_digests(limit=limit)}

    @app.get("/api/quant/export.csv")
    def export_quant_orders_csv():
        csv_text = listener.quant.export_orders_csv()
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=rack-quant-orders.csv"},
        )

    # ==========================================================================
    # 7.6 🛠️ Rack Dev Studio (自然語言開發 / 靜態安檢 / 隔離沙盒 / GitHub 保存)
    # ==========================================================================
    @app.get("/api/dev-studio/overview")
    def get_dev_studio_overview():
        return listener.dev_studio.get_overview()

    @app.post("/api/dev-studio/settings")
    def save_dev_studio_settings(payload: dict):
        try:
            return listener.dev_studio.update_settings(payload or {})
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"儲存開發工廠設定失敗: {e}")

    @app.post("/api/dev-studio/test-github")
    async def test_dev_studio_github():
        try:
            return await listener.dev_studio.test_github_connection()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"GitHub 連線驗證失敗: {e}")

    @app.post("/api/dev-studio/jobs")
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

    @app.get("/api/dev-studio/jobs/{job_id}")
    def get_dev_studio_job(job_id: str):
        job = listener.dev_studio.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="找不到該開發任務")
        return job

    @app.post("/api/dev-studio/jobs/{job_id}/reverify")
    async def reverify_dev_studio_job(job_id: str, payload: dict):
        files = (payload or {}).get("files")
        if not isinstance(files, dict) or not files:
            raise HTTPException(status_code=400, detail="請提供有效的專案檔案字典")
        try:
            job = await listener.dev_studio.update_files_and_reverify(job_id, files)
            return {"status": job["status"], "job": job, "overview": listener.dev_studio.get_overview()}
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/dev-studio/jobs/{job_id}/publish")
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

    # ==========================================================================
    # 7.7 🛡️ 機櫃雙層智慧防火牆 API (應用層防爆破 + 系統 UFW + 30s 防鎖死回滾)
    # ==========================================================================
    @app.get("/api/firewall/overview")
    def get_firewall_overview():
        return listener.firewall.get_overview()

    @app.post("/api/firewall/settings")
    def save_firewall_settings(payload: dict):
        return listener.firewall.update_settings(payload or {})

    @app.post("/api/firewall/rules")
    def add_firewall_rule(payload: dict):
        try:
            return listener.firewall.add_rule(payload or {})
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.delete("/api/firewall/rules/{rule_id}")
    def delete_firewall_rule(rule_id: str):
        try:
            return listener.firewall.delete_rule(rule_id)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/firewall/block-ip")
    def block_firewall_ip(payload: dict, request: Request):
        payload = payload or {}
        try:
            res = listener.firewall.block_ip(
                payload.get("ip", ""),
                reason=payload.get("reason") or "管理員手動封鎖",
                requester_ip=_extract_client_ip(request),
                ban_minutes=int(payload.get("ban_minutes", 0)),
            )
            return {**res, "overview": listener.firewall.get_overview()}
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.delete("/api/firewall/block-ip/{ip_addr:path}")
    def unblock_firewall_ip(ip_addr: str):
        res = listener.firewall.unblock_ip(ip_addr)
        return {**res, "overview": listener.firewall.get_overview()}

    @app.post("/api/firewall/ufw/apply")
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

    @app.post("/api/firewall/ufw/confirm")
    def confirm_system_ufw(payload: dict):
        try:
            return listener.firewall.confirm_ufw_change((payload or {}).get("token", ""))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ==========================================================================
    # 7.8 🌍 每日國際新聞情報中心 API (多源免費 RSS + AI 每日繁中晨報)
    # ==========================================================================
    @app.get("/api/news/overview")
    def get_news_overview(
        category: str = Query("all"),
        q: str = Query(""),
        bookmarked: bool = Query(False),
    ):
        return listener.news.get_overview(category=category, query=q, bookmarked_only=bookmarked)

    @app.post("/api/news/sync")
    async def sync_news_feeds():
        res = await listener.news.sync_all_sources()
        return {"sync": res, "overview": listener.news.get_overview()}

    @app.post("/api/news/briefing/generate")
    async def generate_news_briefing(payload: dict = None):
        payload = payload or {}
        brief = await listener.news.generate_daily_briefing(
            sync_first=bool(payload.get("sync_first", False)),
            push_alert=bool(payload.get("push_alert", True)),
            model_override=payload.get("model"),
        )
        return {"briefing": brief, "overview": listener.news.get_overview()}

    @app.post("/api/news/settings")
    def save_news_settings(payload: dict):
        return listener.news.update_settings(payload or {})

    @app.post("/api/news/sources")
    def add_news_source(payload: dict):
        try:
            return listener.news.add_source(payload or {})
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/news/sources/{source_id}/toggle")
    def toggle_news_source(source_id: str, payload: dict):
        return listener.news.toggle_source(source_id, bool((payload or {}).get("enabled", True)))

    @app.delete("/api/news/sources/{source_id}")
    def delete_news_source(source_id: str):
        return listener.news.delete_source(source_id)

    @app.post("/api/news/articles/{article_id}/bookmark")
    def bookmark_news_article(article_id: str):
        try:
            return listener.news.toggle_bookmark(article_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/quant/models/register")
    def register_quant_challenger(payload: dict):
        try:
            artifact = payload.get("artifact") or {}
            metrics = payload.get("backtest_metrics") or {}
            sha = payload.get("sha256", "")
            node = payload.get("trained_on_node", "jetson_agx")
            return listener.quant.register_challenger_model(artifact, metrics, trained_on_node=node, expected_sha256=sha)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/quant/models/promote")
    def promote_quant_challenger(payload: dict = None):
        force = bool((payload or {}).get("force", False))
        try:
            res = listener.quant.promote_challenger(force=force)
            return {**res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/quant/models/rollback")
    def rollback_quant_model(payload: dict = None):
        tid = (payload or {}).get("model_id")
        try:
            res = listener.quant.rollback_model(target_model_id=tid)
            return {**res, "overview": listener.quant.get_overview()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ==========================================================================
    # 8. 受保護的即時 WebSocket 串流與加密憑證庫 Web SSH 橋接
    # ==========================================================================
    @app.websocket("/ws/rack")
    async def websocket_rack_stream(websocket: WebSocket):
        claims = listener.db.security.verify_jwt(_extract_jwt_from_ws(websocket))
        if not claims:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        interval = listener.config.get("server", {}).get("refresh_interval", 2.0)
        try:
            while True:
                data = await listener.get_latest_snapshot()
                data["license"] = listener.get_license_status()
                await websocket.send_json(data)
                await asyncio.sleep(interval)
        except (WebSocketDisconnect, Exception):
            pass

    @app.websocket("/ws/ssh/{device_id}")
    async def websocket_ssh_terminal(
        websocket: WebSocket,
        device_id: str,
        username: str = Query(""),
        password: str = Query(None),
        cols: int = Query(100),
        rows: int = Query(30),
    ):
        claims = listener.db.security.verify_jwt(_extract_jwt_from_ws(websocket))
        if not claims:
            await websocket.close(code=1008)
            return

        dev = listener.db.get_device(device_id, include_secrets=True) or await listener.registry.get_device(device_id)
        if device_id == "master_pi":
            master_sec = listener.db.get_service_config("master", include_secrets=True)
            target_ip = "127.0.0.1"
            eff_user = username if (username and username != "root") else (master_sec.get("ssh_user") or (dev or {}).get("ssh_user") or "nono-pi4-4g-02")
            eff_pass = password or master_sec.get("ssh_pass") or (dev or {}).get("ssh_pass") or ""
        else:
            if not dev:
                await websocket.accept()
                await websocket.send_text(f"\r\n\x1b[31m[錯誤]: 找不到設備 {device_id}\x1b[0m\r\n")
                await websocket.close()
                return
            target_ip = dev.get("ip")
            eff_user = username if (username and username != "root") else dev.get("ssh_user", "root")
            eff_pass = password or dev.get("ssh_pass", "")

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
            "extra_config": payload.get("extra_config"),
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
            subprocess.Popen(f"nohup bash '{update_script}' > /tmp/rack_master_update.log 2>&1 &", shell=True, cwd=repo_root)
            return {"status": "success", "message": "已觸發主控端平滑更新！您的加密資料庫 master/data/rackmaster.db 將完整保留。"}
        return {"status": "success", "message": f"目前版本 v{listener.ota.get_local_version()} 已處於最新開發狀態"}

    # --- 靜態網頁託管 (100% 離線內嵌資源之 Vite + Vue 3 儀表板) ---
    static_dir = os.path.join(os.path.dirname(__file__), "static")
    if os.path.exists(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    server_app = create_app()
    port = int(os.environ.get("RACKMASTER_PORT", "8080"))
    uvicorn.run(server_app, host="0.0.0.0", port=port)
