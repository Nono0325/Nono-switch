import asyncio
import socket
import json
import logging
import time
import httpx

logger = logging.getLogger("RackMaster.Discovery")

class DeviceRegistry:
    """動態設備註冊表 (支援動態發現、自動適配、免寫死 IP)"""
    def __init__(self, initial_devices: list = None):
        # 內存動態設備列表: id -> device_info
        self.devices = {}
        self.lock = asyncio.Lock()
        if initial_devices:
            for d in initial_devices:
                dev_copy = dict(d)
                dev_copy["online"] = False
                dev_copy["last_seen"] = time.time()
                self.devices[dev_copy["id"]] = dev_copy

    async def register(self, info: dict):
        dev_id = info.get("id")
        if not dev_id:
            return
        async with self.lock:
            ip = info.get("ip")

            # 1. IP 關鍵設備自動矯正 (保證 Xavier 與 Nano 正確識別，絕不混淆)
            if ip == "192.168.50.253" or "xavier" in str(info.get("name", "")).lower() or "xavier" in str(dev_id).lower():
                dev_id = "jetson_agx"
                info["id"] = "jetson_agx"
                info["name"] = "Jetson AGX Xavier Developer Kit"
                info["category"] = "算力"
                info["type"] = "jetson"
                info["ssh_user"] = "mark"
                info["ssh_pass"] = "ingrenn"
            elif ip in ("192.168.50.229", "192.168.50.31") or (("nano" in str(info.get("name", "")).lower() or "nano" in str(dev_id).lower()) and ip != "192.168.50.253"):
                dev_id = "jetson_nano"
                info["id"] = "jetson_nano"
                info["name"] = "Nono-Jetson_Nano"
                info["category"] = "算力"
                info["type"] = "jetson"
                info["ssh_user"] = "nono-jetson-nano"
                info["ssh_pass"] = "50915133"
                if ip == "192.168.50.31" and self.devices.get("jetson_nano", {}).get("ip") == "192.168.50.229":
                    info["ip"] = "192.168.50.229"
                    ip = "192.168.50.229"
            elif ip == "192.168.50.13" and self.devices.get("rpi_4g_ha", {}).get("ip") == "192.168.50.12":
                dev_id = "rpi_4g_ha"
                info["id"] = "rpi_4g_ha"
                info["ip"] = "192.168.50.12"
                ip = "192.168.50.12"

            # 2. IP 智慧綁定: 若發現的 IP 屬於已設定的種子設備，自動繼承其專屬名稱與 SSH 認證配置
            target_id = dev_id
            for cid, cdev in self.devices.items():
                if cdev.get("ip") and cdev.get("ip") == info.get("ip"):
                    target_id = cid
                    info["name"] = cdev.get("name", info.get("name"))
                    if "ssh_user" in cdev:
                        info["ssh_user"] = cdev["ssh_user"]
                    if "ssh_pass" in cdev:
                        info["ssh_pass"] = cdev["ssh_pass"]
                    break

            # 3. 清理同一 IP 的舊/重複 ID 條目 (例如以前殘留的 nono_jetson_nano_desktop 或錯誤命名的條目)
            if ip:
                stale_ids = [
                    cid for cid, cdev in self.devices.items()
                    if cid != target_id and cdev.get("ip") == ip
                ]
                for sid in stale_ids:
                    del self.devices[sid]
                    logger.info(f"[自動發現] 清理重複/舊 IP 設備條目: {sid} (IP: {ip})")

            existing = self.devices.get(target_id, {})
            info["id"] = target_id
            info["last_seen"] = time.time()
            info["online"] = True
            info["metrics"] = existing.get("metrics", {})
            self.devices[target_id] = {**existing, **info}
            logger.info(f"[自動發現] 註冊/更新設備: {self.devices[target_id].get('name')} ({target_id}) @ {info.get('ip')}:{info.get('port')}")

    async def add_or_update(self, info: dict):
        dev_id = info.get("id")
        if not dev_id:
            return
        async with self.lock:
            existing = self.devices.get(dev_id, {})
            merged = {**existing, **info}
            merged["last_seen"] = time.time()
            self.devices[dev_id] = merged
            logger.info(f"[手動設定] 儲存/更新設備: {merged.get('name')} ({dev_id}) @ {merged.get('ip')}:{merged.get('port')}")

    async def remove_device(self, dev_id: str):
        async with self.lock:
            if dev_id in self.devices:
                del self.devices[dev_id]
                logger.info(f"[手動設定] 移除設備: {dev_id}")

    async def reorder_devices(self, order_ids: list):
        """依據指定 ID 列表重新排序設備清單"""
        async with self.lock:
            new_devices = {}
            for did in order_ids:
                if did in self.devices:
                    new_devices[did] = self.devices[did]
            for did, dev in self.devices.items():
                if did not in new_devices:
                    new_devices[did] = dev
            self.devices = new_devices
            logger.info(f"[設備排序] 已調整設備順序: {list(self.devices.keys())}")

    async def get_all_devices(self):
        async with self.lock:
            return list(self.devices.values())

    async def get_device(self, dev_id: str):
        async with self.lock:
            return self.devices.get(dev_id)

    async def update_metrics(self, dev_id: str, metrics: dict):
        async with self.lock:
            if dev_id in self.devices:
                clean_metrics = {k: v for k, v in metrics.items() if k != "metrics"}
                self.devices[dev_id]["metrics"] = clean_metrics
                self.devices[dev_id]["last_seen"] = time.time()
                self.devices[dev_id]["online"] = clean_metrics.get("online", True)

    async def prune_stale(self, timeout_secs: float = 30.0):
        """將超過超時時間未通訊的動態設備標記為離線"""
        now = time.time()
        async with self.lock:
            for dev_id, dev in self.devices.items():
                if dev.get("type") != "master" and (now - dev.get("last_seen", 0)) > timeout_secs:
                    dev["online"] = False
                    if "metrics" in dev:
                        dev["metrics"]["online"] = False

class DiscoveryService:
    def __init__(self, registry: DeviceRegistry, broadcast_port: int = 9102):
        self.registry = registry
        self.broadcast_port = broadcast_port
        self.running = False

    async def start_udp_listener(self):
        """啟動 UDP 廣播監聽器，接收來自受控端 Agent 的自動回報 Beacon"""
        self.running = True
        loop = asyncio.get_running_loop()
        
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.bind(("", self.broadcast_port))
            sock.setblocking(False)
            logger.info(f"UDP 自動發現監聽器已在 0.0.0.0:{self.broadcast_port} 啟動")
        except Exception as e:
            logger.error(f"UDP 監聽綁定失敗: {e}")
            return

        while self.running:
            try:
                data, addr = await loop.sock_recvfrom(sock, 4096)
                msg = json.loads(data.decode("utf-8"))
                # 如果訊息中沒帶 IP，則取 UDP 來源 IP
                if not msg.get("ip"):
                    msg["ip"] = addr[0]
                await self.registry.register(msg)
            except asyncio.CancelledError:
                break
            except Exception as e:
                await asyncio.sleep(0.5)

    async def scan_subnet(self, subnet_prefix: str = "192.168.1", port: int = 9100):
        """主動非同步掃描局域網 1~254，探測未主動廣播的 Agent"""
        logger.info(f"開始掃描網段: {subnet_prefix}.1 ~ 254 (Port: {port})...")
        
        async def check_host(ip: str):
            url = f"http://{ip}:{port}/api/status"
            try:
                async with httpx.AsyncClient(timeout=0.6) as client:
                    res = await client.get(url)
                    if res.status_code == 200:
                        data = res.json()
                        dev_id = data.get("id", f"node_{ip.replace('.', '_')}")
                        info = {
                            "id": dev_id,
                            "name": data.get("name", f"Node ({ip})"),
                            "type": data.get("type", "generic"),
                            "ip": ip,
                            "port": port,
                            "capabilities": data.get("capabilities", [])
                        }
                        await self.registry.register(info)
            except Exception:
                pass

        tasks = [check_host(f"{subnet_prefix}.{i}") for i in range(1, 255)]
        await asyncio.gather(*tasks)
        logger.info("局域網掃描完成")
