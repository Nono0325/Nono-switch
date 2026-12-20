# ==============================================================================
#  Rack Master v14.1 - iPhone 6 機櫃副屏與越獄節點管理服務
#  功能：
#    1. 偵測 Pi 4 USB (usbmuxd / libimobiledevice) 連線的 iPhone 6、型號、iOS 版本與電量
#    2. 透過 TOFU 安全 SSH (Wi-Fi 或 USB iproxy) 控制越獄後的 iPhone 6（開啟 Kiosk、告警音、重啟面板）
#    3. 電池膨脹防護 (40%–75% 智慧循環充電)：自動聯動 Home Assistant 智慧插座斷/復電
#    4. 產生 100% 相容 iOS 12.5.7 Safari 的輕量 Kiosk 總覽快照 (overview)
# ==============================================================================

import json
import logging
import os
import shlex
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional

from core.net_env import detect_local_ip
from core.ssh_security import connect_ssh

logger = logging.getLogger("RackMaster.IPhoneKiosk")

META_KEY = "rack_iphone_kiosk_cfg_v1"
GUARD_LOG_KEY = "rack_iphone_battery_guard_v1"

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "name": "iPhone 6 機櫃副屏",
    "connection_mode": "usb",  # usb | wifi
    "host": "127.0.0.1",
    "port": 2222,
    "username": "root",
    "ssh_password_enc": "",
    "ha_charger_entity": "",
    "battery_min": 40,
    "battery_max": 75,
    "battery_guard_enabled": False,
    "auto_night_dim": True,
    "kiosk_port": 8080,
}


def _safe_run(cmd: List[str], timeout: float = 5.0) -> tuple:
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as e:
        return 1, "", str(e)


def parse_ideviceinfo_kv(raw: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in (raw or "").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip()
    return out


class IPhoneKioskService:
    """管理 iPhone 6 (iOS 12.5.7 / checkra1n / OpenSSH) 作為機櫃 4.7 吋高清副屏與感測節點"""

    def __init__(self, db, ha_service=None):
        self.db = db
        self.ha = ha_service
        self._last_probe: Dict[str, Any] = {}
        self._last_probe_ts: float = 0.0
        self._last_guard_ts: float = 0.0
        self._iproxy_proc: Optional[subprocess.Popen] = None

    # ------------------------------------------------------------------
    #  設定存取（SSH 密碼一律以 Vault 加密，絕不回傳明文）
    # ------------------------------------------------------------------
    def _load_raw_config(self) -> Dict[str, Any]:
        cfg = dict(DEFAULT_CONFIG)
        raw = self.db.get_meta(META_KEY)
        if raw:
            try:
                saved = json.loads(raw)
                if isinstance(saved, dict):
                    cfg.update(saved)
            except Exception:
                pass
        return cfg

    def get_config(self, include_secret: bool = False) -> Dict[str, Any]:
        cfg = self._load_raw_config()
        enc = str(cfg.get("ssh_password_enc") or "")
        public = {k: v for k, v in cfg.items() if k != "ssh_password_enc"}
        public["has_ssh_password"] = bool(enc)
        local_ip = detect_local_ip()
        kport = int(cfg.get("kiosk_port") or os.environ.get("RACKMASTER_PORT") or 8080)
        public["kiosk_url"] = f"http://{local_ip}:{kport}/kiosk"
        if include_secret:
            public["ssh_password"] = self.db.security.decrypt_secret(enc) if enc else ""
        return public

    def save_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self._load_raw_config()
        if "enabled" in patch:
            cfg["enabled"] = bool(patch["enabled"])
        if "name" in patch and str(patch["name"]).strip():
            cfg["name"] = str(patch["name"]).strip()[:48]
        if "connection_mode" in patch:
            mode = str(patch["connection_mode"] or "usb").strip().lower()
            cfg["connection_mode"] = mode if mode in ("usb", "wifi") else "usb"
        if "host" in patch and str(patch["host"]).strip():
            cfg["host"] = str(patch["host"]).strip()[:120]
        if "port" in patch:
            p = int(patch["port"] or 22)
            cfg["port"] = max(1, min(65535, p))
        if "username" in patch and str(patch["username"]).strip():
            cfg["username"] = str(patch["username"]).strip()[:32]
        if "ssh_password" in patch:
            pw = str(patch["ssh_password"] or "")
            if pw:
                cfg["ssh_password_enc"] = self.db.security.encrypt_secret(pw)
        if patch.get("clear_ssh_password"):
            cfg["ssh_password_enc"] = ""
        if "ha_charger_entity" in patch:
            cfg["ha_charger_entity"] = str(patch["ha_charger_entity"] or "").strip()[:120]
        if "battery_min" in patch:
            cfg["battery_min"] = max(15, min(70, int(patch["battery_min"])))
        if "battery_max" in patch:
            cfg["battery_max"] = max(50, min(95, int(patch["battery_max"])))
        if cfg["battery_min"] >= cfg["battery_max"]:
            cfg["battery_min"] = max(20, cfg["battery_max"] - 20)
        if "battery_guard_enabled" in patch:
            cfg["battery_guard_enabled"] = bool(patch["battery_guard_enabled"])
        if "auto_night_dim" in patch:
            cfg["auto_night_dim"] = bool(patch["auto_night_dim"])

        self.db.set_meta(META_KEY, json.dumps(cfg, ensure_ascii=False))
        return self.get_config(include_secret=False)

    # ------------------------------------------------------------------
    #  主控工具鏈與 USB 偵測 (usbmuxd / libimobiledevice / checkra1n)
    # ------------------------------------------------------------------
    @staticmethod
    def check_toolchain() -> Dict[str, Any]:
        return {
            "usbmuxd": bool(shutil.which("usbmuxd")),
            "idevice_id": bool(shutil.which("idevice_id")),
            "ideviceinfo": bool(shutil.which("ideviceinfo")),
            "iproxy": bool(shutil.which("iproxy")),
            "checkra1n": bool(shutil.which("checkra1n") or os.path.exists("/usr/local/bin/checkra1n")),
        }

    def probe_usb_device(self) -> Dict[str, Any]:
        """透過 libimobiledevice 偵測連接在 Pi 4 USB 上的 iPhone（免越獄即可讀型號、iOS 與電量！）"""
        res: Dict[str, Any] = {
            "connected": False,
            "udid": "",
            "device_name": "",
            "product_type": "",
            "ios_version": "",
            "battery_pct": None,
            "charging": None,
            "external_power": None,
            "paired_trust": False,
            "error": "",
        }
        if not shutil.which("idevice_id"):
            res["error"] = "主控未安裝 libimobiledevice-utils"
            return res

        rc, out, err = _safe_run(["idevice_id", "-l"], timeout=4.0)
        udids = [line.strip() for line in out.splitlines() if line.strip()]
        if rc != 0 or not udids:
            return res

        udid = udids[0]
        res["connected"] = True
        res["udid"] = udid

        rc_i, out_i, err_i = _safe_run(["ideviceinfo", "-u", udid], timeout=5.0)
        if rc_i == 0 and out_i:
            kv = parse_ideviceinfo_kv(out_i)
            res["paired_trust"] = True
            res["device_name"] = kv.get("DeviceName", "")
            res["product_type"] = kv.get("ProductType", "")
            res["ios_version"] = kv.get("ProductVersion", "")
        else:
            res["error"] = (err_i or "請在 iPhone 螢幕上點選『信任這部電腦』").strip()[:160]
            return res

        rc_b, out_b, _ = _safe_run(["ideviceinfo", "-u", udid, "-q", "com.apple.mobile.battery"], timeout=5.0)
        if rc_b == 0 and out_b:
            bkv = parse_ideviceinfo_kv(out_b)
            lvl = bkv.get("BatteryCurrentCapacity", "")
            if lvl.isdigit():
                res["battery_pct"] = int(lvl)
            if "BatteryIsCharging" in bkv:
                res["charging"] = bkv["BatteryIsCharging"].lower() == "true"
            if "ExternalChargeCapable" in bkv or "ExternalConnected" in bkv:
                raw_ext = bkv.get("ExternalConnected", bkv.get("ExternalChargeCapable", ""))
                res["external_power"] = raw_ext.lower() == "true"
        return res

    # ------------------------------------------------------------------
    #  越獄 iPhone 6 SSH 遙測與指令執行（支援 Wi-Fi 與 USB iproxy）
    # ------------------------------------------------------------------
    def _ensure_usb_iproxy(self, local_port: int = 2222, remote_port: int = 22) -> Dict[str, Any]:
        if not shutil.which("iproxy"):
            return {"ok": False, "error": "主控未安裝 iproxy (libusbmuxd-tools)"}
        if self._iproxy_proc is not None and self._iproxy_proc.poll() is None:
            return {"ok": True, "local_port": local_port, "remote_port": remote_port, "already_running": True}
        try:
            self._iproxy_proc = subprocess.Popen(
                ["iproxy", f"{int(local_port)}:{int(remote_port)}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.4)
            return {"ok": True, "local_port": local_port, "remote_port": remote_port, "pid": self._iproxy_proc.pid}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _open_ssh(self):
        cfg = self.get_config(include_secret=True)
        host = str(cfg.get("host") or "").strip()
        port = int(cfg.get("port") or 22)
        user = str(cfg.get("username") or "root").strip()
        pw = str(cfg.get("ssh_password") or "")
        if not host:
            raise ValueError("尚未設定 iPhone SSH 主機位址")
        if cfg.get("connection_mode") == "usb" and host in ("127.0.0.1", "localhost"):
            self._ensure_usb_iproxy(local_port=port, remote_port=22)
        return connect_ssh(host=host, username=user, password=pw, db=self.db, port=port, timeout=6.0)

    def probe_ssh_telemetry(self) -> Dict[str, Any]:
        cfg = self.get_config(include_secret=True)
        out: Dict[str, Any] = {
            "reachable": False,
            "host": cfg.get("host"),
            "port": cfg.get("port"),
            "uname": "",
            "uptime": "",
            "battery_pct": None,
            "battery_temp_c": None,
            "charging": None,
            "error": "",
        }
        if not cfg.get("has_ssh_password") and not os.environ.get("RACKMASTER_SSH_KEY_PATH"):
            out["error"] = "尚未設定越獄 SSH 密碼（預設 alpine，越獄後請先修改）"
            return out

        ssh = None
        try:
            ssh = self._open_ssh()
            cmd = (
                "uname -m; echo '---'; uptime; echo '---'; "
                "(/usr/sbin/ioreg -rn AppleARMPMUCharger; /usr/sbin/ioreg -rn AppleSmartBattery) 2>/dev/null "
                "| grep -E '\"(CurrentCapacity|MaxCapacity|IsCharging|Temperature)\" =' | head -n 10"
            )
            _, stdout, _ = ssh.exec_command(cmd, timeout=6)
            raw = stdout.read().decode("utf-8", errors="ignore")
            parts = raw.split("---")
            out["reachable"] = True
            if len(parts) >= 1:
                out["uname"] = parts[0].strip()
            if len(parts) >= 2:
                out["uptime"] = parts[1].strip()
            if len(parts) >= 3:
                cur_cap, max_cap = None, None
                for line in parts[2].splitlines():
                    line = line.strip()
                    if '"CurrentCapacity"' in line and "=" in line:
                        val = line.split("=")[-1].strip()
                        if val.isdigit():
                            cur_cap = int(val)
                    elif '"MaxCapacity"' in line and "=" in line:
                        val = line.split("=")[-1].strip()
                        if val.isdigit():
                            max_cap = int(val)
                    elif '"IsCharging"' in line and "=" in line:
                        out["charging"] = "yes" in line.lower() or "true" in line.lower()
                    elif '"Temperature"' in line and "=" in line:
                        val = line.split("=")[-1].strip()
                        if val.isdigit():
                            # AppleSmartBattery Temperature is in centi-Kelvin or centi-Celsius depending on iOS
                            t_raw = int(val)
                            out["battery_temp_c"] = round((t_raw / 100.0) - 273.15, 1) if t_raw > 20000 else round(t_raw / 100.0, 1)
                if cur_cap is not None and max_cap and max_cap > 0:
                    out["battery_pct"] = min(100, max(0, round(cur_cap * 100 / max_cap)))
                elif cur_cap is not None and 0 <= cur_cap <= 100:
                    out["battery_pct"] = cur_cap
        except Exception as e:
            out["error"] = str(e)[:180]
        finally:
            if ssh is not None:
                try:
                    ssh.close()
                except Exception:
                    pass
        return out

    def get_full_status(self, force: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force and self._last_probe and (now - self._last_probe_ts) < 12:
            return dict(self._last_probe)

        cfg = self.get_config(include_secret=False)
        usb = self.probe_usb_device()
        ssh_info = self.probe_ssh_telemetry() if cfg.get("has_ssh_password") else {
            "reachable": False,
            "error": "尚未填寫越獄 SSH 密碼",
        }
        battery_pct = usb.get("battery_pct") if usb.get("battery_pct") is not None else ssh_info.get("battery_pct")
        charging = usb.get("charging") if usb.get("charging") is not None else ssh_info.get("charging")

        guard_raw = self.db.get_meta(GUARD_LOG_KEY)
        guard_state: Dict[str, Any] = {}
        if guard_raw:
            try:
                guard_state = json.loads(guard_raw) or {}
            except Exception:
                guard_state = {}

        res = {
            "config": cfg,
            "toolchain": self.check_toolchain(),
            "usb": usb,
            "ssh": ssh_info,
            "battery_pct": battery_pct,
            "charging": charging,
            "battery_temp_c": ssh_info.get("battery_temp_c"),
            "guard": guard_state,
            "checked_at": int(now),
        }
        self._last_probe = res
        self._last_probe_ts = now
        return res

    # ------------------------------------------------------------------
    #  電池膨脹防護 (40%–75% 智慧插座循環充放電)
    # ------------------------------------------------------------------
    async def evaluate_battery_guard_async(self, force: bool = False) -> Dict[str, Any]:
        cfg = self.get_config(include_secret=False)
        entity = str(cfg.get("ha_charger_entity") or "").strip()
        if not cfg.get("battery_guard_enabled") or not entity:
            return {"status": "disabled", "reason": "未啟用電池保護或尚未綁定 HA 智慧插座"}

        status = self.get_full_status(force=force)
        pct = status.get("battery_pct")
        if pct is None:
            return {"status": "no_battery_data", "reason": "尚未讀到 iPhone 6 電量（請插上 USB 或完成越獄 SSH）"}

        bmin = int(cfg.get("battery_min") or 40)
        bmax = int(cfg.get("battery_max") or 75)
        action = "hold"
        if pct >= bmax:
            action = "turn_off"
        elif pct <= bmin:
            action = "turn_on"

        ha_result = None
        if action in ("turn_off", "turn_on") and self.ha is not None:
            try:
                ha_result = await self.ha.toggle_entity(
                    entity,
                    state="off" if action == "turn_off" else "on",
                )
            except Exception as e:
                ha_result = {"error": str(e)}

        record = {
            "last_checked": int(time.time()),
            "battery_pct": pct,
            "action": action,
            "entity": entity,
            "range": [bmin, bmax],
            "ha_result": ha_result,
        }
        self.db.set_meta(GUARD_LOG_KEY, json.dumps(record, ensure_ascii=False))
        self._last_guard_ts = time.time()
        return {"status": "ok", **record}

    async def maybe_run_battery_guard(self, interval_secs: float = 300.0) -> Optional[Dict[str, Any]]:
        """背景排程每 5 分鐘巡檢一次 iPhone 6 電量並自動保護電池（未啟用則 0 成本略過）"""
        cfg = self._load_raw_config()
        if not cfg.get("battery_guard_enabled") or not str(cfg.get("ha_charger_entity") or "").strip():
            return None
        if (time.time() - self._last_guard_ts) < interval_secs:
            return None
        self._last_guard_ts = time.time()
        return await self.evaluate_battery_guard_async(force=True)

    # ------------------------------------------------------------------
    #  越獄遠端動作（開啟 Kiosk、告警音、鎖屏/喚醒、重啟 SpringBoard）
    # ------------------------------------------------------------------
    def run_remote_action(self, action: str) -> Dict[str, Any]:
        act = (action or "").strip().lower()
        cfg = self.get_config(include_secret=False)
        kiosk_url = cfg["kiosk_url"]

        if act == "usb_tunnel":
            return self._ensure_usb_iproxy(local_port=int(cfg.get("port") or 2222), remote_port=22)

        cmd_map = {
            "open_kiosk": f"uiopen {shlex.quote(kiosk_url)} 2>/dev/null || open {shlex.quote(kiosk_url)} 2>/dev/null || true",
            "alert_beep": "afplay /System/Library/Audio/UISounds/alarm.caf 2>/dev/null || printf '\\a'",
            "sleep_toggle": "activator send libactivator.system.sleepbutton 2>/dev/null || true",
            "respring": "killall -9 SpringBoard 2>/dev/null || sbreload 2>/dev/null || true",
            "ping": "echo rack-ok && uname -a",
        }
        if act not in cmd_map:
            raise ValueError(f"不支援的 iPhone 遠端指令：{act}")

        ssh = self._open_ssh()
        try:
            _, stdout, stderr = ssh.exec_command(cmd_map[act], timeout=10)
            out = stdout.read().decode("utf-8", errors="ignore").strip()
            err = stderr.read().decode("utf-8", errors="ignore").strip()
            return {"status": "ok", "action": act, "stdout": out[:300], "stderr": err[:200]}
        finally:
            try:
                ssh.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    #  建置 iOS 12.5.7 專屬輕量 Kiosk 總覽資料包
    # ------------------------------------------------------------------
    def build_kiosk_overview(self, listener, snap: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        snap = snap if isinstance(snap, dict) else (getattr(listener, "_latest_snapshot", None) or {})
        nodes_raw = snap.get("nodes") or {}
        node_list = []
        online_cnt = 0
        max_temp = 0.0
        for nid, n in nodes_raw.items():
            if not isinstance(n, dict):
                continue
            on = bool(n.get("online"))
            if on:
                online_cnt += 1
            t = float(n.get("temp_c") or n.get("temperature") or 0)
            if t > max_temp:
                max_temp = t
            node_list.append({
                "id": nid,
                "name": str(n.get("name") or nid)[:22],
                "online": on,
                "cpu": round(float(n.get("cpu_percent") or n.get("cpu") or 0), 1),
                "mem": round(float(n.get("mem_percent") or n.get("ram") or 0), 1),
                "temp": round(t, 1) if t > 0 else None,
            })

        # OKX 實盤與量化狀態（直接複用 snapshot.quant_summary，與首頁 100% 同步）
        qs = snap.get("quant_summary") or {}
        quant = {
            "mode": qs.get("execution_mode") or "paper",
            "equity_usd": qs.get("okx_total_eq_usd") if qs.get("okx_total_eq_usd") is not None else qs.get("equity_usdt"),
            "daily_pnl_usd": qs.get("okx_daily_delta_usd"),
            "daily_pnl_pct": qs.get("okx_daily_delta_pct"),
            "verdict": qs.get("okx_verdict") or "",
            "fills_24h": qs.get("okx_fills_24h") or 0,
            "kill_switch": bool(qs.get("kill_switch_active")),
            "circuit_breaker": bool(qs.get("breaker_tripped")),
            "error": qs.get("okx_sync_error") or "",
        }

        # 儲存高可用 (NVMe SSD / SD)
        storage = {}
        try:
            if hasattr(listener, "v12_ops") and listener.v12_ops:
                sh = listener.v12_ops.get_storage_ha_status()
                storage = {
                    "active_root": sh.get("active_root") or "ssd",
                    "ssd_present": bool(sh.get("ssd_present", True)),
                    "failover_active": bool(sh.get("failover_active", False)),
                }
        except Exception:
            pass

        # Home Assistant 常用開關（最多 10 個大按鈕）
        ha = snap.get("homeassistant") or {}
        ha_items = []
        for sw in (ha.get("switches") or [])[:6]:
            ha_items.append({
                "entity_id": sw.get("entity_id") or "",
                "name": str(sw.get("name") or sw.get("entity_id") or "")[:18],
                "state": str(sw.get("state") or "off"),
                "kind": "switch",
            })
        for sc in (ha.get("scripts") or [])[:4]:
            ha_items.append({
                "entity_id": sc.get("entity_id") or "",
                "name": str(sc.get("name") or sc.get("entity_id") or "")[:18],
                "state": "script",
                "kind": "script",
            })

        # 告警摘要
        alerts_out = []
        if storage.get("failover_active") or not storage.get("ssd_present", True):
            alerts_out.append({"level": "critical", "msg": "NVMe SSD 異常或已切換備援 SD 卡"})
        if quant.get("kill_switch") or quant.get("circuit_breaker"):
            alerts_out.append({"level": "critical", "msg": "OKX 量化風控急停 / 熔斷生效中"})
        if quant.get("error"):
            alerts_out.append({"level": "warning", "msg": f"OKX 同步異常：{str(quant['error'])[:60]}"})
        if max_temp >= 78:
            alerts_out.append({"level": "warning", "msg": f"機櫃節點高溫警告：{max_temp:.1f}°C"})

        iphone_status = self.get_full_status(force=False)
        night = snap.get("night_mode") or {}

        return {
            "ts": int(time.time()),
            "nodes_online": online_cnt,
            "nodes_total": len(node_list),
            "max_temp_c": round(max_temp, 1) if max_temp > 0 else None,
            "nodes": node_list[:8],
            "quant": quant,
            "storage": storage,
            "ha_online": bool(ha.get("online")),
            "ha_controls": ha_items,
            "night_mode": bool(night.get("active")),
            "alerts": alerts_out,
            "iphone": {
                "usb_connected": bool((iphone_status.get("usb") or {}).get("connected")),
                "ssh_reachable": bool((iphone_status.get("ssh") or {}).get("reachable")),
                "battery_pct": iphone_status.get("battery_pct"),
                "charging": iphone_status.get("charging"),
                "battery_temp_c": iphone_status.get("battery_temp_c"),
                "guard_enabled": bool((iphone_status.get("config") or {}).get("battery_guard_enabled")),
                "battery_min": (iphone_status.get("config") or {}).get("battery_min", 40),
                "battery_max": (iphone_status.get("config") or {}).get("battery_max", 75),
                "auto_night_dim": bool((iphone_status.get("config") or {}).get("auto_night_dim", True)),
            },
        }
