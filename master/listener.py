# ==============================================================================
#  Rack Master - 監聽與採集模組 (Listener & Prober Daemon)
#  職責:
#    1. UDP 廣播監聽 (Port 9102 設備自適應發現)
#    2. 網路與節點探測 (CM754 交換機 ICMP/Web 探測、Agent 9100 端口定時輪詢)
#    3. 整合 Home Assistant、Pi-hole、Tailscale 與 GPIO 繼電器硬體
#    4. 快取機架最新指標快照供伺服器端 (Server) 讀取與 WebSocket 推播
# ==============================================================================

import os
import sys
import asyncio
import logging
import yaml
import httpx
from typing import Dict, Any, Optional

from services.gpio_controller import GPIOController
from services.discovery import DeviceRegistry, DiscoveryService
from services.collector import MetricsCollector
from services.pihole_service import PiHoleService
from services.tailscale_service import TailscaleService
from services.homeassistant_service import HomeAssistantService
from services.night_mode_service import NightModeService

logger = logging.getLogger("RackMaster.Listener")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")

class RackListener:
    """機架集中監聽、設備自適應發現與健康狀態採集核心"""
    def __init__(self, config_path: str = CONFIG_PATH):
        self.config_path = config_path
        self.config = self._load_config()
        
        initial_devices = self.config.get("devices", [])
        self.registry = DeviceRegistry(initial_devices=initial_devices)
        self.discovery = DiscoveryService(self.registry, broadcast_port=9102)
        self.gpio = GPIOController(self.config.get("gpio", {}))
        self.collector = MetricsCollector(self.config, self.registry)
        self.pihole = PiHoleService(self.config)
        self.tailscale = TailscaleService(self.config)
        self.ha = HomeAssistantService(self.config)
        self.night_mode = NightModeService(
            self.config,
            self.registry,
            self.gpio,
            save_config_fn=self._save_config
        )

        self._running = False
        self._tasks = []
        self._latest_snapshot: Dict[str, Any] = {}

    def _load_config(self) -> dict:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def _save_config(self, cfg: dict):
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)

    def reload_config(self):
        """熱重載設定檔並更新各監聽服務參數"""
        self.config = self._load_config()
        self.collector.cm754_ip = self.config.get("switch", {}).get("ip", self.collector.cm754_ip)
        self.collector.cm754_username = self.config.get("switch", {}).get("username", self.collector.cm754_username)
        self.collector.cm754_password = self.config.get("switch", {}).get("password", self.collector.cm754_password)
        if hasattr(self.collector, "cm754_probe"):
            from services.cm754_probe import CM754Probe
            self.collector.cm754_probe = CM754Probe(
                self.collector.cm754_ip,
                self.collector.cm754_username,
                self.collector.cm754_password
            )
        self.collector.router_ip = self.config.get("router", {}).get("ip", getattr(self.collector, "router_ip", "192.168.50.1"))
        self.collector.router_username = self.config.get("router", {}).get("username", getattr(self.collector, "router_username", "Nono"))
        self.collector.router_password = self.config.get("router", {}).get("password", getattr(self.collector, "router_password", "50915133"))
        if hasattr(self.collector, "router_probe"):
            from services.asus_router_probe import AsusRouterProbe
            self.collector.router_probe = AsusRouterProbe(
                self.collector.router_ip,
                self.collector.router_username,
                self.collector.router_password
            )
        if hasattr(self, "night_mode"):
            self.night_mode.reload_from_config(self.config)

    async def start(self):
        """啟動所有背景監聽任務 (UDP 廣播監聽與週期性數據採集)"""
        if self._running:
            return
        self._running = True
        logger.info("啟動機架監聽核心 (RackListener)...")

        # 1. 註冊種子設備
        for dev in self.config.get("devices", []):
            await self.registry.register(dev)

        # 2. 啟動 UDP 廣播監聽 (9102 端口)
        udp_task = asyncio.create_task(self.discovery.start_udp_listener())
        self._tasks.append(udp_task)

        # 3. 啟動週期性採集輪詢任務
        poll_task = asyncio.create_task(self._poll_loop())
        self._tasks.append(poll_task)

        logger.info("✓ UDP 設備發現監聽器與指標採集輪詢已成功啟動！")

    async def _poll_loop(self):
        """背景定時輪詢監聽所有機架節點、交換機與服務"""
        interval = self.config.get("server", {}).get("refresh_interval", 2.0)
        while self._running:
            try:
                snapshot = await self.collector.collect_all()
                snapshot["night_mode"] = self.night_mode.get_status(snapshot.get("nodes"))
                self._latest_snapshot = snapshot
                await self.night_mode.check_schedule(snapshot.get("nodes"))
            except Exception as e:
                logger.error(f"監聽採集輪詢異常: {e}")
            await asyncio.sleep(interval)

    async def get_latest_snapshot(self) -> Dict[str, Any]:
        """獲取最新快照 (若無快照則立即採集一次)"""
        if self._latest_snapshot:
            self._latest_snapshot["night_mode"] = self.night_mode.get_status(self._latest_snapshot.get("nodes"))
            return self._latest_snapshot
        snap = await self.collector.collect_all()
        snap["night_mode"] = self.night_mode.get_status(snap.get("nodes"))
        return snap

    async def scan_subnet(self, subnet_prefix: str = "192.168.50", port: int = 9100):
        """觸發主動式局域網網段掃描探測"""
        await self.discovery.scan_subnet(subnet_prefix=subnet_prefix, port=port)

    async def execute_control(self, device_id: str, action: str, payload: dict = None) -> dict:
        """執行硬體電源控制 (GPIO 繼電器) 或轉發至受控節點 Agent 執行"""
        payload = payload or {}

        if action == "power_short_press":
            ok = self.gpio.short_power_press(device_id)
            return {"status": "success" if ok else "failed", "action": "power_short_press"}
        elif action == "power_long_press":
            ok = self.gpio.long_power_press(device_id)
            return {"status": "success" if ok else "failed", "action": "power_long_press"}

        device = await self.registry.get_device(device_id)
        if not device:
            raise KeyError(f"設備 {device_id} 不存在")

        ip = device.get("ip")
        port = device.get("port", 9100)
        url_base = f"http://{ip}:{port}"

        async with httpx.AsyncClient() as client:
            if action == "reboot":
                r = await client.post(f"{url_base}/api/reboot", timeout=3.0)
                return r.json()
            elif action == "poweroff":
                r = await client.post(f"{url_base}/api/poweroff", timeout=3.0)
                return r.json()
            elif action == "suspend":
                r = await client.post(f"{url_base}/api/suspend", timeout=3.0)
                return r.json()
            elif action == "power_mode":
                mode_id = payload.get("mode_id", 0)
                r = await client.post(f"{url_base}/api/power-mode/{mode_id}", timeout=5.0)
                return r.json()
            else:
                raise ValueError(f"不支援的操作: {action}")

    async def stop(self):
        """停止所有監聽任務"""
        self._running = False
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        logger.info("已停止機架監聽核心。")

    async def run_forever(self):
        """獨立守護行程運行入口"""
        await self.start()
        try:
            while self._running:
                await asyncio.sleep(1)
        except (asyncio.CancelledError, KeyboardInterrupt):
            await self.stop()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    print("🚀 啟動獨立機架監聽採集守護程式 (Rack Master Listener Daemon)...")
    listener = RackListener()
    try:
        asyncio.run(listener.run_forever())
    except KeyboardInterrupt:
        print("\n已安全退出監聽守護行程。")
