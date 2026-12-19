# ==============================================================================
#  Rack Master v2.0 - 機櫃雙層智慧防火牆與防鎖死守護引擎 (FirewallService)
#  核心防護：
#    1. Layer 1 (應用層 WAF)：登入連錯 5 次自動封鎖 IP + 即時 IP/CIDR 黑名單攔截
#       (零外部相依，於 Linux / Windows 主控即時生效，並拒絕封鎖自身或 Loopback IP)
#    2. Layer 2 (系統層 UFW)：強制保護核心白名單 (區網 SSH/8080/Agent/DNS + Tailscale)，
#       不可刪除或改為封鎖，支援網頁一鍵安裝與啟用
#    3. 30 秒防鎖死自動回滾保險 (Dead-Man's Switch)：高危變更未於 30s 確認即自動還原！
#    4. 即時開放連接埠盤點 (ss -tulnp)
# ==============================================================================

import os
import re
import time
import uuid
import shutil
import asyncio
import logging
import ipaddress
import subprocess
from typing import Dict, Any, List, Optional

from core.database import DatabaseManager
from core.net_env import detect_local_cidr

logger = logging.getLogger("RackMaster.Firewall")

_DEFAULT_LAN_CIDR = detect_local_cidr()

ANTI_LOCKOUT_CORE_RULES = [
    ("core_ssh_lan", "區網 SSH 安全管理 (防爆破限速)", "in", "limit", "22", "tcp", _DEFAULT_LAN_CIDR),
    ("core_web_lan", "Rack Master Web 主控台", "in", "allow", "8080", "tcp", _DEFAULT_LAN_CIDR),
    ("core_agent_lan", "機櫃節點 Agent 監控通訊", "in", "allow", "9100", "tcp", _DEFAULT_LAN_CIDR),
    ("core_beacon_lan", "UDP 節點自動發現信標", "in", "allow", "9102", "udp", _DEFAULT_LAN_CIDR),
    ("core_dns_lan", "Pi-hole 區網 DNS 解析", "in", "allow", "53", "any", _DEFAULT_LAN_CIDR),
    ("core_mdns_lan", "mDNS 零配置廣播 (rackmaster.local)", "in", "allow", "5353", "udp", _DEFAULT_LAN_CIDR),
    ("core_tailscale", "Tailscale 異地救援虛擬內網", "in", "allow", "any", "any", "100.64.0.0/10"),
]

LOOPBACK_IPS = {"127.0.0.1", "::1", "localhost", "testclient"}


class FirewallService:
    """機櫃雙層智慧防火牆 (應用層防爆破 + 系統 UFW + 30s 防鎖死自動回滾 + 開放埠審計)"""

    def __init__(self, db: DatabaseManager, alert_service=None):
        self.db = db
        self.alerts = alert_service
        self._failed_logins: Dict[str, List[float]] = {}
        self._blocked_cache: Dict[str, Dict[str, Any]] = {}
        self._pending_confirm: Optional[Dict[str, Any]] = None
        self._deadman_task: Optional[asyncio.Task] = None

        self._load_or_init_config()
        self._ensure_core_rules()
        self._reload_blocked_cache()

    # ------------------------------------------------------------------
    # Config & Core Anti-Lockout Rules
    # ------------------------------------------------------------------
    def _default_config(self) -> Dict[str, Any]:
        return {
            "app_waf_enabled": True,
            "bruteforce_max_attempts": 5,
            "bruteforce_window_secs": 300,
            "bruteforce_ban_minutes": 30,
            "confirm_window_secs": 30,
            "lan_subnet": detect_local_cidr(),
            "tailscale_subnet": "100.64.0.0/10",
            "ufw_managed": False,
        }

    def _load_or_init_config(self):
        stored = self.db.get_service_config("firewall", include_secrets=False)
        defaults = self._default_config()
        if not stored:
            self.cfg = defaults
            self.db.set_service_config("firewall", True, self.cfg, {})
        else:
            merged = dict(defaults)
            merged.update(stored)
            self.cfg = merged

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if "app_waf_enabled" in payload:
            self.cfg["app_waf_enabled"] = bool(payload["app_waf_enabled"])
        if "bruteforce_max_attempts" in payload:
            self.cfg["bruteforce_max_attempts"] = max(3, min(20, int(payload["bruteforce_max_attempts"])))
        if "bruteforce_ban_minutes" in payload:
            self.cfg["bruteforce_ban_minutes"] = max(5, min(1440, int(payload["bruteforce_ban_minutes"])))
        if "confirm_window_secs" in payload:
            self.cfg["confirm_window_secs"] = max(15, min(90, int(payload["confirm_window_secs"])))
        self.db.set_service_config("firewall", True, self.cfg, {})
        return self.get_overview()

    def _ensure_core_rules(self):
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            for rid, name, direction, action, port, proto, cidr in ANTI_LOCKOUT_CORE_RULES:
                conn.execute(
                    """INSERT OR IGNORE INTO firewall_rules
                       (id, name, direction, action, port, proto, source_cidr, protected, enabled, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
                    (rid, name, direction, action, port, proto, cidr, now),
                )

    def _reload_blocked_cache(self):
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute("DELETE FROM firewall_blocked_ips WHERE expires_at > 0 AND expires_at <= ?", (now,))
            rows = conn.execute("SELECT * FROM firewall_blocked_ips").fetchall()
            self._blocked_cache = {r["ip"]: dict(r) for r in rows}

    def _audit(self, severity: str, event_type: str, ip: str, detail: str):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "INSERT INTO firewall_audit_logs (ts, severity, event_type, ip, detail) VALUES (?, ?, ?, ?, ?)",
                (time.time(), severity, event_type, ip, detail),
            )
            conn.execute(
                "DELETE FROM firewall_audit_logs WHERE id NOT IN (SELECT id FROM firewall_audit_logs ORDER BY ts DESC LIMIT 200)"
            )

    def _push_alert(self, title: str, message: str):
        if not self.alerts:
            return
        try:
            for ch in self.alerts.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    self.alerts.send_via_channel(ch, title, message)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Layer 1: Application-Layer WAF & Brute-Force Protection
    # ------------------------------------------------------------------
    def is_ip_blocked(self, client_ip: str) -> Optional[Dict[str, Any]]:
        """供 FastAPI 中間件毫秒級檢查來源 IP 是否位於黑名單中"""
        if not self.cfg.get("app_waf_enabled", True):
            return None
        ip = (client_ip or "").strip()
        if not ip or ip in LOOPBACK_IPS:
            return None

        now = time.time()
        # 1. 精準 IP 比對
        rec = self._blocked_cache.get(ip)
        if rec:
            exp = float(rec.get("expires_at") or 0)
            if exp > 0 and exp <= now:
                self.unblock_ip(ip)
                return None
            return rec

        # 2. CIDR 網段比對
        try:
            addr = ipaddress.ip_address(ip)
            for key, entry in list(self._blocked_cache.items()):
                if "/" in key:
                    exp = float(entry.get("expires_at") or 0)
                    if exp > 0 and exp <= now:
                        self.unblock_ip(key)
                        continue
                    try:
                        if addr in ipaddress.ip_network(key, strict=False):
                            return entry
                    except Exception:
                        pass
        except Exception:
            pass
        return None

    def record_login_failure(self, client_ip: str, username: str = "") -> Dict[str, Any]:
        """記錄登入失敗，若滑動時間窗內連錯達上限則自動封鎖並推播告警"""
        ip = (client_ip or "").strip()
        if not ip or ip in LOOPBACK_IPS:
            return {"banned": False, "attempts": 0}

        now = time.time()
        window = int(self.cfg.get("bruteforce_window_secs", 300))
        max_att = int(self.cfg.get("bruteforce_max_attempts", 5))
        ban_mins = int(self.cfg.get("bruteforce_ban_minutes", 30))

        hist = [t for t in self._failed_logins.get(ip, []) if now - t <= window]
        hist.append(now)
        self._failed_logins[ip] = hist

        if len(hist) >= max_att:
            reason = f"登入防爆破自動封鎖（5 分鐘內連續失敗 {len(hist)} 次，嘗試帳號: {username or 'unknown'}）"
            self.block_ip(ip, reason=reason, source="auto_bruteforce", ban_minutes=ban_mins, allow_self=True)
            self._failed_logins.pop(ip, None)
            self._push_alert("🛡️ 防火牆自動封鎖暴力破解 IP", f"來源 IP: {ip}\n原因: {reason}\n封鎖時長: {ban_mins} 分鐘")
            return {"banned": True, "attempts": len(hist), "ban_minutes": ban_mins}

        self._audit("warning", "login_failed", ip, f"登入密碼錯誤 ({len(hist)}/{max_att} 次，帳號: {username})")
        return {"banned": False, "attempts": len(hist), "remaining": max_att - len(hist)}

    def record_login_success(self, client_ip: str):
        self._failed_logins.pop((client_ip or "").strip(), None)

    def block_ip(
        self,
        ip_or_cidr: str,
        reason: str = "管理員手動封鎖",
        requester_ip: str = "",
        source: str = "manual",
        ban_minutes: int = 0,
        allow_self: bool = False,
    ) -> Dict[str, Any]:
        raw = (ip_or_cidr or "").strip()
        if not raw:
            raise ValueError("請輸入有效的 IP 位址或 CIDR 網段")
        if raw in LOOPBACK_IPS:
            raise PermissionError("防鎖死保護：禁止封鎖本機迴路位址 (127.0.0.1 / ::1)")

        # 驗證 IP / CIDR 格式
        try:
            net = ipaddress.ip_network(raw, strict=False)
            norm = str(net.network_address) if net.prefixlen in (32, 128) else str(net)
        except Exception:
            raise ValueError(f"無效的 IP 或 CIDR 格式：{raw}")

        if net.is_loopback:
            raise PermissionError("防鎖死保護：禁止封鎖本機迴路網段")

        # 防止管理員不小心把自己目前連線的 IP 封鎖
        if requester_ip and not allow_self and requester_ip not in LOOPBACK_IPS:
            try:
                req_addr = ipaddress.ip_address(requester_ip)
                if req_addr in net:
                    raise PermissionError(f"防鎖死保護：禁止封鎖您目前正在連線的管理員 IP ({requester_ip})！")
            except ValueError:
                pass

        now = time.time()
        expires_at = (now + ban_minutes * 60.0) if ban_minutes > 0 else 0.0
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO firewall_blocked_ips (ip, reason, source, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (norm, reason, source, now, expires_at),
            )
        self._reload_blocked_cache()
        self._audit("critical" if source == "auto_bruteforce" else "warning", "ip_blocked", norm, reason)

        # 若系統 UFW 已啟用，同步下發核心層封鎖
        ufw_synced = self._try_ufw_cmd(["insert", "1", "deny", "from", norm, "to", "any"])
        return {"status": "blocked", "ip": norm, "expires_at": expires_at, "ufw_synced": ufw_synced}

    def unblock_ip(self, ip_or_cidr: str) -> Dict[str, Any]:
        key = (ip_or_cidr or "").strip()
        with self.db._lock, self.db._connect() as conn:
            conn.execute("DELETE FROM firewall_blocked_ips WHERE ip = ?", (key,))
        self._blocked_cache.pop(key, None)
        self._audit("info", "ip_unblocked", key, f"已解除封鎖 IP: {key}")
        self._try_ufw_cmd(["delete", "deny", "from", key, "to", "any"])
        return {"status": "unblocked", "ip": key}

    # ------------------------------------------------------------------
    # Firewall Rules CRUD (with Anti-Lockout Protection)
    # ------------------------------------------------------------------
    def list_rules(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM firewall_rules ORDER BY protected DESC, created_at ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["protected"] = bool(d["protected"])
                d["enabled"] = bool(d["enabled"])
                out.append(d)
            return out

    def add_rule(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = str(payload.get("name") or "自訂規則").strip()
        direction = "out" if payload.get("direction") == "out" else "in"
        action = payload.get("action", "allow")
        if action not in ("allow", "deny", "limit"):
            raise ValueError("action 僅支援 allow / deny / limit")
        port = str(payload.get("port") or "").strip()
        if not re.match(r"^(any|\d{1,5}(:\d{1,5})?)$", port):
            raise ValueError("無效的連接埠格式 (請填數字如 3000、範圍如 8000:8010 或 any)")
        proto = payload.get("proto", "tcp")
        if proto not in ("tcp", "udp", "any"):
            proto = "tcp"
        lan_cidr = str(self.cfg.get("lan_subnet") or detect_local_cidr()).strip()
        source_cidr = str(payload.get("source_cidr") or lan_cidr).strip()
        if source_cidr.lower() != "any":
            ipaddress.ip_network(source_cidr, strict=False)

        # 防鎖死檢核：禁止建立 deny 規則去封鎖區網 22 或 8080
        if direction == "in" and action == "deny" and port in ("22", "8080", "any") and source_cidr in ("any", lan_cidr):
            raise PermissionError(f"防鎖死保護：禁止建立封鎖區網管理埠 ({port}) 的規則！")

        rid = f"rule_{uuid.uuid4().hex[:8]}"
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO firewall_rules
                   (id, name, direction, action, port, proto, source_cidr, protected, enabled, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?)""",
                (rid, name, direction, action, port, proto, source_cidr, time.time()),
            )
        self._audit("info", "rule_added", source_cidr, f"新增規則 [{action.upper()}] {port}/{proto} ({name})")
        return {"status": "added", "id": rid, "rules": self.list_rules()}

    def delete_rule(self, rule_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM firewall_rules WHERE id = ?", (rule_id,)).fetchone()
            if not row:
                raise KeyError(f"找不到規則: {rule_id}")
            if int(row["protected"]) == 1:
                raise PermissionError(f"防鎖死保護：核心安全規則「{row['name']}」受系統鎖定保護，禁止刪除！")
            conn.execute("DELETE FROM firewall_rules WHERE id = ?", (rule_id,))
        self._audit("info", "rule_deleted", row["source_cidr"], f"已刪除自訂規則: {row['name']}")
        return {"status": "deleted", "id": rule_id, "rules": self.list_rules()}

    # ------------------------------------------------------------------
    # Layer 2: Linux System UFW Inspection, Open Ports Audit & 30s Dead-Man's Switch
    # ------------------------------------------------------------------
    @staticmethod
    def _find_ufw_bin() -> Optional[str]:
        for p in ("/usr/sbin/ufw", "/sbin/ufw", shutil.which("ufw") or ""):
            if p and os.path.exists(p):
                return p
        return None

    def _sudo_prefix(self) -> List[str]:
        if os.name != "posix":
            return []
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return []
        return ["sudo", "-n"]

    def _run_ufw_raw(self, args: List[str], timeout: float = 8.0) -> Dict[str, Any]:
        ufw_bin = self._find_ufw_bin()
        if not ufw_bin:
            return {"ok": False, "installed": False, "stdout": "", "stderr": "ufw not installed"}
        master_sec = self.db.get_service_config("master", include_secrets=True)
        sudo_pw = master_sec.get("ssh_pass", "")
        try:
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                proc = subprocess.run([ufw_bin] + args, capture_output=True, text=True, timeout=timeout)
            elif sudo_pw:
                proc = subprocess.run(
                    ["sudo", "-S", ufw_bin] + args,
                    input=f"{sudo_pw}\n",
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
            else:
                proc = subprocess.run(["sudo", "-n", ufw_bin] + args, capture_output=True, text=True, timeout=timeout)
            return {"ok": proc.returncode == 0, "installed": True, "stdout": proc.stdout, "stderr": proc.stderr}
        except Exception as e:
            return {"ok": False, "installed": True, "stdout": "", "stderr": str(e)}

    def _try_ufw_cmd(self, args: List[str]) -> bool:
        if os.name != "posix" or not self._find_ufw_bin():
            return False
        st = self._run_ufw_raw(["status"])
        if not st["ok"] or "Status: active" not in st["stdout"]:
            return False
        return self._run_ufw_raw(args)["ok"]

    def scan_listening_ports(self) -> List[Dict[str, Any]]:
        """透過 Linux ss -tulnp 即時盤點本機所有對外/本地監聽之 TCP/UDP 連接埠"""
        if os.name != "posix":
            return []
        ss_bin = shutil.which("ss") or "/usr/bin/ss"
        if not os.path.exists(ss_bin):
            return []
        try:
            proc = subprocess.run([ss_bin, "-tulnp"], capture_output=True, text=True, timeout=4.0)
            ports = []
            seen = set()
            for line in (proc.stdout or "").splitlines()[1:]:
                cols = line.split()
                if len(cols) < 5:
                    continue
                proto = cols[0].lower()
                local = cols[4]
                if ":" not in local:
                    continue
                addr, port_str = local.rsplit(":", 1)
                if not port_str.isdigit():
                    continue
                port_num = int(port_str)
                proc_info = " ".join(cols[6:]) if len(cols) >= 7 else ""
                m_proc = re.search(r'"([^"]+)"', proc_info)
                pname = m_proc.group(1) if m_proc else "system"
                key = (proto, addr, port_num)
                if key in seen:
                    continue
                seen.add(key)
                exposed_all = addr in ("0.0.0.0", "*", "[::]", "::")
                ports.append({
                    "proto": proto,
                    "address": addr,
                    "port": port_num,
                    "process": pname,
                    "exposed_all": exposed_all,
                })
            ports.sort(key=lambda x: x["port"])
            return ports
        except Exception:
            return []

    def inspect_system_ufw(self) -> Dict[str, Any]:
        if os.name != "posix":
            return {"supported": False, "installed": False, "active": False, "status_text": "非 Linux 主機，僅啟用應用層防火牆"}
        ufw_bin = self._find_ufw_bin()
        if not ufw_bin:
            return {
                "supported": True,
                "installed": False,
                "active": False,
                "status_text": "尚未安裝系統級 UFW（可點選上方一鍵安全安裝並套用防鎖死白名單）",
            }
        st = self._run_ufw_raw(["status", "verbose"])
        out = st.get("stdout", "")
        active = "Status: active" in out
        return {
            "supported": True,
            "installed": True,
            "active": active,
            "status_text": out.strip() or st.get("stderr", "").strip(),
        }

    async def apply_system_ufw_with_deadman(
        self,
        install_if_missing: bool = True,
        enable: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """套用 UFW 系統防火牆並啟動 30 秒防鎖死自動回滾保險 (Dead-Man's Switch)"""
        confirm_secs = int(self.cfg.get("confirm_window_secs", 30))
        confirm_token = uuid.uuid4().hex[:12]
        loop = asyncio.get_running_loop()

        if not dry_run and os.name == "posix":
            # 1. 若未安裝 ufw 且允許自動安裝
            if not self._find_ufw_bin():
                if not install_if_missing:
                    raise RuntimeError("系統尚未安裝 ufw，請勾選自動安裝")
                master_sec = self.db.get_service_config("master", include_secrets=True)
                sudo_pw = master_sec.get("ssh_pass", "")
                install_res = await loop.run_in_executor(
                    None,
                    lambda: subprocess.run(
                        ["sudo", "-S", "bash", "-c", "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ufw"],
                        input=f"{sudo_pw}\n",
                        capture_output=True,
                        text=True,
                        timeout=120,
                    ),
                )
                if install_res.returncode != 0:
                    raise RuntimeError(f"自動安裝 ufw 失敗: {install_res.stderr[:300]}")

            # 2. 強制先寫入所有防鎖死白名單規則，再套用 default deny incoming 與啟用！
            def _apply_rules_sync():
                self._run_ufw_raw(["default", "deny", "incoming"])
                self._run_ufw_raw(["default", "allow", "outgoing"])
                for r in self.list_rules():
                    if not r["enabled"]:
                        continue
                    act = r["action"]
                    src = r["source_cidr"]
                    port = r["port"]
                    proto = r["proto"]
                    if port == "any":
                        self._run_ufw_raw([act, "from", src, "to", "any"])
                    elif proto == "any":
                        self._run_ufw_raw([act, "from", src, "to", "any", "port", port])
                    else:
                        self._run_ufw_raw([act, "from", src, "to", "any", "port", port, "proto", proto])
                for ip_key in self._blocked_cache.keys():
                    self._run_ufw_raw(["insert", "1", "deny", "from", ip_key, "to", "any"])
                if enable:
                    self._run_ufw_raw(["--force", "enable"])
                else:
                    self._run_ufw_raw(["--force", "disable"])

            await loop.run_in_executor(None, _apply_rules_sync)

        # 3. 啟動 30 秒防鎖死自動回滾計時器 (若啟用防火牆)
        if self._deadman_task and not self._deadman_task.done():
            self._deadman_task.cancel()

        if enable:
            expires_at = time.time() + confirm_secs
            self._pending_confirm = {
                "token": confirm_token,
                "expires_at": expires_at,
                "confirm_window_secs": confirm_secs,
                "dry_run": dry_run,
            }
            self._deadman_task = asyncio.create_task(self._deadman_watchdog(confirm_token, confirm_secs, dry_run))
            self._audit("warning", "ufw_deadman_armed", "", f"系統防火牆已套用，啟動 {confirm_secs} 秒防鎖死確認保險 (token={confirm_token})")
        else:
            self._pending_confirm = None
            self._audit("info", "ufw_disabled", "", "管理員已暫停系統級 UFW 防火牆")

        return {
            "status": "pending_confirmation" if enable else "disabled",
            "pending_confirm": self._pending_confirm,
            "overview": self.get_overview(),
        }

    async def _deadman_watchdog(self, token: str, wait_secs: float, dry_run: bool):
        try:
            await asyncio.sleep(wait_secs)
            if self._pending_confirm and self._pending_confirm.get("token") == token:
                logger.warning(f"[Firewall] ⚠️ 超過 {wait_secs}s 未收到管理員連線確認，觸發防鎖死自動回滾！")
                if not dry_run and os.name == "posix" and self._find_ufw_bin():
                    self._run_ufw_raw(["--force", "disable"])
                self._pending_confirm = None
                self._audit("critical", "ufw_deadman_rollback", "", f"超過 {wait_secs} 秒未確認連線，已自動回滾並停用 UFW 防止遠端失聯！")
                self._push_alert("⏪ 防火牆觸發防鎖死自動回滾", f"因 {wait_secs} 秒內未收到網頁確認，系統已自動停用新 UFW 規則確保您不會失聯。")
        except asyncio.CancelledError:
            pass

    def confirm_ufw_change(self, token: str) -> Dict[str, Any]:
        if not self._pending_confirm or self._pending_confirm.get("token") != token:
            raise ValueError("無待確認的防火牆變更或確認碼已過期")
        if self._deadman_task and not self._deadman_task.done():
            self._deadman_task.cancel()
        self._pending_confirm = None
        self.cfg["ufw_managed"] = True
        self.db.set_service_config("firewall", True, self.cfg, {})
        self._audit("info", "ufw_confirmed", "", "管理員已確認連線正常，系統防火牆規則永久生效")
        return {"status": "confirmed", "overview": self.get_overview()}

    # ------------------------------------------------------------------
    # Overview Snapshot for Frontend
    # ------------------------------------------------------------------
    def get_overview(self) -> Dict[str, Any]:
        self._reload_blocked_cache()
        with self.db._lock, self.db._connect() as conn:
            logs = [dict(r) for r in conn.execute("SELECT * FROM firewall_audit_logs ORDER BY ts DESC LIMIT 30").fetchall()]
        return {
            "settings": dict(self.cfg),
            "system_ufw": self.inspect_system_ufw(),
            "pending_confirm": self._pending_confirm,
            "rules": self.list_rules(),
            "blocked_ips": list(self._blocked_cache.values()),
            "listening_ports": self.scan_listening_ports(),
            "audit_logs": logs,
        }
