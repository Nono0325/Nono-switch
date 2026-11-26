import os
import sys
import subprocess
import platform
import logging
import asyncio
import yaml
import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
import uvicorn

logger = logging.getLogger("RackMaster.Main")

from services.gpio_controller import GPIOController
from services.discovery import DeviceRegistry, DiscoveryService
from services.collector import MetricsCollector
from services.ssh_bridge import SSHWebBridge
from services.pihole_service import PiHoleService
from services.tailscale_service import TailscaleService
from services.homeassistant_service import HomeAssistantService

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")
config = {}
if os.path.exists(CONFIG_PATH):
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}

app = FastAPI(title="Rack Master | NAS, Pi-hole, Tailscale & Home Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

initial_devices = config.get("devices", [])

# 初始化各核心服務 (不寫死設備，採用動態註冊)
registry = DeviceRegistry(initial_devices=initial_devices)
discovery = DiscoveryService(registry, broadcast_port=9102)
gpio = GPIOController(config.get("gpio", {}))
collector = MetricsCollector(config, registry)
pihole = PiHoleService(config)
tailscale = TailscaleService(config)
ha = HomeAssistantService(config)

@app.on_event("startup")
async def startup_event():
    for d in initial_devices:
        await registry.register(d)
    asyncio.create_task(discovery.start_udp_listener())

@app.get("/api/devices")
async def get_devices():
    devices = await registry.get_all_devices()
    return {
        "master": config.get("master"),
        "devices": devices
    }

@app.get("/api/status")
async def get_status_snapshot():
    return await collector.collect_all()

# --- Home Assistant API ---
@app.get("/api/ha/status")
async def get_ha_status():
    """獲取 Home Assistant 在線狀態與常用實體"""
    return await ha.get_status()

@app.post("/api/ha/toggle")
async def toggle_ha_entity(payload: dict):
    """控制 Home Assistant 實體開關 (entity_id, state)"""
    entity_id = payload.get("entity_id")
    state = payload.get("state", "toggle")
    return await ha.toggle_entity(entity_id, state)

@app.get("/api/ha/yaml-sensors", response_class=PlainTextResponse)
def get_ha_yaml_sensors():
    """生成將機架數據自動導入 Home Assistant 的 configuration.yaml 片段"""
    return HomeAssistantService.get_ha_yaml_template()

@app.get("/api/ha/compose", response_class=PlainTextResponse)
def get_ha_compose():
    return HomeAssistantService.get_docker_compose_template()

# --- Tailscale API ---
@app.get("/api/tailscale/status")
async def get_tailscale_status():
    return await tailscale.get_status()

@app.post("/api/tailscale/{action}")
async def control_tailscale(action: str, subnet: str = Query("192.168.1.0/24")):
    return await tailscale.control(action=action, params={"subnet": subnet})

# --- Pi-hole API ---
@app.get("/api/pihole/summary")
async def get_pihole_summary():
    return await pihole.get_summary()

@app.post("/api/pihole/{action}")
async def control_pihole(action: str, duration: int = Query(0)):
    return await pihole.control(action=action, duration=duration)

@app.get("/api/pihole/compose", response_class=PlainTextResponse)
def get_pihole_compose():
    return PiHoleService.get_docker_compose_template()

# --- 局域網掃描與 NAS 總覽 ---
@app.post("/api/discovery/scan")
async def trigger_subnet_scan(subnet: str = Query("192.168.1")):
    asyncio.create_task(discovery.scan_subnet(subnet_prefix=subnet, port=9100))
    return {"status": "scanning", "subnet": f"{subnet}.1 ~ 254"}

@app.get("/api/nas/overview")
async def get_nas_overview():
    data = await collector.collect_all()
    return data.get("nas_overview", {})

# --- 動態節點控制 ---
@app.post("/api/control/{device_id}/{action}")
async def control_device(device_id: str, action: str, payload: dict = None):
    payload = payload or {}

    if action == "power_short_press":
        ok = gpio.short_power_press(device_id)
        return {"status": "success" if ok else "failed", "action": "power_short_press"}
    elif action == "power_long_press":
        ok = gpio.long_power_press(device_id)
        return {"status": "success" if ok else "failed", "action": "power_long_press"}

    device = await registry.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail=f"設備 {device_id} 不存在")

    ip = device.get("ip")
    port = device.get("port", 9100)
    url_base = f"http://{ip}:{port}"

    async with httpx.AsyncClient() as client:
        try:
            if action == "reboot":
                r = await client.post(f"{url_base}/api/reboot", timeout=3.0)
                return r.json()
            elif action == "poweroff":
                r = await client.post(f"{url_base}/api/poweroff", timeout=3.0)
                return r.json()
            elif action == "power_mode":
                mode_id = payload.get("mode_id", 0)
                r = await client.post(f"{url_base}/api/power-mode/{mode_id}", timeout=5.0)
                return r.json()
            else:
                raise HTTPException(status_code=400, detail=f"不支援的操作: {action}")
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Agent 請求失敗: {str(e)}")

@app.websocket("/ws/rack")
async def websocket_rack_stream(websocket: WebSocket):
    await websocket.accept()
    interval = config.get("server", {}).get("refresh_interval", 2.0)
    try:
        while True:
            data = await collector.collect_all()
            await websocket.send_json(data)
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass

@app.get("/api/remote/rdp/{device_id}")
async def download_rdp_file(device_id: str):
    """生成 Windows 遠端桌面 (.rdp) 設定檔供一鍵連線"""
    if device_id == "master_pi":
        host = "192.168.50.105"
        username = "nono-pi4-4g-02"
    else:
        device = await registry.get_device(device_id)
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
        if not username or username == "root":
            username = "nono-pi4-4g-02"
        if not password:
            password = "50915133"
    elif device_id in ["rpi_4g_ha", "nono_pi4_4g"]:
        device = await registry.get_device(device_id)
        target_ip = device.get("ip") if device else "192.168.50.12"
        if not username or username == "root":
            username = "nono-pi4-4g"
        if not password:
            password = "50915133"
    else:
        device = await registry.get_device(device_id)
        if not device:
            await websocket.accept()
            await websocket.send_text(f"\r\n\x1b[31m[錯誤]: 找不到設備 {device_id}\x1b[0m\r\n")
            await websocket.close()
            return
        target_ip = device.get("ip")
        if not username or username == "root":
            username = device.get("ssh_user", username or "root")
        if not password:
            password = device.get("ssh_pass", "50915133")

    await SSHWebBridge.handle_ssh_session(
        websocket=websocket,
        host=target_ip,
        port=22,
        username=username,
        password=password,
        cols=cols,
        rows=rows
    )

def save_config(new_config: dict):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(new_config, f, allow_unicode=True, sort_keys=False)

# --- 系統設定與設備管理 API ---
@app.get("/api/settings")
async def get_settings():
    """獲取當前所有配置與設備列表"""
    devices = await registry.get_all_devices()
    return {
        "status": "success",
        "devices": devices,
        "services": {
            "switch": config.get("switch", {}),
            "homeassistant": {
                "enabled": config.get("homeassistant", {}).get("enabled", True),
                "url": config.get("homeassistant", {}).get("url", ""),
                "access_token": config.get("homeassistant", {}).get("access_token", "")
            },
            "pihole": config.get("pihole", {}),
            "tailscale": config.get("tailscale", {}),
            "master": config.get("master", {})
        }
    }

@app.post("/api/settings/device")
async def save_device(payload: dict):
    """新增或修改機器設備與 IP"""
    dev_id = str(payload.get("id", "")).strip()
    name = str(payload.get("name", "")).strip()
    ip = str(payload.get("ip", "")).strip()
    port = int(payload.get("port", 9100))
    dev_type = str(payload.get("type", "rpi_worker")).strip()
    category = str(payload.get("category", "節點")).strip()
    ssh_user = str(payload.get("ssh_user", "root")).strip()
    ssh_pass = str(payload.get("ssh_pass", "50915133")).strip()
    capabilities = payload.get("capabilities", ["worker", "ssh"])

    if not dev_id or not name or not ip:
        raise HTTPException(status_code=400, detail="設備 ID、名稱與 IP 不得為空")

    dev_entry = {
        "id": dev_id,
        "name": name,
        "ip": ip,
        "port": port,
        "type": dev_type,
        "category": category,
        "ssh_user": ssh_user,
        "ssh_pass": ssh_pass,
        "capabilities": capabilities
    }

    # 1. 寫入 config.yaml
    dev_list = config.setdefault("devices", [])
    found = False
    for i, d in enumerate(dev_list):
        if d.get("id") == dev_id:
            dev_list[i] = {**d, **dev_entry}
            found = True
            break
    if not found:
        dev_list.append(dev_entry)

    save_config(config)

    # 2. 動態熱載入至 registry
    await registry.add_or_update(dev_entry)

    return {"status": "success", "device": dev_entry}

@app.delete("/api/settings/device/{device_id}")
async def delete_device(device_id: str):
    """刪除設備"""
    if device_id in ["master_pi", "cm754"]:
        raise HTTPException(status_code=400, detail="主控端與核心交換機為基礎設施，不得刪除")

    # 1. 從 config.yaml 移除
    dev_list = config.get("devices", [])
    config["devices"] = [d for d in dev_list if d.get("id") != device_id]
    save_config(config)

    # 2. 從 registry 移除
    await registry.remove_device(device_id)

    return {"status": "deleted", "id": device_id}

@app.post("/api/settings/services")
async def save_services(payload: dict):
    """更新核心基礎服務 (交換機、Home Assistant、Pi-hole) 之 IP 與連線參數"""
    # 更新交換機
    if "switch" in payload:
        config["switch"] = {**config.get("switch", {}), **payload["switch"]}
        collector.cm754_ip = config["switch"].get("ip", collector.cm754_ip)
        collector.cm754_username = config["switch"].get("username", collector.cm754_username)
        collector.cm754_password = config["switch"].get("password", collector.cm754_password)
        from services.cm754_probe import CM754Probe
        collector.cm754_probe = CM754Probe(collector.cm754_ip, collector.cm754_username, collector.cm754_password)

    # 更新 Home Assistant
    if "homeassistant" in payload:
        config["homeassistant"] = {**config.get("homeassistant", {}), **payload["homeassistant"]}
        ha.ha_url = config["homeassistant"].get("url", ha.ha_url).rstrip("/")
        ha.token = config["homeassistant"].get("access_token", ha.token)
        collector.ha_service.ha_url = ha.ha_url
        collector.ha_service.token = ha.token

    # 更新 Pi-hole
    if "pihole" in payload:
        config["pihole"] = {**config.get("pihole", {}), **payload["pihole"]}
        pihole.api_url = config["pihole"].get("api_url", pihole.api_url)
        pihole.admin_ui = config["pihole"].get("admin_ui_url", pihole.admin_ui)
        collector.pihole_service.api_url = pihole.api_url
        collector.pihole_service.admin_ui = pihole.admin_ui

    save_config(config)
    return {"status": "success", "message": "基礎服務設定已更新並立即套用"}

@app.get("/api/system/version")
async def get_system_version():
    """獲取當前系統 Git 版本與 Commit 資訊"""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    commit = "latest"
    commit_date = ""
    commit_msg = "Rack Master Controller"
    branch = "main"
    try:
        res = subprocess.run(
            ["git", "log", "-1", "--format=%h|%cd|%s", "--date=short"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=3
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = res.stdout.strip().split("|", 2)
            commit = parts[0]
            if len(parts) > 1: commit_date = parts[1]
            if len(parts) > 2: commit_msg = parts[2]
            
        b_res = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=2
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
        "install_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash",
        "update_command": "curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash"
    }

@app.post("/api/system/update")
async def trigger_system_update():
    """觸發系統一鍵更新 (Git Pull + 依賴更新 + 服務平滑重啟)"""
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

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

if __name__ == "__main__":
    server_conf = config.get("server", {})
    host = server_conf.get("host", "0.0.0.0")
    port = server_conf.get("port", 8080)
    print(f"啟動 Rack Master 控制中心: http://{host}:{port}")
    uvicorn.run("main:app", host=host, port=port, reload=False)
