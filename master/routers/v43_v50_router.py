# ==============================================================================
#  Rack Master v4.3 / v5.0 - 容器更新、區網盤點、UPS、NAS 檔案總管與 2.8" TFT 預覽路由
# ==============================================================================

import os
import time
import asyncio
from typing import Callable
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse


def create_v43_v50_router(listener, extract_ip_fn: Callable[[Request], str]) -> APIRouter:
    router = APIRouter()

    def _actor(request: Request) -> str:
        claims = getattr(request.state, "user", None) or {}
        return claims.get("sub", "admin")

    def _require_admin(request: Request):
        claims = getattr(request.state, "user", None) or {}
        if claims.get("role", "admin") != "admin":
            raise HTTPException(status_code=403, detail="此操作僅限系統管理員 (admin) 執行")

    # ------------------------------------------------------------------
    # 1. v4.3 Docker 容器拉取最新映像檔
    # ------------------------------------------------------------------
    @router.post("/api/docker/{device_id}/{container_name}/safe-upgrade")
    async def safe_upgrade_docker_container(device_id: str, container_name: str, request: Request):
        _require_admin(request)
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.docker_fleet.safe_upgrade_container, device_id, container_name)
            listener.audit_2fa.record(
                "docker_safe_upgrade", _actor(request), extract_ip_fn(request),
                f"{device_id}/{container_name}", res.get("status", "ok")
            )
            return res
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/docker/{device_id}/{container_name}/rollback")
    async def rollback_docker_container(device_id: str, container_name: str, request: Request):
        _require_admin(request)
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.docker_fleet.rollback_container, device_id, container_name)
            listener.audit_2fa.record(
                "docker_rollback", _actor(request), extract_ip_fn(request),
                f"{device_id}/{container_name}", "rolled_back"
            )
            return res
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/docker/{device_id}/{container_name}/pull")
    async def pull_docker_image(device_id: str, container_name: str, request: Request):
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, listener.docker_fleet.pull_container_image, device_id, container_name)
            listener.audit_2fa.record(
                _actor(request), "docker_pull", f"{device_id}/{container_name}",
                "success", res.get("image", ""), ip=extract_ip_fn(request),
            )
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

    # ------------------------------------------------------------------
    # 2. v4.3 區網裝置盤點與陌生裝置信任管理
    # ------------------------------------------------------------------
    @router.get("/api/lan/devices")
    async def get_lan_devices(refresh: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.lan_scanner.scan, refresh, None)

    @router.post("/api/lan/trust")
    def trust_lan_device(payload: dict, request: Request):
        _require_admin(request)
        payload = payload or {}
        try:
            res = listener.lan_scanner.trust_mac(
                payload.get("mac", ""),
                label=payload.get("label", "信任裝置"),
                trusted=bool(payload.get("trusted", True)),
            )
            listener.audit_2fa.record(
                _actor(request), "lan_trust_mac", res["mac"],
                "success", f"trusted={res['trusted']}", ip=extract_ip_fn(request),
            )
            return {**res, "overview": listener.lan_scanner.scan(force_refresh=True)}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ------------------------------------------------------------------
    # 3. v4.3 UPS 不斷電監控與停電自動關機設定
    # ------------------------------------------------------------------
    @router.get("/api/ups/status")
    async def get_ups_status(refresh: bool = Query(False)):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, listener.ups.get_status, refresh, None)

    @router.post("/api/ups/settings")
    def save_ups_settings(payload: dict, request: Request):
        _require_admin(request)
        cfg = listener.ups.update_config(payload or {})
        listener.audit_2fa.record(
            _actor(request), "ups_settings", "ups_monitor",
            "success", f"battery_pct={cfg.get('shutdown_battery_pct')}", ip=extract_ip_fn(request),
        )
        return {"status": "saved", "config": cfg, "ups": listener.ups.get_status(force_refresh=True)}

    @router.post("/api/ups/test-sequence")
    def test_ups_shutdown_sequence(request: Request):
        _require_admin(request)
        return listener.ups.simulate_shutdown_plan()

    # ------------------------------------------------------------------
    # 4. v5.0 安全沙盒 NAS 網頁檔案總管
    # ------------------------------------------------------------------
    @router.get("/api/nas/files")
    def list_nas_files(path: str = Query("")):
        try:
            return listener.nas_files.list_dir(path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.post("/api/nas/files/mkdir")
    def create_nas_folder(payload: dict, request: Request):
        _require_admin(request)
        try:
            res = listener.nas_files.create_folder((payload or {}).get("path", ""))
            return {**res, "listing": listener.nas_files.list_dir(os.path.dirname(res["path"]))}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/api/nas/files/upload")
    async def upload_nas_file(request: Request, path: str = Query(...)):
        _require_admin(request)
        data = await request.body()
        try:
            res = listener.nas_files.save_file(path, data)
            return res
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/api/nas/files/download")
    def download_nas_file(path: str = Query(...)):
        try:
            full = listener.nas_files.resolve_download_path(path)
            return FileResponse(full, filename=os.path.basename(full))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @router.delete("/api/nas/files")
    def delete_nas_file(request: Request, path: str = Query(...)):
        _require_admin(request)
        try:
            return listener.nas_files.delete_path(path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ------------------------------------------------------------------
    # 5. 2.8" ILI9341 (320×240) 方案 D v5.1 雙態觸控畫面即時狀態與渲染預覽
    # ------------------------------------------------------------------
    _weather_cache = {"ts": 0.0, "text": "台北 26°C 晴"}

    def _get_live_weather_text() -> str:
        import time as _t
        import urllib.request as _ur
        import json as _js
        now = _t.time()
        if (now - _weather_cache["ts"]) < 1800 and _weather_cache["ts"] > 0:
            return _weather_cache["text"]
        _weather_cache["ts"] = now
        try:
            url = "https://api.open-meteo.com/v1/forecast?latitude=25.033&longitude=121.565&current=temperature_2m,weather_code&hourly=precipitation_probability&forecast_days=1&timezone=Asia%2FTaipei"
            req = _ur.Request(url, headers={"User-Agent": "RackMaster/5.1"})
            with _ur.urlopen(req, timeout=2.5) as r:
                d = _js.loads(r.read().decode("utf-8"))
                cur = d.get("current") or {}
                temp = cur.get("temperature_2m")
                wcode = int(cur.get("weather_code") or 0)
                wmap = {0: "晴", 1: "晴時多雲", 2: "多雲", 3: "陰", 45: "霧", 51: "毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 80: "陣雨", 95: "雷雨"}
                desc = wmap.get(wcode, "多雲" if wcode < 50 else "有雨")
                probs = (d.get("hourly") or {}).get("precipitation_probability") or []
                pop = int(probs[0]) if probs else 0
                if isinstance(temp, (int, float)):
                    _weather_cache["text"] = f"台北 {temp:.0f}°C {desc}" + (f" · 雨{pop}%" if pop >= 20 else "")
        except Exception:
            pass
        return _weather_cache["text"]

    def _get_tft_ctrl() -> dict:
        defaults = {
            "screen": "standby",
            "theme": "dark",
            "standby_style": 0,
            "brightness": None,  # None = auto, or 0/15/50/100
            "idle_standby_secs": 30,
            "idle_sleep_secs": 300,  # 0 = 永不自動息屏 (常亮)
            "seq": 0,
            "updated_at": 0.0,
        }
        raw = listener.db.get_meta("tft_remote_ctrl", "")
        if raw:
            try:
                import json
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    defaults.update(parsed)
            except Exception:
                pass
        return defaults

    def _check_tft_service_active() -> dict:
        import platform, subprocess
        if platform.system().lower() == "windows":
            return {"active": False, "state": "dev-windows"}
        try:
            r = subprocess.run(
                ["systemctl", "is-active", "rack-tft.service"],
                capture_output=True, text=True, timeout=3,
            )
            st = (r.stdout or r.stderr or "").strip() or "unknown"
            return {"active": st == "active", "state": st}
        except Exception as e:
            return {"active": False, "state": str(e)[:60]}

    async def _build_tft_state() -> dict:
        snap = await listener.get_latest_snapshot()
        wd_open = None
        try:
            incs = listener.ai_watchdog.list_incidents(limit=5)
            wd_open = next((i for i in incs if i.get("status") == "open"), None)
        except Exception:
            pass
        return {
            "snapshot": snap,
            "ups": listener.ups.get_status(force_refresh=False),
            "lan": listener.lan_scanner.scan(force_refresh=False),
            "quant": listener.quant.get_overview(),
            "compute_pool": listener.compute_pool.get_pool_overview(snapshot=snap),
            "compute_queue": listener.compute_queue.get_status(),
            "alerts_recent": listener.alerts.list_events(limit=5),
            "watchdog_open": wd_open,
            "weather_text": _get_live_weather_text(),
            "version": listener.ota.get_local_version(),
            "remote_ctrl": _get_tft_ctrl(),
        }

    @router.get("/api/tft/state")
    async def get_tft_state_payload():
        return await _build_tft_state()

    @router.get("/api/tft/control")
    def get_tft_control():
        return {
            "control": _get_tft_ctrl(),
            "service": _check_tft_service_active(),
        }

    @router.post("/api/tft/control")
    def update_tft_control(payload: dict):
        import json
        payload = payload or {}
        ctrl = _get_tft_ctrl()
        valid_screens = {"standby", "overview", "nodes", "quant", "quick", "quick2", "qr", "settings", "calibrate"}
        if "screen" in payload and str(payload["screen"]) in valid_screens:
            ctrl["screen"] = str(payload["screen"])
        if "theme" in payload and str(payload["theme"]) in ("dark", "light"):
            ctrl["theme"] = str(payload["theme"])
        if "standby_style" in payload:
            ctrl["standby_style"] = max(0, min(3, int(payload["standby_style"] or 0)))
        if "brightness" in payload:
            b = payload["brightness"]
            if b is None or str(b).strip().lower() == "auto" or b == "":
                ctrl["brightness"] = None
            else:
                ctrl["brightness"] = max(0, min(100, int(b)))
        if "idle_standby_secs" in payload:
            ctrl["idle_standby_secs"] = max(10, min(600, int(payload["idle_standby_secs"] or 30)))
        if "idle_sleep_secs" in payload:
            ctrl["idle_sleep_secs"] = max(0, min(3600, int(payload["idle_sleep_secs"] or 0)))
        ctrl["seq"] = int(ctrl.get("seq") or 0) + 1
        ctrl["updated_at"] = time.time()
        listener.db.set_meta("tft_remote_ctrl", json.dumps(ctrl, ensure_ascii=False))
        return {
            "status": "applied",
            "control": ctrl,
            "service": _check_tft_service_active(),
        }

    @router.post("/api/tft/restart")
    def restart_tft_service():
        import platform, subprocess
        if platform.system().lower() == "windows":
            return {"ok": False, "message": "Windows 開發環境不支援重啟 Pi 4 systemd 服務"}
        try:
            r = subprocess.run(
                ["sudo", "-n", "systemctl", "restart", "rack-tft.service"],
                capture_output=True, text=True, timeout=15,
            )
            if r.returncode != 0:
                r = subprocess.run(
                    ["systemctl", "restart", "rack-tft.service"],
                    capture_output=True, text=True, timeout=15,
                )
            svc = _check_tft_service_active()
            return {"ok": svc["active"], "service": svc, "message": "已重新啟動 2.8 吋實體螢幕驅動服務" if svc["active"] else (r.stderr or "重啟失敗")}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"重啟失敗: {e}")

    @router.get("/api/tft/preview.png")
    async def render_tft_preview_png(screen: str = Query("standby"), theme: str = Query("dark"), style: int = Query(0)):
        from tft_ui.renderer import render_screen_png_bytes
        state = await _build_tft_state()
        state["standby_style"] = style
        png = render_screen_png_bytes(state, screen=screen, theme=theme)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-cache"})

    return router
