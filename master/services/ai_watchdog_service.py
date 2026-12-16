# ==============================================================================
#  Rack Master v9.1 - 本地 AI 離線診斷、自動修復與智慧告警守護者 (AIWatchdogService)
#  核心安全鐵律：
#    1. 絕不允許 LLM 自由生成並執行任意 Shell 指令！
#    2. 僅允許從嚴格寫死白名單 (restart_container / restart_service / wol_wake_node /
#       vacuum_logs / alert_only) 挑選修復動作，且容器名與服務名皆受白名單驗證。
#    3. 內建熔斷器 (30 分鐘內同目標最多自動修復 2 次)，避免無限重啟迴圈。
#    4. 結合夜間模式 (NightModeService)，排程休眠期間絕不誤判離線或誤喚醒節點。
# ==============================================================================

import asyncio
import json
import logging
import re
import socket
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.AIWatchdog")

WHITELIST_CONTAINERS = {
    "homeassistant",
    "matter-hub",
    "open-webui",
    "openclaw",
    "adguardhome",
    "uptime-kuma",
    "memos",
    "n8n",
    "rustdesk-hbbs",
    "rustdesk-hbbr",
}

WHITELIST_SERVICES = {
    "ollama",
    "cloudflared",
    "rack-agent",
    "rack-canary-honeypot",
}

WHITELIST_ACTIONS = {
    "restart_container",
    "restart_service",
    "wol_wake_node",
    "vacuum_logs",
    "alert_only",
}

# 核心服務 -> 預設白名單修復對應 (node_id, action, action_target, probe_url_template)
SERVICE_REMEDIATION_MAP: Dict[str, Dict[str, str]] = {
    "ollama": {"node_id": "jetson_agx", "action": "restart_service", "target": "ollama"},
    "open_webui": {"node_id": "kali_pi4_8g", "action": "restart_container", "target": "open-webui"},
    "openclaw": {"node_id": "jetson_nano", "action": "restart_container", "target": "openclaw"},
    "home_assistant": {"node_id": "rpi_4g_ha", "action": "restart_container", "target": "homeassistant"},
    "matter_hub": {"node_id": "rpi_4g_ha", "action": "restart_container", "target": "matter-hub"},
    "adguard_dns": {"node_id": "kali_pi4_8g", "action": "restart_container", "target": "adguardhome"},
    "uptime_kuma": {"node_id": "kali_pi4_8g", "action": "restart_container", "target": "uptime-kuma"},
    "memos_notes": {"node_id": "kali_pi4_8g", "action": "restart_container", "target": "memos"},
    "n8n_auto": {"node_id": "kali_pi4_8g", "action": "restart_container", "target": "n8n"},
}


def send_wol_magic_packet(mac_address: str) -> bool:
    clean = re.sub(r"[^0-9A-Fa-f]", "", mac_address or "")
    if len(clean) != 12:
        return False
    pkt = bytes.fromhex("FF" * 6 + clean * 16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(pkt, ("255.255.255.255", 9))
    return True


def _extract_json_block(text: str) -> Dict[str, Any]:
    if not text:
        return {}
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    cand = m.group(1) if m else ""
    if not cand:
        fb = text.find("{")
        lb = text.rfind("}")
        if fb != -1 and lb > fb:
            cand = text[fb : lb + 1]
    if not cand:
        return {}
    try:
        obj = json.loads(cand)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


class AIWatchdogService:
    """機櫃與服務離線之本地 AI 診斷、安全白名單自動修復與告警守護服務"""

    def __init__(
        self,
        db: DatabaseManager,
        local_models=None,
        alert_service=None,
        night_mode_service=None,
        uptime_service=None,
        audit_service=None,
    ):
        self.db = db
        self.local_models = local_models
        self.alerts = alert_service
        self.night_mode = night_mode_service
        self.uptime = uptime_service
        self.audit = audit_service
        self._node_offline_since: Dict[str, float] = {}
        self._in_progress: set = set()
        self._ensure_tables()
        self._load_settings()

    def _ensure_tables(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ai_watchdog_incidents (
                    id TEXT PRIMARY KEY,
                    target_id TEXT NOT NULL,
                    target_name TEXT NOT NULL,
                    node_id TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'service_down',
                    status TEXT NOT NULL DEFAULT 'open',
                    severity TEXT NOT NULL DEFAULT 'warning',
                    error_detail TEXT NOT NULL DEFAULT '',
                    diag_snapshot TEXT NOT NULL DEFAULT '',
                    ai_diagnosis_md TEXT NOT NULL DEFAULT '',
                    ai_model TEXT NOT NULL DEFAULT '',
                    recommended_action TEXT NOT NULL DEFAULT 'alert_only',
                    action_target TEXT NOT NULL DEFAULT '',
                    action_executed INTEGER NOT NULL DEFAULT 0,
                    action_result TEXT NOT NULL DEFAULT '',
                    verified_up INTEGER NOT NULL DEFAULT 0,
                    created_ts REAL NOT NULL,
                    resolved_ts REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_watchdog_target_ts
                  ON ai_watchdog_incidents(target_id, created_ts DESC);
                """
            )

    def _load_settings(self):
        defaults = {
            "enabled": True,
            "auto_heal_enabled": True,
            "ai_model": "",
            "cooldown_minutes": 30,
            "max_heals_per_window": 2,
            "node_offline_grace_secs": 90,
            "notify_channels": True,
        }
        rec = self.db.get_service_config("ai_watchdog", include_secrets=False) or {}
        stored = rec.get("config") if isinstance(rec.get("config"), dict) else rec
        merged = dict(defaults)
        if isinstance(stored, dict):
            for k in defaults:
                if k in stored:
                    merged[k] = stored[k]
        self.cfg = merged
        self.db.set_service_config("ai_watchdog", True, self.cfg, {})

    def get_settings(self) -> Dict[str, Any]:
        return dict(self.cfg)

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        for bkey in ("enabled", "auto_heal_enabled", "notify_channels"):
            if bkey in payload:
                self.cfg[bkey] = bool(payload[bkey])
        if "ai_model" in payload and payload["ai_model"] is not None:
            self.cfg["ai_model"] = str(payload["ai_model"]).strip()[:120]
        if "cooldown_minutes" in payload:
            self.cfg["cooldown_minutes"] = max(5, min(180, int(payload["cooldown_minutes"] or 30)))
        if "max_heals_per_window" in payload:
            self.cfg["max_heals_per_window"] = max(1, min(5, int(payload["max_heals_per_window"] or 2)))
        if "node_offline_grace_secs" in payload:
            self.cfg["node_offline_grace_secs"] = max(30, min(600, int(payload["node_offline_grace_secs"] or 90)))
        self.db.set_service_config("ai_watchdog", True, self.cfg, {})
        return self.get_settings()

    def _is_night_mode_active(self) -> bool:
        if not self.night_mode:
            return False
        try:
            st = self.night_mode.get_status()
            return bool(st.get("active"))
        except Exception:
            return False

    def _count_recent_heals(self, target_id: str) -> int:
        cutoff = time.time() - (int(self.cfg.get("cooldown_minutes", 30)) * 60.0)
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS cnt FROM ai_watchdog_incidents
                   WHERE target_id = ? AND action_executed = 1 AND created_ts >= ?""",
                (target_id, cutoff),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def _has_recent_open_incident(self, target_id: str, window_secs: float = 300.0) -> bool:
        cutoff = time.time() - window_secs
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute(
                """SELECT id FROM ai_watchdog_incidents
                   WHERE target_id = ? AND status = 'open' AND created_ts >= ? LIMIT 1""",
                (target_id, cutoff),
            ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    #  SSH 安全唯讀診斷 & 嚴格白名單修復執行器
    # ------------------------------------------------------------------
    def _ssh_exec_node(self, node_id: str, cmd: str, timeout: int = 18) -> Tuple[int, str]:
        if not node_id or node_id in ("master_pi", "external"):
            return -1, "本目標不適用遠端 SSH 動作"
        dev = self.db.get_device(node_id, include_secrets=True)
        if not dev:
            return -1, f"資料庫找不到節點 {node_id}"
        ip = (dev.get("ip") or "").strip()
        user = (dev.get("ssh_user") or "").strip()
        pwd = (dev.get("ssh_pass") or "").strip()
        if not ip or not user or not pwd:
            return -1, f"節點 {node_id} 未設定完整 SSH 憑證"

        try:
            from core.ssh_security import connect_ssh, exec_sudo

            s = connect_ssh(ip, username=user, password=pwd, db=self.db, timeout=8)
            try:
                if cmd.startswith("__SUDO__:"):
                    rc, o_txt, e_txt = exec_sudo(s, cmd[len("__SUDO__:"):], password=pwd, timeout=timeout)
                else:
                    _, out, err = s.exec_command(cmd, timeout=timeout)
                    rc = out.channel.recv_exit_status()
                    o_txt = out.read().decode("utf-8", errors="ignore").strip()
                    e_txt = err.read().decode("utf-8", errors="ignore").strip()
            finally:
                s.close()
            merged = "\n".join(x for x in (o_txt.strip(), e_txt.strip()) if x).strip()
            return rc, merged[:2400]
        except Exception as e:
            return -1, f"SSH 連線失敗 ({ip}): {type(e).__name__}: {e}"

    def _collect_readonly_diag(self, node_id: str, container_or_svc: str = "", action_hint: str = "") -> str:
        dev = self.db.get_device(node_id, include_secrets=True) if node_id else None
        if not dev:
            return "無法收集節點 SSH 診斷快照（目標非受控節點或無憑證）。"
        parts = [
            "echo '=== DISK & MEM ==='; df -h /; free -m",
            "echo '=== UFW ==='; ufw status 2>/dev/null | head -n 15 || true",
        ]
        if action_hint == "restart_container" and container_or_svc in WHITELIST_CONTAINERS:
            parts.append(
                f"echo '=== DOCKER {container_or_svc} ==='; "
                f"docker ps -a --filter name=^/{container_or_svc}$ --format '{{{{.Names}}}}|{{{{.Status}}}}' 2>/dev/null; "
                f"docker logs --tail 20 {container_or_svc} 2>&1 || true"
            )
        elif action_hint == "restart_service" and container_or_svc in WHITELIST_SERVICES:
            parts.append(
                f"echo '=== SYSTEMD {container_or_svc} ==='; "
                f"systemctl status {container_or_svc} --no-pager -n 15 2>&1 || true"
            )
        else:
            parts.append("echo '=== FAILED UNITS ==='; systemctl list-units --type=service --state=failed --no-pager 2>/dev/null | head -n 12")
        rc, out = self._ssh_exec_node(node_id, "__SUDO__:" + "; ".join(parts), timeout=16)
        return out or f"(SSH rc={rc})"

    def _execute_whitelisted_action_sync(self, node_id: str, action: str, action_target: str) -> Tuple[bool, str]:
        """嚴格驗證白名單後才執行修復指令（絕不執行任何未白名單化命令）"""
        if action not in WHITELIST_ACTIONS:
            return False, f"安全攔截：未授權的修復動作 `{action}`"
        if action == "alert_only":
            return False, "僅警告模式，不執行系統變更"
        if action == "restart_container" and action_target not in WHITELIST_CONTAINERS:
            return False, f"安全攔截：容器 `{action_target}` 不在白名單內"
        if action == "restart_service" and action_target not in WHITELIST_SERVICES:
            return False, f"安全攔截：系統服務 `{action_target}` 不在白名單內"

        dev = self.db.get_device(node_id, include_secrets=True) if node_id else None
        if not dev:
            return False, f"找不到節點 `{node_id}`"

        if action == "wol_wake_node":
            mac = (dev.get("mac") or "").strip()
            if not mac:
                return False, f"節點 `{node_id}` 未登錄 MAC 位址，無法發送 WoL"
            ok = send_wol_magic_packet(mac)
            return ok, f"已向 {dev.get('name', node_id)} ({mac}) 發送 Wake-on-LAN 喚醒封包" if ok else "WoL MAC 格式無效"

        if action == "restart_container":
            rc, out = self._ssh_exec_node(
                node_id,
                f"__SUDO__:docker restart {action_target}",
                timeout=30,
            )
            return (rc == 0), (f"已重啟容器 {action_target}: {out}" if rc == 0 else f"重啟容器失敗 (rc={rc}): {out}")

        if action == "restart_service":
            rc, out = self._ssh_exec_node(
                node_id,
                f"__SUDO__:systemctl restart {action_target} && systemctl is-active {action_target}",
                timeout=25,
            )
            return (rc == 0), (f"已重啟系統服務 {action_target}: {out}" if rc == 0 else f"重啟服務失敗 (rc={rc}): {out}")

        if action == "vacuum_logs":
            rc, out = self._ssh_exec_node(
                node_id,
                "__SUDO__:journalctl --vacuum-size=100M && df -h /",
                timeout=25,
            )
            return (rc == 0), (f"已安全清理系統日誌: {out}" if rc == 0 else f"清理日誌失敗 (rc={rc}): {out}")

        return False, "未知白名單操作"

    # ------------------------------------------------------------------
    #  本地 AI 根因研判
    # ------------------------------------------------------------------
    async def _diagnose_with_ai(
        self,
        target_name: str,
        target_id: str,
        node_id: str,
        error_detail: str,
        diag_snapshot: str,
        allowed_action: str,
        allowed_target: str,
        force_fallback: bool = False,
    ) -> Dict[str, Any]:
        prompt = (
            "你是 Rack Master 資深 Linux/Docker/網路維運 AI 工程師。請嚴格使用【台灣繁體中文（正體中文）】分析以下機櫃異常。\n"
            f"- 異常服務/節點：{target_name} (id={target_id}, node={node_id})\n"
            f"- 錯誤訊息：{error_detail}\n"
            f"- 可用的安全白名單修復動作：{allowed_action} (target={allowed_target or '無'})\n"
            f"- 實機唯讀診斷快照：\n{diag_snapshot[:1800]}\n\n"
            "請分析根因：若錯誤像是防火牆 UFW 擋住、設定錯誤或 SSH 完全不通，請選 `alert_only` 並給人工步驟；"
            "若服務/容器當機、卡死或無回應且白名單動作可恢復，請建議該白名單動作。\n"
            "請嚴格輸出 JSON（不要加其他雜訊）：\n"
            '{"severity":"warning 或 critical","recommended_action":"'
            + allowed_action
            + ' 或 alert_only","summary_md":"### 🔍 根因研判\\n...\\n### 🛠️ 建議處置\\n..."}'
        )

        if not force_fallback and self.local_models is not None:
            try:
                res = await self.local_models.generate_text(
                    prompt,
                    selection=self.cfg.get("ai_model") or "",
                    num_predict=420,
                    num_ctx=3072,
                    temperature=0.2,
                    timeout=75.0,
                )
                parsed = _extract_json_block(res.get("text") or "")
                rec_act = str(parsed.get("recommended_action") or "alert_only").strip()
                if rec_act not in WHITELIST_ACTIONS:
                    rec_act = "alert_only"
                sev = str(parsed.get("severity") or "warning").strip().lower()
                if sev not in ("warning", "critical"):
                    sev = "warning"
                md = to_traditional_tw(str(parsed.get("summary_md") or res.get("text") or "").strip())
                if md:
                    return {
                        "severity": sev,
                        "recommended_action": rec_act,
                        "summary_md": md,
                        "ai_model": f"{res['model']} ({res['node_name']})",
                    }
            except Exception as e:
                logger.warning(f"[AIWatchdog] 本地 AI 診斷失敗，切換規則引擎保底: {e}")

        # 規則引擎保底（當本地 Ollama 本身離線時仍能精準修復 Ollama！）
        lower_diag = (diag_snapshot + " " + error_detail).lower()
        if "timeout" in lower_diag and "ufw" in lower_diag and "up " in lower_diag:
            rec_act = "alert_only"
            md = (
                f"### 🔍 根因研判（規則引擎保底）\n"
                f"- 目標 `{target_name}` 容器處於運行狀態，但連線發生逾時（`{error_detail}`），高度疑似目標主機防火牆 UFW 未放行該服務連接埠。\n"
                f"### 🛠️ 建議處置\n"
                f"- 請檢查節點 `{node_id}` 之 `sudo ufw status` 並放行對應內網埠口。"
            )
        else:
            rec_act = allowed_action if allowed_action in WHITELIST_ACTIONS else "alert_only"
            md = (
                f"### 🔍 根因研判（規則引擎保底）\n"
                f"- 目標 `{target_name}` 偵測異常：`{error_detail}`。\n"
                f"### 🛠️ 建議處置\n"
                f"- 建議執行安全白名單動作：`{rec_act}` ({allowed_target or node_id}) 並重新驗證存活狀態。"
            )
        return {
            "severity": "warning",
            "recommended_action": rec_act,
            "summary_md": to_traditional_tw(md),
            "ai_model": "rule-fallback",
        }

    def _notify_channels(self, title: str, body: str):
        if not self.cfg.get("notify_channels") or not self.alerts:
            return
        try:
            for ch in self.alerts.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    self.alerts.send_via_channel(ch, title, body[:900])
        except Exception as e:
            logger.debug(f"[AIWatchdog] 推播通知略過: {e}")

    def _record_audit(self, action: str, target: str, detail: str):
        if self.audit is None:
            return
        try:
            self.audit.record(action=action, actor="ai_watchdog", ip="127.0.0.1", target=target, detail=detail)
        except Exception:
            pass

    # ------------------------------------------------------------------
    #  核心觸發流程：服務離線 / 節點離線事件處理
    # ------------------------------------------------------------------
    async def handle_service_down(
        self,
        target_meta: Dict[str, Any],
        check_result: Dict[str, Any],
        consec_fails: int = 2,
        force_manual: bool = False,
        force_fallback: bool = False,
    ) -> Optional[Dict[str, Any]]:
        if not self.cfg.get("enabled") and not force_manual:
            return None
        sid = str(target_meta.get("id") or "")
        if not sid or sid == "external":
            return None
        if not force_manual and self._is_night_mode_active():
            return None
        if not force_manual and (sid in self._in_progress or self._has_recent_open_incident(sid, 300.0)):
            return None

        self._in_progress.add(sid)
        try:
            rem = SERVICE_REMEDIATION_MAP.get(sid) or {}
            node_id = str(rem.get("node_id") or target_meta.get("node_id") or "")
            allowed_action = str(rem.get("action") or "alert_only")
            allowed_target = str(rem.get("target") or "")
            target_name = str(target_meta.get("name") or sid)
            error_detail = str(check_result.get("note") or f"HTTP {check_result.get('status_code', 0)}")

            loop = asyncio.get_running_loop()
            diag_snap = ""
            if node_id and node_id not in ("master_pi", "external"):
                diag_snap = await loop.run_in_executor(
                    None, self._collect_readonly_diag, node_id, allowed_target, allowed_action
                )

            ai_res = await self._diagnose_with_ai(
                target_name=target_name,
                target_id=sid,
                node_id=node_id,
                error_detail=error_detail,
                diag_snapshot=diag_snap,
                allowed_action=allowed_action,
                allowed_target=allowed_target,
                force_fallback=force_fallback,
            )

            rec_action = ai_res["recommended_action"]
            severity = ai_res["severity"]
            action_executed = 0
            action_result = ""
            verified_up = 0
            status = "open"
            resolved_ts = 0.0

            # 判斷是否執行安全白名單自動修復
            if self.cfg.get("auto_heal_enabled") and rec_action != "alert_only" and rec_action == allowed_action:
                recent_heals = self._count_recent_heals(sid)
                max_heals = int(self.cfg.get("max_heals_per_window", 2))
                if recent_heals >= max_heals:
                    severity = "critical"
                    action_result = (
                        f"已觸發防呆熔斷器（{self.cfg.get('cooldown_minutes', 30)} 分鐘內已自動修復 {recent_heals} 次），"
                        "停止重複重啟並升級為高危人工告警。"
                    )
                else:
                    ok_exec, exec_msg = await loop.run_in_executor(
                        None, self._execute_whitelisted_action_sync, node_id, rec_action, allowed_target
                    )
                    action_executed = 1
                    action_result = exec_msg
                    self._record_audit("ai_watchdog_auto_heal", sid, f"{rec_action}:{allowed_target} -> {ok_exec}")
                    if ok_exec and target_meta.get("url"):
                        await asyncio.sleep(4.0)
                        try:
                            async with httpx.AsyncClient(timeout=4.0) as client:
                                vr = await client.get(target_meta["url"], follow_redirects=True)
                                if vr.status_code < 500:
                                    verified_up = 1
                                    status = "healed"
                                    resolved_ts = time.time()
                                    action_result += f" ｜ 驗證恢復成功 (HTTP {vr.status_code})"
                        except Exception as ve:
                            action_result += f" ｜ 修復後重測仍異常 ({type(ve).__name__})"

            inc_id = f"inc_{uuid.uuid4().hex[:10]}"
            now = time.time()
            inc = {
                "id": inc_id,
                "target_id": sid,
                "target_name": target_name,
                "node_id": node_id,
                "kind": "service_down",
                "status": status,
                "severity": severity,
                "error_detail": error_detail[:300],
                "diag_snapshot": diag_snap[:2000],
                "ai_diagnosis_md": ai_res["summary_md"],
                "ai_model": ai_res["ai_model"],
                "recommended_action": rec_action,
                "action_target": allowed_target,
                "action_executed": bool(action_executed),
                "action_result": action_result[:600],
                "verified_up": bool(verified_up),
                "created_ts": now,
                "resolved_ts": resolved_ts,
            }
            self._save_incident(inc)

            badge = "✅ AI 已自動修復恢復" if status == "healed" else "🚨 需關注／AI 異常告警"
            self._notify_channels(
                f"{badge}：{target_name}",
                f"原因：{error_detail}\n動作：{rec_action} ({action_result or '僅告警'})\n{ai_res['summary_md'][:450]}",
            )
            return inc
        finally:
            self._in_progress.discard(sid)

    async def check_offline_nodes(self, snapshot: Dict[str, Any]):
        """巡檢常駐實體節點是否異常離線超過寬限期（忽略夜間休眠與彈性電腦節點）"""
        if not self.cfg.get("enabled") or self._is_night_mode_active():
            return
        nodes = (snapshot or {}).get("nodes") or {}
        now = time.time()
        grace = float(self.cfg.get("node_offline_grace_secs", 90))

        for nid, nd in nodes.items():
            if nd.get("ephemeral") or nd.get("ephemeral_hint") or nd.get("suppress_offline_alert"):
                continue
            if nd.get("type") in ("switch", "router", "master"):
                continue
            if nd.get("online"):
                self._node_offline_since.pop(nid, None)
                continue

            since = self._node_offline_since.setdefault(nid, now)
            if (now - since) < grace:
                continue
            if nid in self._in_progress or self._has_recent_open_incident(f"node:{nid}", 600.0):
                continue

            self._in_progress.add(nid)
            try:
                dev = self.db.get_device(nid, include_secrets=False) or {}
                has_mac = bool((dev.get("mac") or "").strip())
                allowed_action = "wol_wake_node" if has_mac else "alert_only"
                ai_res = await self._diagnose_with_ai(
                    target_name=nd.get("name") or nid,
                    target_id=f"node:{nid}",
                    node_id=nid,
                    error_detail=f"節點離線超過 {int(now - since)} 秒 (IP: {nd.get('ip')})",
                    diag_snapshot="節點 Agent 心跳逾時，可能斷電、當機或網路中斷。",
                    allowed_action=allowed_action,
                    allowed_target=nid,
                )
                act_exec = 0
                act_res = ""
                if self.cfg.get("auto_heal_enabled") and ai_res["recommended_action"] == "wol_wake_node" and has_mac:
                    if self._count_recent_heals(f"node:{nid}") < int(self.cfg.get("max_heals_per_window", 2)):
                        loop = asyncio.get_running_loop()
                        ok_w, msg_w = await loop.run_in_executor(
                            None, self._execute_whitelisted_action_sync, nid, "wol_wake_node", nid
                        )
                        act_exec = 1 if ok_w else 0
                        act_res = msg_w

                inc = {
                    "id": f"inc_{uuid.uuid4().hex[:10]}",
                    "target_id": f"node:{nid}",
                    "target_name": nd.get("name") or nid,
                    "node_id": nid,
                    "kind": "node_offline",
                    "status": "open",
                    "severity": "critical",
                    "error_detail": f"常駐節點離線超過 {int(now - since)} 秒",
                    "diag_snapshot": f"IP={nd.get('ip')}",
                    "ai_diagnosis_md": ai_res["summary_md"],
                    "ai_model": ai_res["ai_model"],
                    "recommended_action": ai_res["recommended_action"],
                    "action_target": nid,
                    "action_executed": bool(act_exec),
                    "action_result": act_res,
                    "verified_up": False,
                    "created_ts": now,
                    "resolved_ts": 0.0,
                }
                self._save_incident(inc)
                self._notify_channels(
                    f"🚨 實體節點離線告警：{inc['target_name']}",
                    f"{inc['error_detail']}\n{act_res}\n{ai_res['summary_md'][:450]}",
                )
            finally:
                self._in_progress.discard(nid)

    def _save_incident(self, inc: Dict[str, Any]):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO ai_watchdog_incidents
                   (id, target_id, target_name, node_id, kind, status, severity, error_detail,
                    diag_snapshot, ai_diagnosis_md, ai_model, recommended_action, action_target,
                    action_executed, action_result, verified_up, created_ts, resolved_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    inc["id"],
                    inc["target_id"],
                    inc["target_name"],
                    inc["node_id"],
                    inc["kind"],
                    inc["status"],
                    inc["severity"],
                    inc["error_detail"],
                    inc["diag_snapshot"],
                    inc["ai_diagnosis_md"],
                    inc["ai_model"],
                    inc["recommended_action"],
                    inc["action_target"],
                    1 if inc["action_executed"] else 0,
                    inc["action_result"],
                    1 if inc["verified_up"] else 0,
                    inc["created_ts"],
                    inc["resolved_ts"],
                ),
            )
            conn.execute(
                "DELETE FROM ai_watchdog_incidents WHERE id NOT IN (SELECT id FROM ai_watchdog_incidents ORDER BY created_ts DESC LIMIT 60)"
            )

    def list_incidents(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_watchdog_incidents ORDER BY created_ts DESC LIMIT ?",
                (max(1, min(60, limit)),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["action_executed"] = bool(d["action_executed"])
            d["verified_up"] = bool(d["verified_up"])
            out.append(d)
        return out

    def handle_service_recovered(self, service_id: str, latency_ms: float = 0.0):
        """服務探針確認已恢復在線時，自動結案該服務先前殘留的 open 異常事件"""
        if not service_id:
            return
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute(
                """UPDATE ai_watchdog_incidents
                   SET status = 'resolved', verified_up = 1, resolved_ts = ?,
                       action_result = CASE
                           WHEN action_result = '' THEN ?
                           ELSE action_result || ' | ' || ?
                       END
                   WHERE target_id = ? AND status = 'open'""",
                (
                    now,
                    f"探針確認服務已恢復在線 ({int(latency_ms)}ms)",
                    f"探針確認恢復 ({int(latency_ms)}ms)",
                    service_id,
                ),
            )
            if cur.rowcount > 0:
                logger.info(f"[AIWatchdog] 服務 {service_id} 已恢復在線，自動結案 {cur.rowcount} 筆殘留告警")

    async def manual_heal_incident(self, incident_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM ai_watchdog_incidents WHERE id = ?", (incident_id,)).fetchone()
        if not row:
            raise KeyError("找不到該筆異常事件")
        inc = dict(row)
        act = inc["recommended_action"]
        # 始終同步最新 SERVICE_REMEDIATION_MAP（避免服務搬遷後舊告警仍打到舊節點，如 Open WebUI 已遷至 Kali）
        rem = SERVICE_REMEDIATION_MAP.get(inc["target_id"])
        if rem:
            inc["node_id"] = rem["node_id"]
            if act == "alert_only" or not inc.get("action_target"):
                act = rem["action"]
            inc["action_target"] = rem["target"]
        loop = asyncio.get_running_loop()
        ok, msg = await loop.run_in_executor(
            None, self._execute_whitelisted_action_sync, inc["node_id"], act, inc["action_target"]
        )
        new_status = "healed" if ok else inc["status"]
        resolved_ts = time.time() if ok else float(inc["resolved_ts"] or 0)
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """UPDATE ai_watchdog_incidents
                   SET node_id = ?, action_target = ?, action_executed = 1, action_result = ?, status = ?, verified_up = ?, resolved_ts = ?
                   WHERE id = ?""",
                (inc["node_id"], inc["action_target"], msg[:600], new_status, 1 if ok else 0, resolved_ts, incident_id),
            )
        self._record_audit("ai_watchdog_manual_heal", inc["target_id"], f"{inc['node_id']}:{act}:{inc['action_target']} -> {ok}")
        return {"ok": ok, "message": msg, "overview": self.get_overview()}

    def resolve_incident(self, incident_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "UPDATE ai_watchdog_incidents SET status = 'resolved', resolved_ts = ? WHERE id = ?",
                (time.time(), incident_id),
            )
        return {"status": "resolved", "overview": self.get_overview()}

    async def run_cluster_ai_audit(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """手動一鍵「全機櫃 AI 健檢」：檢查目前離線服務、高負載/高磁碟節點並產出繁中建議"""
        nodes = (snapshot or {}).get("nodes") or {}
        up_ov = self.uptime.get_overview(nodes) if self.uptime else {"services": []}
        down_svcs = [s for s in (up_ov.get("services") or []) if s.get("up") is False]
        lines = []
        for s in (up_ov.get("services") or []):
            lines.append(
                f"服務 {s['name']}({s['id']}): {'在線' if s.get('up') else '離線'} | 可用率 {s.get('uptime_pct')}% | 延遲 {s.get('latest_ms')}ms | 備註:{s.get('latest_note')}"
            )
        for nid, nd in nodes.items():
            if nd.get("type") in ("switch", "router"):
                continue
            ram_pct = (nd.get("memory") or {}).get("percent", nd.get("ram_percent"))
            lines.append(
                f"節點 {nd.get('name', nid)}: {'在線' if nd.get('online') else '離線'} | CPU {nd.get('cpu_percent')}% | RAM {ram_pct}% | 磁碟 {nd.get('disk_percent')}% | 溫度 {nd.get('temp_c')}°C"
            )

        summary_text = "\n".join(lines) or "無節點資訊"
        prompt = (
            "你是 Rack Master 家庭機櫃總工程師。請嚴格使用【台灣繁體中文（正體中文）】針對以下全機櫃即時健康指標給出一份精煉的健檢報告（約 250～350 字）：\n"
            "請分 3 點：1. 🟢 整體健康評分與亮點 2. ⚠️ 發現的潛在風險或異常（若有離線服務、磁碟>75%、記憶體>75% 請明確指出） 3. 🛠️ 優先處理建議。\n\n"
            f"即時狀態：\n{summary_text}"
        )
        report_md = ""
        used_model = "rule-fallback"
        if self.local_models is not None:
            try:
                res = await self.local_models.generate_text(
                    prompt, selection=self.cfg.get("ai_model") or "", num_predict=520, num_ctx=3072, temperature=0.25, timeout=90.0
                )
                report_md = res["text"]
                used_model = f"{res['model']} ({res['node_name']})"
            except Exception as e:
                logger.warning(f"[AIWatchdog] 全機櫃健檢 AI 呼叫失敗: {e}")

        if not report_md:
            if down_svcs:
                names = "、".join(s["name"] for s in down_svcs)
                report_md = f"### ⚠️ 偵測到 {len(down_svcs)} 個異常服務\n- 離線項目：{names}\n- 建議立即檢視對應容器日誌或使用安全白名單重啟。"
            else:
                report_md = "### 🟢 全機櫃健康狀態良好\n- 所有受監控核心服務皆在線運作，無嚴重異常。"

        return {
            "report_md": to_traditional_tw(report_md),
            "model": used_model,
            "down_count": len(down_svcs),
            "checked_at": time.time(),
        }

    def get_overview(self) -> Dict[str, Any]:
        incidents = self.list_incidents(25)
        open_cnt = sum(1 for i in incidents if i["status"] == "open")
        healed_cnt = sum(1 for i in incidents if i["status"] == "healed")
        return {
            "settings": self.get_settings(),
            "open_count": open_cnt,
            "healed_count": healed_cnt,
            "whitelist_containers": sorted(WHITELIST_CONTAINERS),
            "whitelist_services": sorted(WHITELIST_SERVICES),
            "incidents": incidents,
        }
