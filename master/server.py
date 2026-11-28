# ==============================================================================
#  Rack Master - 伺服器模組 (Web Server & REST / WebSocket API)
#  職責:
#    1. FastAPI 應用實例與 CORS 中間件
#    2. HTTP RESTful 路由 (設備、服務、控制、設定、遠端桌面與系統維護)
#    3. 即時 WebSocket 連線 (機架健康數據即時推播、Web SSH 終端機)
#    4. 前端單頁視覺化儀表板託管 (Vue 3 + Tailwind + xterm.js)
# ==============================================================================

import os
import sys
import subprocess
import platform
import logging
import asyncio
import yaml
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, JSONResponse
import uvicorn

from listener import RackListener
from services.ssh_bridge import SSHWebBridge
from services.homeassistant_service import HomeAssistantService
from services.pihole_service import PiHoleService

logger = logging.getLogger("RackMaster.Server")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")

def save_config(new_config: dict, config_path: str = CONFIG_PATH):
    cfg_copy = dict(new_config)
    if "devices" in cfg_copy:
        cleaned_devices = []
        for d in cfg_copy["devices"]:
            dev_clean = {
                k: v for k, v in dict(d).items()
                if k not in ["last_seen", "online", "metrics"]
            }
            cleaned_devices.append(dev_clean)
        cfg_copy["devices"] = cleaned_devices

    with open(config_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg_copy, f, allow_unicode=True, sort_keys=False)

def create_app(listener: Optional[RackListener] = None) -> FastAPI:
    """工廠函數：建立並裝配 Rack Master 伺服器應用實例"""
    if listener is None:
        listener = RackListener()

    app = FastAPI(
        title="Rack Master | Server & API Hub",
        description="機架集中控制與視覺化伺服器",
        version="2.0.0"
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def disable_html_cache(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.state.listener = listener
    app.state.config = listener.config

    # --- 生命週期事件 ---
    @app.on_event("startup")
    async def on_startup():
        await listener.start()

    @app.on_event("shutdown")
    async def on_shutdown():
        await listener.stop()

    # --- 設備與狀態 API ---
    @app.get("/api/devices")
    async def get_devices():
        devices = await listener.registry.get_all_devices()
        return {
            "master": listener.config.get("master"),
            "devices": devices
        }

    @app.get("/api/status")
    async def get_status_snapshot():
        return await listener.get_latest_snapshot()

    # --- Home Assistant 整合 API ---
    @app.get("/api/ha/status")
    async def get_ha_status():
        return await listener.ha.get_status()

    @app.post("/api/ha/toggle")
    async def toggle_ha_entity(payload: dict):
        entity_id = payload.get("entity_id")
        state = payload.get("state", "toggle")
        return await listener.ha.toggle_entity(entity_id, state)

    @app.get("/api/ha/yaml-sensors", response_class=PlainTextResponse)
    def get_ha_yaml_sensors():
        return HomeAssistantService.get_ha_yaml_template()

    @app.get("/api/ha/compose", response_class=PlainTextResponse)
    def get_ha_compose():
        return HomeAssistantService.get_docker_compose_template()

    # --- Tailscale 穿透 API ---
    @app.get("/api/tailscale/status")
    async def get_tailscale_status():
        return await listener.tailscale.get_status()

    @app.post("/api/tailscale/{action}")
    async def control_tailscale(action: str, subnet: str = Query("192.168.1.0/24")):
        return await listener.tailscale.control(action=action, params={"subnet": subnet})

    # --- Pi-hole DNS 防護 API ---
    @app.get("/api/pihole/summary")
    async def get_pihole_summary():
        return await listener.pihole.get_summary()

    @app.post("/api/pihole/{action}")
    async def control_pihole(action: str, duration: int = Query(0)):
        return await listener.pihole.control(action=action, duration=duration)

    @app.get("/api/pihole/compose", response_class=PlainTextResponse)
    def get_pihole_compose():
        return PiHoleService.get_docker_compose_template()

    # --- 局域網掃描與 NAS 總覽 ---
    @app.post("/api/discovery/scan")
    async def trigger_subnet_scan(subnet: str = Query("192.168.50")):
        asyncio.create_task(listener.scan_subnet(subnet_prefix=subnet, port=9100))
        return {"status": "scanning", "subnet": f"{subnet}.1 ~ 254"}

    @app.get("/api/nas/overview")
    async def get_nas_overview():
        data = await listener.get_latest_snapshot()
        return data.get("nas_overview", {})

    # --- 設備控制 (繼電器或 Agent 轉發) ---
    @app.post("/api/control/{device_id}/{action}")
    async def control_device(device_id: str, action: str, payload: dict = None):
        try:
            return await listener.execute_control(device_id, action, payload)
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"控制請求失敗: {str(e)}")

    # --- 🌙 夜間模式 (一鍵休眠 / 一鍵喚醒 / 排程設定) API ---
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
            dry_run=bool(payload.get("dry_run", False))
        )

    @app.post("/api/night-mode/wake")
    async def trigger_night_mode_wake(payload: dict = None):
        payload = payload or {}
        snap = await listener.get_latest_snapshot()
        return await listener.night_mode.wake_all(
            target_ids=payload.get("target_devices"),
            current_nodes=snap.get("nodes"),
            dry_run=bool(payload.get("dry_run", False))
        )

    @app.post("/api/night-mode/settings")
    async def update_night_mode_settings(payload: dict):
        snap = await listener.get_latest_snapshot()
        updated = listener.night_mode.update_settings(payload or {})
        return {"status": "success", "night_mode": listener.night_mode.get_status(snap.get("nodes")) or updated}

    # --- 遠端連線 (RDP 下載) ---
    @app.get("/api/remote/rdp/{device_id}")
    async def download_rdp_file(device_id: str):
        if device_id == "master_pi":
            host = "192.168.50.105"
            username = "nono-pi4-4g-02"
        else:
            device = await listener.registry.get_device(device_id)
            if not device:
                raise HTTPException(status_code=404, detail="設備不存在")
            host = device.get("ip")
            username = "root"

        rdp_content = f"""full address:s:{host}:3389
prompt for credentials:i:1
administrative session:i:1
username:s:{username}
screen mode id:i:2
use multimon:i:0
session bpp:i:32
"""
        return PlainTextResponse(
            content=rdp_content,
            media_type="application/x-rdp",
            headers={"Content-Disposition": f"attachment; filename=remote-{device_id}.rdp"}
        )

    # --- 🤖 邊緣 AI、大模型與智能體整合 API ---
    @app.get("/api/ai/status")
    async def get_ai_status():
        """取得 Xavier Ollama 推論引擎、Nano Open WebUI 及 OpenClaw 運行狀態與模型清單"""
        xavier_ip = "192.168.50.253"
        nano_ip = "192.168.50.229"

        # 1. Xavier Ollama (Port 11435)
        ollama_status = {"online": False, "models": [], "running": [], "host": f"http://{xavier_ip}:11435"}
        try:
            import urllib.request
            import json
            req = urllib.request.Request(f"http://{xavier_ip}:11435/api/tags", headers={"User-Agent": "RackMaster"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode())
                ollama_status["online"] = True
                ollama_status["models"] = data.get("models", [])
            try:
                ps_req = urllib.request.Request(f"http://{xavier_ip}:11435/api/ps", headers={"User-Agent": "RackMaster"})
                with urllib.request.urlopen(ps_req, timeout=1.5) as ps_resp:
                    ps_data = json.loads(ps_resp.read().decode())
                    ollama_status["running"] = ps_data.get("models", [])
            except Exception:
                pass
        except Exception as e:
            ollama_status["error"] = str(e)

        # 2. Nano Open WebUI (Port 3000)
        webui_status = {"online": False, "url": f"http://{nano_ip}:3000"}
        try:
            import urllib.request
            req = urllib.request.Request(f"http://{nano_ip}:3000/", headers={"User-Agent": "RackMaster"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if resp.status in [200, 302, 307]:
                    webui_status["online"] = True
        except Exception as e:
            webui_status["error"] = str(e)

        # 3. Nano OpenClaw (Port 18789)
        openclaw_status = {"online": False, "url": f"http://{nano_ip}:18789/#token=50915133", "token": "50915133"}
        try:
            import urllib.request
            req = urllib.request.Request(f"http://{nano_ip}:18789/", headers={"User-Agent": "RackMaster"})
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if resp.status in [200, 302, 307]:
                    openclaw_status["online"] = True
        except Exception as e:
            openclaw_status["error"] = str(e)

        return {
            "ollama": ollama_status,
            "open_webui": webui_status,
            "openclaw": openclaw_status
        }

    @app.post("/api/ai/generate")
    async def ai_generate_proxy(payload: dict):
        """轉發對話/推論請求給 Xavier Ollama"""
        xavier_ip = "192.168.50.253"
        model = payload.get("model", "qwen2.5:1.5b")
        prompt = payload.get("prompt", "你好")

        import httpx
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"http://{xavier_ip}:11435/api/generate",
                    json={"model": model, "prompt": prompt, "stream": False}
                )
                if resp.status_code == 200:
                    return resp.json()
                else:
                    raise HTTPException(status_code=resp.status_code, detail=resp.text)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Ollama 推論失敗: {str(e)}")

    @app.post("/api/ai/pull")
    async def ai_pull_proxy(payload: dict):
        """非同步觸發 Xavier Ollama 下載模型"""
        xavier_ip = "192.168.50.253"
        model_name = payload.get("name")
        if not model_name:
            raise HTTPException(status_code=400, detail="請指定模型名稱")

        async def _do_pull():
            import httpx
            try:
                async with httpx.AsyncClient(timeout=600.0) as client:
                    await client.post(
                        f"http://{xavier_ip}:11435/api/pull",
                        json={"name": model_name, "stream": False}
                    )
            except Exception as e:
                logger.error(f"Failed to pull model {model_name}: {e}")

        asyncio.create_task(_do_pull())
        return {"status": "pulling", "model": model_name, "message": f"模型 {model_name} 已開始在 Xavier 背景下載中"}

    # --- 即時 WebSocket 推播 ---
    @app.websocket("/ws/rack")
    async def websocket_rack_stream(websocket: WebSocket):
        await websocket.accept()
        interval = listener.config.get("server", {}).get("refresh_interval", 2.0)
        try:
            while True:
                data = await listener.get_latest_snapshot()
                await websocket.send_json(data)
                await asyncio.sleep(interval)
        except (WebSocketDisconnect, Exception):
            pass

    # --- Web SSH 終端機橋接 ---
    @app.websocket("/ws/ssh/{device_id}")
    async def websocket_ssh_terminal(
        websocket: WebSocket,
        device_id: str,
        username: str = Query("root"),
        password: str = Query(None),
        cols: int = Query(100),
        rows: int = Query(30)
    ):
        if device_id == "master_pi":
            target_ip = "127.0.0.1"
            username = username if username and username != "root" else "nono-pi4-4g-02"
            password = password or "50915133"
        elif device_id in ["rpi_4g_ha", "nono_pi4_4g"]:
            device = await listener.registry.get_device(device_id)
            target_ip = device.get("ip") if device else "192.168.50.12"
            username = username if username and username != "root" else "nono-pi4-4g"
            password = password or "50915133"
        else:
            device = await listener.registry.get_device(device_id)
            if not device:
                await websocket.accept()
                await websocket.send_text(f"\r\n\x1b[31m[錯誤]: 找不到設備 {device_id}\x1b[0m\r\n")
                await websocket.close()
                return
            target_ip = device.get("ip")
            username = username if username and username != "root" else device.get("ssh_user", "root")
            password = password or device.get("ssh_pass", "50915133")

        await SSHWebBridge.handle_ssh_session(
            websocket=websocket,
            host=target_ip,
            port=22,
            username=username,
            password=password,
            cols=cols,
            rows=rows
        )

    # --- 系統設定與動態設備管理 API ---
    @app.get("/api/settings")
    async def get_settings():
        return {
            "devices": await listener.registry.get_all_devices(),
            "services": {
                "switch": listener.config.get("switch", {}),
                "router": listener.config.get("router", {}),
                "homeassistant": listener.config.get("homeassistant", {}),
                "pihole": listener.config.get("pihole", {})
            }
        }

    @app.post("/api/settings/device")
    async def add_or_update_device(payload: dict):
        device_id = payload.get("id")
        if not device_id or not payload.get("name") or not payload.get("ip"):
            raise HTTPException(status_code=400, detail="缺少必要欄位 (id, name, ip)")

        new_dev = {
            "id": device_id,
            "name": payload.get("name"),
            "ip": payload.get("ip"),
            "port": int(payload.get("port", 9100)),
            "category": payload.get("category", "節點"),
            "type": payload.get("type", "rpi_worker"),
            "ssh_user": payload.get("ssh_user", "root"),
            "ssh_pass": payload.get("ssh_pass", "50915133")
        }

        cfg_devs = listener.config.get("devices", [])
        updated = False
        for i, d in enumerate(cfg_devs):
            if d.get("id") == device_id:
                cfg_devs[i] = new_dev
                updated = True
                break
        if not updated:
            cfg_devs.append(new_dev)
        listener.config["devices"] = cfg_devs
        save_config(listener.config)

        await listener.registry.add_or_update(new_dev)
        return {"status": "success", "device": new_dev, "action": "updated" if updated else "added"}

    @app.delete("/api/settings/device/{device_id}")
    async def remove_device(device_id: str):
        dev_list = listener.config.get("devices", [])
        listener.config["devices"] = [d for d in dev_list if d.get("id") != device_id]
        save_config(listener.config)
        await listener.registry.remove_device(device_id)
        return {"status": "deleted", "id": device_id}

    @app.post("/api/settings/devices/reorder")
    async def reorder_devices(payload: dict):
        order_ids = payload.get("order", [])
        if not isinstance(order_ids, list):
            raise HTTPException(status_code=400, detail="order 必須為字串列表")

        # 1. 更新內存註冊表順序
        await listener.registry.reorder_devices(order_ids)

        # 2. 更新 config.yaml 中的 devices 順序並持久化保存
        cfg_devs = listener.config.get("devices", [])
        dev_map = {d.get("id"): d for d in cfg_devs}
        new_cfg_devs = []
        for did in order_ids:
            if did in dev_map:
                new_cfg_devs.append(dev_map[did])
        for d in cfg_devs:
            if d.get("id") not in order_ids:
                new_cfg_devs.append(d)

        listener.config["devices"] = new_cfg_devs
        save_config(listener.config)

        # 3. 立即重整現有快照中的節點排序
        if listener._latest_snapshot and "nodes" in listener._latest_snapshot:
            raw_nodes = listener._latest_snapshot["nodes"]
            new_nodes = {}
            for did in order_ids:
                if did in raw_nodes:
                    new_nodes[did] = raw_nodes[did]
            for did, node in raw_nodes.items():
                if did not in new_nodes:
                    new_nodes[did] = node
            listener._latest_snapshot["nodes"] = new_nodes

        return {
            "status": "success",
            "message": "設備順序已成功更新並保存至系統配置",
            "order": [d.get("id") for d in new_cfg_devs]
        }

    @app.post("/api/settings/services")
    async def save_services(payload: dict):
        if "switch" in payload:
            listener.config["switch"] = {**listener.config.get("switch", {}), **payload["switch"]}
        if "router" in payload:
            listener.config["router"] = {**listener.config.get("router", {}), **payload["router"]}
        if "homeassistant" in payload:
            listener.config["homeassistant"] = {**listener.config.get("homeassistant", {}), **payload["homeassistant"]}
        if "pihole" in payload:
            listener.config["pihole"] = {**listener.config.get("pihole", {}), **payload["pihole"]}

        save_config(listener.config)
        listener.reload_config()
        return {"status": "success", "message": "基礎服務設定已更新並立即套用"}

    # --- 系統版本與一鍵更新 API ---
    @app.get("/api/system/version")
    async def get_system_version():
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        commit = "latest"
        commit_date = ""
        commit_msg = "Rack Master Controller"
        branch = "main"
        try:
            res = subprocess.run(
                ["git", "log", "-1", "--format=%h|%cd|%s", "--date=short"],
                cwd=repo_root, capture_output=True, text=True, timeout=3
            )
            if res.returncode == 0 and res.stdout.strip():
                parts = res.stdout.strip().split("|", 2)
                commit = parts[0]
                if len(parts) > 1: commit_date = parts[1]
                if len(parts) > 2: commit_msg = parts[2]

            b_res = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=repo_root, capture_output=True, text=True, timeout=2
            )
            if b_res.returncode == 0 and b_res.stdout.strip():
                branch = b_res.stdout.strip()
        except Exception as e:
            logger.warning(f"Failed to get git version: {e}")

        return {
            "commit": commit,
            "date": commit_date,
            "message": commit_msg,
            "branch": branch,
            "repo_url": "https://github.com/Nono0325/Nono-switch",
            "install_master_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash",
            "update_master_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash",
            "install_agent_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash",
            "update_agent_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update-agent.sh | bash",
            "install_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash",
            "update_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash"
        }

    @app.post("/api/system/update")
    async def trigger_system_update():
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        update_script = os.path.join(repo_root, "update.sh")

        if os.path.exists(update_script) and platform.system().lower() != "windows":
            cmd = f"nohup bash '{update_script}' > /tmp/rack_master_update.log 2>&1 &"
            subprocess.Popen(cmd, shell=True, cwd=repo_root)
            return {
                "status": "success",
                "message": "已成功觸發一鍵自動化更新！服務將在數秒內拉取最新版本並重新啟動。"
            }
        else:
            try:
                res = subprocess.run(["git", "pull", "origin", "main"], cwd=repo_root, capture_output=True, text=True, timeout=15)
                return {
                    "status": "success",
                    "message": f"代碼已拉取更新: {res.stdout.strip() or '已是最新版'}"
                }
            except Exception as e:
                return {"status": "error", "detail": str(e)}

    # --- 靜態網頁託管 (Vue 3 儀表板) ---
    static_dir = os.path.join(os.path.dirname(__file__), "static")
    if os.path.exists(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return app

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    print("🚀 啟動獨立 Rack Master Web API 伺服器...")
    server_app = create_app()
    uvicorn.run(server_app, host="0.0.0.0", port=8080)
