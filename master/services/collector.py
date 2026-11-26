import asyncio
import httpx
import psutil
import time
import os
import socket
from services.cm754_probe import CM754Probe
from services.discovery import DeviceRegistry
from services.pihole_service import PiHoleService
from services.tailscale_service import TailscaleService
from services.homeassistant_service import HomeAssistantService

class MetricsCollector:
    def __init__(self, config: dict, registry: DeviceRegistry):
        self.config = config
        self.registry = registry
        sw_cfg = config.get("switch", {})
        self.cm754_ip = sw_cfg.get("ip", "192.168.50.8")
        self.cm754_username = sw_cfg.get("username", "Nono_Switch")
        self.cm754_password = sw_cfg.get("password", "50915133")
        self.cm754_probe = CM754Probe(self.cm754_ip, self.cm754_username, self.cm754_password)
        self.gpio_pins = config.get("gpio", {}).get("pins", {})
        self.pihole_service = PiHoleService(config)
        self.tailscale_service = TailscaleService(config)
        self.ha_service = HomeAssistantService(config)

    def assign_category(self, caps: list, dev_type: str) -> str:
        if "switch" in caps or dev_type == "switch":
            return "網路"
        elif "gpu" in caps:
            return "算力"
        elif "controller" in caps or "homeassistant" in caps or dev_type == "master":
            return "中控"
        elif "pcie_nas" in caps:
            return "儲存"
        return "節點"

    def get_master_metrics(self) -> dict:
        cpu_percent = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        root_path = os.path.abspath(os.sep)
        try:
            disk = psutil.disk_usage(root_path)
            disk_percent = disk.percent
        except Exception:
            disk_percent = 25.0

        temp = None
        thermal_path = "/sys/class/thermal/thermal_zone0/temp"
        if os.path.exists(thermal_path):
            try:
                with open(thermal_path, "r") as f:
                    temp = round(int(f.read().strip()) / 1000.0, 1)
            except Exception:
                temp = None

        caps = ["controller", "nas_manager", "gpio", "pihole", "tailscale", "homeassistant", "ssh", "remote_desktop"]

        local_ip = "127.0.0.1"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            local_ip = "192.168.50.105"

        return {
            "id": "master_pi",
            "name": self.config.get("master", {}).get("name", "Raspberry Pi 4 (4GB) - Controller"),
            "role": "Master Controller",
            "type": "master",
            "category": "中控",
            "ip": local_ip,
            "online": True,
            "capabilities": caps,
            "has_gpio_relay": False,
            "remote_desktop": {
                "novnc_url": f"http://{local_ip}:6080/vnc.html?autoconnect=true&resize=remote",
                "rdp_port": 3389,
                "vnc_port": 5900,
                "username": "nono-pi4-4g-02"
            },
            "cpu_percent": cpu_percent,
            "memory": {
                "total_gb": round(mem.total / (1024**3), 2),
                "used_gb": round(mem.used / (1024**3), 2),
                "percent": mem.percent
            },
            "disk_percent": disk_percent,
            "temp_c": temp,
            "uptime_secs": int(time.time() - psutil.boot_time())
        }

    async def fetch_agent_metrics(self, client: httpx.AsyncClient, dev: dict) -> dict:
        dev_id = dev["id"]
        ip = dev.get("ip")
        port = dev.get("port", 9100)
        url = f"http://{ip}:{port}/api/status"

        result = dict(dev)
        result["has_gpio_relay"] = dev_id in self.gpio_pins

        try:
            resp = await client.get(url, timeout=1.8)
            if resp.status_code == 200:
                data = resp.json()
                result.update(data)
                result["online"] = True

                if "pcie_nas" in result.get("capabilities", []):
                    try:
                        storage_resp = await client.get(f"http://{ip}:{port}/api/nas/storage", timeout=2.0)
                        if storage_resp.status_code == 200:
                            result["storage"] = storage_resp.json()
                    except Exception:
                        pass

                caps = result.get("capabilities", [])
                result["category"] = self.assign_category(caps, result.get("type", ""))
                return result
        except Exception:
            pass

        result["online"] = False
        caps = result.get("capabilities", [])
        result["category"] = self.assign_category(caps, result.get("type", ""))
        return result

    async def collect_all(self) -> dict:
        await self.registry.prune_stale(timeout_secs=20.0)

        # 1. 本機指標
        master_data = self.get_master_metrics()

        # 2. 交換機探測
        loop = asyncio.get_running_loop()
        cm754_data = await loop.run_in_executor(None, self.cm754_probe.get_switch_data)
        cm754_data["id"] = "cm754"
        cm754_data["name"] = self.config.get("switch", {}).get("name", cm754_data.get("name", "Nono-Switch"))
        cm754_data["type"] = "switch"
        cm754_data["category"] = "網路"
        cm754_data["capabilities"] = ["switch", "2.5g_ports", "10g_sfp", "web_managed"]
        cm754_data["has_gpio_relay"] = False

        # 3. 動態受控節點並行拉取
        registered_devs = await self.registry.get_all_devices()
        async with httpx.AsyncClient() as client:
            tasks = [self.fetch_agent_metrics(client, dev) for dev in registered_devs]
            agent_results = await asyncio.gather(*tasks)

        nodes = {item["id"]: item for item in agent_results}
        nodes["master_pi"] = master_data
        nodes["cm754"] = cm754_data

        # 4. 彙整 NAS 儲存
        nas_overview = self.aggregate_nas(nodes)

        # 5. 獲取 Pi-hole DNS 防護狀態
        pihole_summary = await self.pihole_service.get_summary()

        # 6. 獲取 Tailscale 狀態
        tailscale_status = await self.tailscale_service.get_status()

        # 7. 獲取 Home Assistant 智慧家庭實體狀態
        ha_status = await self.ha_service.get_status()

        return {
            "timestamp": time.time(),
            "nodes": nodes,
            "nas_overview": nas_overview,
            "pihole": pihole_summary,
            "tailscale": tailscale_status,
            "homeassistant": ha_status
        }

    def aggregate_nas(self, nodes: dict) -> dict:
        total_ssd_gb = 0.0
        used_ssd_gb = 0.0
        total_hdd_gb = 0.0
        used_hdd_gb = 0.0
        all_disks = []

        for node_id, node in nodes.items():
            if "storage" in node and "summary" in node["storage"]:
                s = node["storage"]["summary"]
                total_ssd_gb += s.get("total_ssd_gb", 0)
                used_ssd_gb += s.get("used_ssd_gb", 0)
                total_hdd_gb += s.get("total_hdd_gb", 0)
                used_hdd_gb += s.get("used_hdd_gb", 0)
                for d in node["storage"].get("disks", []):
                    d_copy = dict(d)
                    d_copy["host"] = node.get("name", node_id)
                    all_disks.append(d_copy)

        return {
            "total_ssd_gb": round(total_ssd_gb, 1),
            "used_ssd_gb": round(used_ssd_gb, 1),
            "free_ssd_gb": round(max(0.0, total_ssd_gb - used_ssd_gb), 1),
            "total_hdd_gb": round(total_hdd_gb, 1),
            "used_hdd_gb": round(used_hdd_gb, 1),
            "free_hdd_gb": round(max(0.0, total_hdd_gb - used_hdd_gb), 1),
            "total_capacity_tb": round((total_ssd_gb + total_hdd_gb) / 1024.0, 2),
            "disks": all_disks
        }
