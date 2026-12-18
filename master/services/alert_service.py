# ==============================================================================
#  Rack Master v2.0 - 主動推播告警與排風扇聯動引擎 (SMART / 過熱 / 離線推播)
#  支援通道：Telegram Bot, Discord Webhook, LINE Notify / Messaging, 通用 Webhook
# ==============================================================================

import json
import time
import logging
import urllib.parse
import urllib.request
from typing import Dict, Any, List, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.Alerts")


class AlertService:
    """即時評估節點溫度、NAS 硬碟溫度、SMART 健康與異常離線，推播通知並聯動 HA 風扇"""

    def __init__(self, db: DatabaseManager, ha_service=None):
        self.db = db
        self.ha_service = ha_service
        self._last_fired: Dict[str, float] = {}
        self._offline_since: Dict[str, float] = {}

    # ------------------------------------------------------------------
    # Channel CRUD & Push Senders
    # ------------------------------------------------------------------
    def list_channels(self, include_secrets: bool = False) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM notification_channels ORDER BY updated_at DESC").fetchall()
            out = []
            for r in rows:
                cfg = self.db.security.decrypt_json(r["config_enc"])
                if not include_secrets:
                    cfg = {k: ("********" if v else "") for k, v in cfg.items()}
                out.append({
                    "id": r["id"],
                    "name": r["name"],
                    "kind": r["kind"],
                    "enabled": bool(r["enabled"]),
                    "config": cfg,
                })
            return out

    def upsert_channel(self, payload: Dict[str, Any]):
        cid = payload.get("id") or f"ch_{int(time.time())}"
        kind = payload.get("kind", "webhook")
        name = payload.get("name", kind.upper())
        enabled = 1 if payload.get("enabled", True) else 0
        new_cfg = payload.get("config") or {}
        with self.db._lock, self.db._connect() as conn:
            existing = conn.execute("SELECT config_enc FROM notification_channels WHERE id = ?", (cid,)).fetchone()
            merged = self.db.security.decrypt_json(existing["config_enc"]) if existing else {}
            for k, v in new_cfg.items():
                if v != "********" and v is not None:
                    merged[k] = v
            conn.execute(
                """INSERT INTO notification_channels (id, name, kind, enabled, config_enc, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    enabled = excluded.enabled,
                    config_enc = excluded.config_enc,
                    updated_at = excluded.updated_at""",
                (cid, name, kind, enabled, self.db.security.encrypt_json(merged), time.time()),
            )
        return cid

    def delete_channel(self, cid: str):
        with self.db._lock, self.db._connect() as conn:
            conn.execute("DELETE FROM notification_channels WHERE id = ?", (cid,))

    def send_via_channel(self, channel: Dict[str, Any], title: str, message: str) -> Dict[str, Any]:
        kind = channel.get("kind")
        cfg = channel.get("config") or {}
        full_text = f"🚨 【Rack Master 機架告警】\n{title}\n{message}"

        if kind == "telegram":
            bot_token = cfg.get("bot_token", "")
            chat_id = cfg.get("chat_id", "")
            url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
            data = json.dumps({"chat_id": chat_id, "text": full_text}).encode("utf-8")
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return {"ok": r.status == 200, "status": r.status}

        elif kind == "discord":
            webhook_url = cfg.get("webhook_url", "")
            data = json.dumps({"content": full_text}).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=data,
                headers={"Content-Type": "application/json", "User-Agent": "RackMasterAlert/2.0"},
            )
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return {"ok": r.status in (200, 204), "status": r.status}

        elif kind == "line":
            token = cfg.get("token", "")
            to_user = cfg.get("to", "")
            if to_user:
                url = "https://api.line.me/v2/bot/message/push"
                body = json.dumps({"to": to_user, "messages": [{"type": "text", "text": full_text}]}).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
            else:
                url = "https://notify-api.line.me/api/notify"
                body = urllib.parse.urlencode({"message": f"\n{title}\n{message}"}).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return {"ok": r.status == 200, "status": r.status}

        else:  # generic webhook
            webhook_url = cfg.get("webhook_url", "")
            data = json.dumps({"title": title, "message": message, "text": full_text, "ts": time.time()}).encode("utf-8")
            req = urllib.request.Request(webhook_url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return {"ok": 200 <= r.status < 300, "status": r.status}

    def test_channel(self, cid: str) -> Dict[str, Any]:
        channels = self.list_channels(include_secrets=True)
        ch = next((c for c in channels if c["id"] == cid), None)
        if not ch:
            raise KeyError("找不到推播通道")
        return self.send_via_channel(ch, "測試推播連線成功", "您的 Rack Master 主動告警通道運作正常！")

    # ------------------------------------------------------------------
    # Rules & Evaluation Loop
    # ------------------------------------------------------------------
    def list_rules(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM alert_rules ORDER BY id").fetchall()]

    def update_rule(self, rule_id: str, payload: Dict[str, Any]):
        cooldown_val = None
        if "cooldown_secs" in payload and payload["cooldown_secs"] is not None:
            cooldown_val = max(30, min(86400, int(payload["cooldown_secs"])))
        elif "cooldown_mins" in payload and payload["cooldown_mins"] is not None:
            cooldown_val = max(30, min(86400, int(payload["cooldown_mins"]) * 60))
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """UPDATE alert_rules SET
                    threshold = COALESCE(?, threshold),
                    cooldown_secs = COALESCE(?, cooldown_secs),
                    enabled = COALESCE(?, enabled),
                    trigger_ha_fan = COALESCE(?, trigger_ha_fan),
                    ha_fan_entity = COALESCE(?, ha_fan_entity)
                   WHERE id = ?""",
                (
                    payload.get("threshold"),
                    cooldown_val,
                    (1 if payload["enabled"] else 0) if "enabled" in payload else None,
                    (1 if payload["trigger_ha_fan"] else 0) if "trigger_ha_fan" in payload else None,
                    payload.get("ha_fan_entity"),
                    rule_id,
                ),
            )

    def get_silence_status(self) -> Dict[str, Any]:
        until = float(self.db.get_meta("alerts_silence_until", "0") or 0.0)
        rem = max(0, int(until - time.time()))
        return {
            "active": rem > 0,
            "silence_until": until,
            "remaining_secs": rem,
            "remaining_mins": (rem + 59) // 60 if rem > 0 else 0,
        }

    def set_silence(self, minutes: int = 60) -> Dict[str, Any]:
        mins = max(0, min(1440, int(minutes)))
        until = (time.time() + mins * 60.0) if mins > 0 else 0.0
        self.db.set_meta("alerts_silence_until", str(until))
        return self.get_silence_status()

    def list_events(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM alert_events ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def acknowledge_all(self):
        with self.db._lock, self.db._connect() as conn:
            conn.execute("UPDATE alert_events SET acknowledged = 1 WHERE acknowledged = 0")

    async def evaluate_snapshot(self, snapshot: Dict[str, Any], allow_external_push: bool = True):
        if not snapshot:
            return
        now = time.time()
        nodes = snapshot.get("nodes") or {}
        night_info = snapshot.get("night_mode") or {}
        night_active = bool(night_info.get("active", False))
        night_targets = set(night_info.get("target_devices") or [])

        rules = {r["id"]: r for r in self.list_rules() if r.get("enabled")}
        if not rules:
            return

        for nid, node in nodes.items():
            name = node.get("name", nid)
            online = bool(node.get("online"))

            # 1. 節點離線偵測 (排除夜間模式合法休眠中，以及彈性個人電腦節點 ephemeral！)
            if not online:
                if (night_active and nid in night_targets) or node.get("ephemeral") or node.get("suppress_offline_alert"):
                    self._offline_since.pop(nid, None)
                else:
                    since = self._offline_since.setdefault(nid, now)
                    rule = rules.get("node_offline")
                    if rule and (now - since) > float(rule["threshold"]):
                        await self._fire_event(
                            rule, nid, "warning",
                            f"節點離線: {name}",
                            f"{name} ({node.get('ip', '')}) 已持續離線超過 {int(now - since)} 秒",
                            allow_external_push,
                        )
                continue
            else:
                self._offline_since.pop(nid, None)

            # 2. 節點核心過熱偵測
            temp_c = node.get("temp_c")
            rule_nt = rules.get("node_temp_high")
            if rule_nt and isinstance(temp_c, (int, float)) and temp_c > float(rule_nt["threshold"]):
                await self._fire_event(
                    rule_nt, nid, "critical",
                    f"節點高溫告警: {name} ({temp_c}°C)",
                    f"{name} 核心溫度達 {temp_c}°C，超過安全閾值 {rule_nt['threshold']}°C",
                    allow_external_push,
                )

            # 3. 硬碟溫度與 SMART 健康偵測
            disks = (node.get("storage") or {}).get("disks") or []
            for d in disks:
                dname = d.get("model") or d.get("name", "disk")
                dtemp = d.get("temp_c")
                rule_dt = rules.get("disk_temp_high")
                if rule_dt and isinstance(dtemp, (int, float)) and dtemp > float(rule_dt["threshold"]):
                    await self._fire_event(
                        rule_dt, f"{nid}:{d.get('name')}", "warning",
                        f"NAS 硬碟過熱: {dname} ({dtemp}°C)",
                        f"位於 {name} 的硬碟 {dname} 溫度達 {dtemp}°C (閾值 {rule_dt['threshold']}°C)",
                        allow_external_push,
                    )
                rule_sm = rules.get("smart_unhealthy")
                if rule_sm and d.get("smart_healthy") is False:
                    await self._fire_event(
                        rule_sm, f"{nid}:{d.get('name')}", "critical",
                        f"硬碟 SMART 異常警報: {dname}",
                        f"位於 {name} 的硬碟 {dname} 回報 SMART 健康檢查未通過，請儘速備份資料！",
                        allow_external_push,
                    )

    async def _fire_event(self, rule: Dict[str, Any], target_key: str, severity: str, title: str, message: str, allow_push: bool):
        dedup_key = f"{rule['id']}::{target_key}"
        now = time.time()
        cooldown = int(rule.get("cooldown_secs") or 300)
        if (now - self._last_fired.get(dedup_key, 0.0)) < cooldown:
            return
        self._last_fired[dedup_key] = now

        notified = 0
        silenced = self.get_silence_status()["active"]
        if allow_push and not silenced:
            for ch in self.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    try:
                        self.send_via_channel(ch, title, message)
                        notified = 1
                    except Exception as e:
                        logger.warning(f"告警推播失敗 ({ch['name']}): {e}")

        if rule.get("trigger_ha_fan") and rule.get("ha_fan_entity") and self.ha_service is not None:
            try:
                await self.ha_service.toggle_entity(rule["ha_fan_entity"], "turn_on")
            except Exception:
                pass

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO alert_events (ts, severity, device_id, rule_id, title, message, notified, acknowledged)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0)""",
                (now, severity, target_key, rule["id"], title, message, notified),
            )

    def record_custom_event(
        self,
        rule_id: str,
        severity: str,
        title: str,
        message: str,
        node_id: str = "master_pi",
        allow_push: bool = True,
    ):
        """同步記錄系統自訂告警事件（如容災切換、備份演練異常）並依設定推播"""
        now = time.time()
        notified = 0
        try:
            silenced = self.get_silence_status()["active"]
            if allow_push and not silenced:
                for ch in self.list_channels(include_secrets=True):
                    if ch.get("enabled"):
                        try:
                            self.send_via_channel(ch, title, message)
                            notified = 1
                        except Exception as e:
                            logger.warning(f"自訂告警推播失敗 ({ch['name']}): {e}")
        except Exception:
            pass
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO alert_events (ts, severity, device_id, rule_id, title, message, notified, acknowledged)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0)""",
                (now, severity, node_id, rule_id, title, message, notified),
            )
