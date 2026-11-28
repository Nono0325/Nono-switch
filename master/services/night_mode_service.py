import asyncio
import datetime
import logging
import platform
import socket
import subprocess
import time
from typing import Any, Callable, Dict, List, Optional

import httpx

logger = logging.getLogger("RackMaster.NightMode")

PROTECTED_DEVICE_IDS = {"master_pi", "asus_router", "cm754"}

DEFAULT_KNOWN_MACS = {
    "jetson_agx": "00:04:4B:CB:A4:9D",
    "jetson_nano": "00:E0:4C:68:00:01",
    "rpi_4g_ha": "DC:A6:32:9D:C9:72",
}

DEFAULT_DAY_POWER_MODES = {
    "jetson_agx": 3,   # 30W ALL
    "jetson_nano": 0,  # MAXN (10W)
}

ECO_NIGHT_POWER_MODES = {
    "jetson_agx": 6,   # 30W 2CORE (免重啟即時關閉 6 顆核心省電靜音)
    "jetson_nano": 1,  # 5W 省電靜音
}


class NightModeService:
    """機架夜間模式編排中心：支援一鍵休眠 (S3 掛起 / 關機斷電 / ECO 靜音降頻)、一鍵智慧喚醒 (WoL + 安全防誤觸 GPIO 繼電器) 與每日定時排程"""

    def __init__(self, config: dict, registry, gpio_controller, save_config_fn: Optional[Callable[[dict], None]] = None):
        self.config = config
        self.registry = registry
        self.gpio = gpio_controller
        self.save_config_fn = save_config_fn

        nm_cfg = config.get("night_mode", {})
        self.active: bool = bool(nm_cfg.get("active", False))
        self.sleep_strategy: str = nm_cfg.get("sleep_strategy", "suspend")  # suspend | poweroff | eco
        self.target_devices: List[str] = list(nm_cfg.get("target_devices", ["jetson_agx", "jetson_nano"]))
        self.schedule_enabled: bool = bool(nm_cfg.get("schedule_enabled", False))
        self.sleep_time: str = nm_cfg.get("sleep_time", "23:30")
        self.wake_time: str = nm_cfg.get("wake_time", "07:30")
        self.saved_power_modes: Dict[str, int] = dict(DEFAULT_DAY_POWER_MODES)
        for k, v in (nm_cfg.get("saved_power_modes") or {}).items():
            try:
                self.saved_power_modes[k] = int(v)
            except Exception:
                pass

        self.known_macs: Dict[str, str] = dict(DEFAULT_KNOWN_MACS)
        for k, v in (nm_cfg.get("known_macs") or {}).items():
            if v:
                self.known_macs[k] = str(v).upper()

        # 每一台設備專屬自訂休眠策略 (default | suspend | eco | poweroff | keep_awake)
        self.node_strategies: Dict[str, str] = {}
        for k, v in (nm_cfg.get("node_strategies") or {}).items():
            if v in ("default", "suspend", "eco", "poweroff", "keep_awake"):
                self.node_strategies[str(k)] = str(v)

        self.last_action: Dict[str, Any] = nm_cfg.get("last_action") or {
            "action": None,
            "timestamp": None,
            "time_str": None,
            "strategy": self.sleep_strategy,
            "results": []
        }

        self._lock = asyncio.Lock()
        self._last_auto_sleep_date: Optional[str] = None
        self._last_auto_wake_date: Optional[str] = None

    def reload_from_config(self, config: dict):
        self.config = config
        nm_cfg = config.get("night_mode", {})
        self.sleep_strategy = nm_cfg.get("sleep_strategy", self.sleep_strategy)
        if "target_devices" in nm_cfg:
            self.target_devices = [d for d in nm_cfg["target_devices"] if d not in PROTECTED_DEVICE_IDS]
        if "schedule_enabled" in nm_cfg:
            self.schedule_enabled = bool(nm_cfg["schedule_enabled"])
        if "sleep_time" in nm_cfg:
            self.sleep_time = str(nm_cfg["sleep_time"])
        if "wake_time" in nm_cfg:
            self.wake_time = str(nm_cfg["wake_time"])
        if "node_strategies" in nm_cfg and isinstance(nm_cfg["node_strategies"], dict):
            for k, v in nm_cfg["node_strategies"].items():
                if v in ("default", "suspend", "eco", "poweroff", "keep_awake"):
                    self.node_strategies[str(k)] = str(v)

    def _persist_state(self):
        nm_dict = {
            "active": self.active,
            "sleep_strategy": self.sleep_strategy,
            "node_strategies": self.node_strategies,
            "target_devices": [d for d in self.target_devices if d not in PROTECTED_DEVICE_IDS],
            "schedule_enabled": self.schedule_enabled,
            "sleep_time": self.sleep_time,
            "wake_time": self.wake_time,
            "saved_power_modes": self.saved_power_modes,
            "known_macs": self.known_macs,
            "last_action": self.last_action,
        }
        self.config["night_mode"] = nm_dict
        if self.save_config_fn:
            try:
                self.save_config_fn(self.config)
            except Exception as e:
                logger.warning(f"儲存夜間模式設定失敗: {e}")

    def sync_macs_from_snapshot(self, nodes: Dict[str, Any]):
        """從即時節點或路由器 DHCP 列表自動學習並更新設備 MAC 位址"""
        if not isinstance(nodes, dict):
            return
        router = nodes.get("asus_router") or {}
        clients = (router.get("router_info") or {}).get("clients") or []
        ip_to_mac = {}
        for c in clients:
            if isinstance(c, dict) and c.get("ip") and c.get("mac"):
                ip_to_mac[c["ip"]] = str(c["mac"]).upper()

        for nid, node in nodes.items():
            if not isinstance(node, dict) or nid in PROTECTED_DEVICE_IDS:
                continue
            if node.get("mac"):
                self.known_macs[nid] = str(node["mac"]).upper()
            elif node.get("ip") in ip_to_mac:
                self.known_macs[nid] = ip_to_mac[node["ip"]]

    def get_status(self, current_nodes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """回傳夜間模式完整狀態供前端與 API 呈現"""
        if current_nodes:
            self.sync_macs_from_snapshot(current_nodes)

        controllable = []
        if current_nodes:
            for nid, n in current_nodes.items():
                if nid in PROTECTED_DEVICE_IDS or n.get("type") in ("master", "switch", "router"):
                    continue
                node_strat = self.node_strategies.get(nid, "default")
                controllable.append({
                    "id": nid,
                    "name": n.get("name", nid),
                    "ip": n.get("ip"),
                    "online": bool(n.get("online", False)),
                    "has_gpio": bool(n.get("has_gpio_relay") or (nid in self.gpio.pins)),
                    "mac": self.known_macs.get(nid),
                    "selected": nid in self.target_devices,
                    "nvpmodel": n.get("nvpmodel"),
                    "sleep_strategy": node_strat,
                    "effective_strategy": self.sleep_strategy if node_strat == "default" else node_strat,
                })

        return {
            "active": self.active,
            "sleep_strategy": self.sleep_strategy,
            "node_strategies": self.node_strategies,
            "target_devices": [d for d in self.target_devices if d not in PROTECTED_DEVICE_IDS],
            "protected_devices": sorted(list(PROTECTED_DEVICE_IDS)),
            "schedule_enabled": self.schedule_enabled,
            "sleep_time": self.sleep_time,
            "wake_time": self.wake_time,
            "saved_power_modes": self.saved_power_modes,
            "known_macs": self.known_macs,
            "controllable_nodes": controllable,
            "last_action": self.last_action,
        }

    def update_settings(self, payload: dict) -> Dict[str, Any]:
        """更新夜間模式策略、目標節點與各設備專屬自訂模式"""
        if "sleep_strategy" in payload and payload["sleep_strategy"] in ("suspend", "poweroff", "eco"):
            self.sleep_strategy = payload["sleep_strategy"]
        if "node_strategies" in payload and isinstance(payload["node_strategies"], dict):
            for k, v in payload["node_strategies"].items():
                if v in ("default", "suspend", "eco", "poweroff", "keep_awake"):
                    self.node_strategies[str(k)] = str(v)
        if "device_id" in payload and "strategy" in payload:
            dev_id = str(payload["device_id"])
            strat = str(payload["strategy"])
            if strat in ("default", "suspend", "eco", "poweroff", "keep_awake"):
                self.node_strategies[dev_id] = strat
        if "target_devices" in payload and isinstance(payload["target_devices"], list):
            self.target_devices = [str(d) for d in payload["target_devices"] if str(d) not in PROTECTED_DEVICE_IDS]
        if "schedule_enabled" in payload:
            self.schedule_enabled = bool(payload["schedule_enabled"])
        if "sleep_time" in payload and payload["sleep_time"]:
            self.sleep_time = str(payload["sleep_time"]).strip()
        if "wake_time" in payload and payload["wake_time"]:
            self.wake_time = str(payload["wake_time"]).strip()

        self._persist_state()
        return self.get_status()

    @staticmethod
    def send_wol_magic_packet(mac_address: str, ip_address: Optional[str] = None) -> bool:
        """發送標準 Wake-on-LAN (WoL) 102-byte 魔術封包喚醒區域網設備"""
        if not mac_address:
            return False
        clean_hex = mac_address.replace(":", "").replace("-", "").replace(".", "").strip()
        if len(clean_hex) != 12:
            return False
        try:
            mac_bytes = bytes.fromhex(clean_hex)
            magic_packet = b"\xff" * 6 + mac_bytes * 16

            targets = [("255.255.255.255", 9), ("255.255.255.255", 7)]
            if ip_address and ip_address.count(".") == 3:
                subnet_bcast = ".".join(ip_address.split(".")[:3]) + ".255"
                targets.append((subnet_bcast, 9))
                targets.append((subnet_bcast, 7))

            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            try:
                for _ in range(3):
                    for addr in targets:
                        try:
                            sock.sendto(magic_packet, addr)
                        except Exception:
                            pass
            finally:
                sock.close()
            logger.info(f"[WoL] 已發送魔術喚醒封包至 MAC={mac_address} (IP={ip_address})")
            return True
        except Exception as e:
            logger.warning(f"[WoL] 發送魔術封包失敗 ({mac_address}): {e}")
            return False

    @staticmethod
    def _is_host_awake_sync(ip: str, port: int = 9100) -> bool:
        """即時探測目標節點是否處於開機活躍狀態 (TCP 快速探測 + ICMP Ping 雙重確認)"""
        if not ip:
            return False
        for p in (port, 22):
            try:
                with socket.create_connection((ip, int(p)), timeout=0.45):
                    return True
            except Exception:
                pass

        param = "-n" if platform.system().lower() == "windows" else "-c"
        timeout_param = "-w" if platform.system().lower() == "windows" else "-W"
        timeout_val = "700" if platform.system().lower() == "windows" else "1"
        try:
            res = subprocess.run(
                ["ping", param, "1", timeout_param, timeout_val, ip],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=1.5
            )
            return res.returncode == 0
        except Exception:
            return False

    async def is_host_awake(self, ip: str, port: int = 9100) -> bool:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._is_host_awake_sync, ip, port)

    @staticmethod
    def _ssh_fallback_sleep(ip: str, user: str, password: str, mode: str) -> bool:
        """當舊版 Agent 不支援 /api/suspend 時，自動以 SSH 安全執行 ethtool wol + suspend/poweroff"""
        if not ip or not user or not password:
            return False
        try:
            import paramiko
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(ip, username=user, password=password, timeout=4.0)
            sys_action = "suspend" if mode == "suspend" else "poweroff"
            cmd = (
                f"echo '{password}' | sudo -S ethtool -s eth0 wol g 2>/dev/null || true; "
                f"nohup sh -c \"sleep 0.5 && echo '{password}' | sudo -S systemctl {sys_action}\" >/dev/null 2>&1 &"
            )
            stdin, stdout, _ = ssh.exec_command(cmd)
            stdin.close()
            _ = stdout.channel.recv_exit_status()
            ssh.close()
            return True
        except Exception as e:
            logger.warning(f"[NightMode] SSH 備援休眠失敗 ({ip}): {e}")
            return False

    def _capture_current_power_mode(self, dev_id: str, node_snapshot: dict):
        """進入夜間模式前，自動記憶節點目前的功耗模式 ID 以便喚醒後還原"""
        if not isinstance(node_snapshot, dict):
            return
        cur_name = str(node_snapshot.get("nvpmodel") or "").strip().upper()
        modes = node_snapshot.get("available_power_modes") or []
        if cur_name and isinstance(modes, list):
            for m in modes:
                m_name = str(m.get("name", "")).strip().upper()
                if m_name == cur_name or (cur_name in m_name) or (m_name in cur_name):
                    try:
                        mode_id = int(m["id"])
                        # 若目前已經是最低省電檔則不覆蓋日間預設高效能檔位
                        if ECO_NIGHT_POWER_MODES.get(dev_id) != mode_id:
                            self.saved_power_modes[dev_id] = mode_id
                        return
                    except Exception:
                        pass

    async def sleep_all(
        self,
        strategy: Optional[str] = None,
        target_ids: Optional[List[str]] = None,
        current_nodes: Optional[Dict[str, Any]] = None,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """🌙 一鍵休眠：依選定策略讓目標運算節點進入休眠/省電，保留主控機與網路設備常駐"""
        async with self._lock:
            chosen_strategy = strategy if strategy in ("suspend", "poweroff", "eco") else self.sleep_strategy
            targets = [
                d for d in (target_ids if target_ids is not None else self.target_devices)
                if d not in PROTECTED_DEVICE_IDS
            ]

            if current_nodes:
                self.sync_macs_from_snapshot(current_nodes)

            all_reg = {d["id"]: d for d in await self.registry.get_all_devices()}
            results = []

            async with httpx.AsyncClient(timeout=4.0) as client:
                for dev_id in targets:
                    dev = (current_nodes or {}).get(dev_id) or all_reg.get(dev_id)
                    if not dev:
                        results.append({"id": dev_id, "name": dev_id, "status": "not_found", "detail": "找不到該設備設定"})
                        continue

                    name = dev.get("name", dev_id)
                    ip = dev.get("ip")
                    port = dev.get("port", 9100)
                    self._capture_current_power_mode(dev_id, dev)

                    # 節點專屬自訂休眠策略 (若設為 default 則繼承全域策略)
                    node_strat = self.node_strategies.get(dev_id, "default")
                    dev_strat = chosen_strategy if (node_strat == "default" or not node_strat) else node_strat

                    if dev_strat in ("keep_awake", "ignore", "none"):
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "skipped",
                            "strategy": "keep_awake",
                            "detail": "依自訂設定保持全速運作 (不進入休眠)"
                        })
                        continue

                    if dry_run:
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "success",
                            "strategy": dev_strat,
                            "detail": f"[模擬演練] 已觸發節點專屬休眠策略 ({dev_strat})"
                        })
                        continue

                    awake = await self.is_host_awake(ip, port)
                    if not awake:
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "already_sleeping",
                            "strategy": dev_strat,
                            "detail": "設備目前已處於休眠或關機狀態"
                        })
                        continue

                    # 策略 1: ECO 靜音省電待命 (不斷線切換最低功耗檔位)
                    if dev_strat == "eco":
                        eco_mode_id = ECO_NIGHT_POWER_MODES.get(dev_id)
                        if eco_mode_id is not None:
                            try:
                                r = await client.post(f"http://{ip}:{port}/api/power-mode/{eco_mode_id}")
                                if r.status_code == 200:
                                    results.append({
                                        "id": dev_id,
                                        "name": name,
                                        "status": "success",
                                        "strategy": "eco",
                                        "detail": f"已切換至節點專屬 ECO 靜音省電模式 (Mode #{eco_mode_id})"
                                    })
                                else:
                                    results.append({
                                        "id": dev_id,
                                        "name": name,
                                        "status": "warning",
                                        "strategy": "eco",
                                        "detail": f"功耗切換回應 {r.status_code}"
                                    })
                            except Exception as e:
                                results.append({"id": dev_id, "name": name, "status": "failed", "strategy": "eco", "detail": str(e)})
                        else:
                            results.append({
                                "id": dev_id,
                                "name": name,
                                "status": "skipped",
                                "strategy": "eco",
                                "detail": "此節點無多段功耗檔位，維持低負載常駐"
                            })
                        continue

                    # 策略 2 & 3: S3 系統休眠掛起 (suspend) 或 安全關機斷電 (poweroff)
                    endpoint = "/api/suspend" if dev_strat == "suspend" else "/api/poweroff"
                    action_label = "S3 系統休眠掛起" if dev_strat == "suspend" else "安全關機斷電"
                    ok = False
                    try:
                        r = await client.post(f"http://{ip}:{port}{endpoint}")
                        if r.status_code == 200:
                            ok = True
                    except Exception:
                        pass

                    if not ok:
                        loop = asyncio.get_running_loop()
                        ssh_user = dev.get("ssh_user", "root")
                        ssh_pass = dev.get("ssh_pass", "")
                        ok = await loop.run_in_executor(
                            None, self._ssh_fallback_sleep, ip, ssh_user, ssh_pass, dev_strat
                        )

                    results.append({
                        "id": dev_id,
                        "name": name,
                        "status": "success" if ok else "failed",
                        "strategy": dev_strat,
                        "detail": f"已發送 {action_label} 指令 (已自動啟用 WoL 喚醒準備)" if ok else f"無法傳送 {action_label} 指令"
                    })

            now_ts = time.time()
            self.active = True
            self.last_action = {
                "action": "sleep",
                "timestamp": now_ts,
                "time_str": datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %H:%M:%S"),
                "strategy": chosen_strategy,
                "results": results,
            }
            if not dry_run:
                self._persist_state()

            return {
                "status": "success",
                "action": "sleep",
                "active": self.active,
                "strategy": chosen_strategy,
                "results": results,
                "night_mode": self.get_status(current_nodes),
            }

    async def _restore_power_mode_after_wake(self, dev_id: str, ip: str, port: int, mode_id: int):
        """背景等待剛被喚醒的節點啟動 Agent 後，自動還原日間效能功耗檔位"""
        async with httpx.AsyncClient(timeout=3.0) as client:
            for _ in range(12):
                await asyncio.sleep(3.0)
                try:
                    r = await client.post(f"http://{ip}:{port}/api/power-mode/{mode_id}")
                    if r.status_code == 200:
                        logger.info(f"[NightMode] 節點 {dev_id} 喚醒完成，已自動恢復日間功耗檔位 #{mode_id}")
                        return
                except Exception:
                    pass

    async def wake_all(
        self,
        target_ids: Optional[List[str]] = None,
        current_nodes: Optional[Dict[str, Any]] = None,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """☀️ 一鍵喚醒：自動檢測節點狀態，發送 WoL 魔術封包 + 防誤觸 GPIO 繼電器點按開機，並恢復日間效能檔位"""
        async with self._lock:
            targets = [
                d for d in (target_ids if target_ids is not None else self.target_devices)
                if d not in PROTECTED_DEVICE_IDS
            ]

            if current_nodes:
                self.sync_macs_from_snapshot(current_nodes)

            all_reg = {d["id"]: d for d in await self.registry.get_all_devices()}
            results = []
            loop = asyncio.get_running_loop()

            async with httpx.AsyncClient(timeout=3.5) as client:
                for idx, dev_id in enumerate(targets):
                    dev = (current_nodes or {}).get(dev_id) or all_reg.get(dev_id)
                    if not dev:
                        results.append({"id": dev_id, "name": dev_id, "status": "not_found", "detail": "找不到該設備設定"})
                        continue

                    name = dev.get("name", dev_id)
                    ip = dev.get("ip")
                    port = dev.get("port", 9100)
                    mac = self.known_macs.get(dev_id) or dev.get("mac")
                    day_mode_id = self.saved_power_modes.get(dev_id, DEFAULT_DAY_POWER_MODES.get(dev_id))

                    # 節點專屬策略檢查：若設為 keep_awake 則跳過
                    node_strat = self.node_strategies.get(dev_id, "default")
                    dev_strat = self.sleep_strategy if (node_strat == "default" or not node_strat) else node_strat
                    if dev_strat in ("keep_awake", "ignore", "none"):
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "skipped",
                            "detail": "此設備設定為保持全速運作，維持日間常駐"
                        })
                        continue

                    if dry_run:
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "success",
                            "detail": "[模擬演練] 已發送 WoL 魔術封包與安全喚醒序列"
                        })
                        continue

                    # 步驟 1: 即時探測是否已經在線 (若已在線絕不觸發 GPIO 電源鍵，防止誤關機！)
                    awake = await self.is_host_awake(ip, port)
                    if awake:
                        mode_note = "設備已在線，安全跳過實體電源脈衝"
                        if day_mode_id is not None:
                            try:
                                r = await client.post(f"http://{ip}:{port}/api/power-mode/{day_mode_id}")
                                if r.status_code == 200:
                                    mode_note = f"已在線，已恢復日間效能檔位 (Mode #{day_mode_id})"
                            except Exception:
                                pass
                        results.append({
                            "id": dev_id,
                            "name": name,
                            "status": "already_awake",
                            "detail": mode_note
                        })
                        continue

                    # 步驟 2: 設備離線/休眠中 -> 先發送 Wake-on-LAN 魔術封包
                    methods_used = []
                    if mac:
                        wol_ok = await loop.run_in_executor(None, self.send_wol_magic_packet, mac, ip)
                        if wol_ok:
                            methods_used.append(f"WoL ({mac})")

                    # 等待 1.5 秒檢查是否已從 S3 記憶體休眠被 WoL 快速喚醒
                    if methods_used:
                        await asyncio.sleep(1.5)
                        woke_by_wol = await self.is_host_awake(ip, port)
                    else:
                        woke_by_wol = False

                    # 步驟 3: 若仍未回應且配接實體 GPIO 繼電器，執行 0.5s 短按開機脈衝
                    if not woke_by_wol and dev_id in self.gpio.pins:
                        gpio_ok = await loop.run_in_executor(None, self.gpio.short_power_press, dev_id)
                        if gpio_ok:
                            methods_used.append(f"GPIO Pin {self.gpio.pins[dev_id]} 點按開機")

                    if day_mode_id is not None and ip:
                        asyncio.create_task(self._restore_power_mode_after_wake(dev_id, ip, port, day_mode_id))

                    # 錯開多機啟動瞬間湧浪電流
                    if idx < len(targets) - 1:
                        await asyncio.sleep(0.8)

                    results.append({
                        "id": dev_id,
                        "name": name,
                        "status": "success" if methods_used else "warning",
                        "detail": f"已觸發喚醒 ({' + '.join(methods_used)})" if methods_used else "設備離線且無可用 WoL MAC 或 GPIO 引腳"
                    })

            now_ts = time.time()
            self.active = False
            self.last_action = {
                "action": "wake",
                "timestamp": now_ts,
                "time_str": datetime.datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d %H:%M:%S"),
                "strategy": self.sleep_strategy,
                "results": results,
            }
            if not dry_run:
                self._persist_state()

            return {
                "status": "success",
                "action": "wake",
                "active": self.active,
                "results": results,
                "night_mode": self.get_status(current_nodes),
            }

    async def check_schedule(self, current_nodes: Optional[Dict[str, Any]] = None):
        """每分鐘檢查一次是否到達每日自動休眠或自動喚醒時間"""
        if not self.schedule_enabled:
            return
        now = datetime.datetime.now()
        hm = now.strftime("%H:%M")
        today = now.strftime("%Y-%m-%d")

        if hm == self.sleep_time and self._last_auto_sleep_date != today:
            self._last_auto_sleep_date = today
            logger.info(f"[NightMode 排程] 到達預定休眠時間 {self.sleep_time}，自動執行一鍵休眠...")
            await self.sleep_all(current_nodes=current_nodes)
        elif hm == self.wake_time and self._last_auto_wake_date != today:
            self._last_auto_wake_date = today
            logger.info(f"[NightMode 排程] 到達預定喚醒時間 {self.wake_time}，自動執行一鍵喚醒...")
            await self.wake_all(current_nodes=current_nodes)
