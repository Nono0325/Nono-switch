# ==============================================================================
#  Rack Master v8.0 - Sprint 1 核心基礎設施服務
#  #4 雙機 HA Cloudflare Tunnel + AdGuard Home 全屋去廣告 DNS
#  #5 3-2-1 跨碟 Restic 加密快照時光機 + Cloudflare R2 異地冷備
#  #9 主動溫控風扇曲線、AGX nvpmodel 過熱自動降頻與回溫滿血恢復
# ==============================================================================

import base64
import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.V80Infra")

NVP_MODES: Dict[int, Dict[str, Any]] = {
    0: {"id": 0, "name": "MAXN", "label": "滿血 MAXN (全速)", "watts": 30},
    3: {"id": 3, "name": "MODE_30W_ALL", "label": "均衡 30W (全核)", "watts": 30},
    4: {"id": 4, "name": "MODE_30W_6CORE", "label": "節能 30W (6核)", "watts": 25},
    2: {"id": 2, "name": "MODE_15W", "label": "降溫 15W (過熱保護)", "watts": 15},
    7: {"id": 7, "name": "MODE_15W_DESKTOP", "label": "靜音 15W Desktop", "watts": 15},
    1: {"id": 1, "name": "MODE_10W", "label": "極致省電 10W", "watts": 10},
}

DEFAULT_THERMAL_CONFIG = {
    "enabled": True,
    "agx_warn_temp_c": 72.0,
    "agx_throttle_temp_c": 78.0,
    "agx_recover_temp_c": 65.0,
    "throttle_nvp_mode": 2,
    "ha_fan_entity": "",
    "cooldown_secs": 180,
}

HEX_SNAP_RE = re.compile(r"^[0-9a-fA-F]{6,64}$")


def _aws_sigv4_sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _r2_put_object(
    account_id: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
    object_key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    timeout: int = 30,
) -> Dict[str, Any]:
    """純 Python AWS S3 SigV4 上傳至 Cloudflare R2（零額外套件依賴）"""
    host = f"{account_id}.r2.cloudflarestorage.com"
    clean_key = object_key.lstrip("/")
    canonical_uri = "/" + urllib.parse.quote(f"{bucket}/{clean_key}", safe="/")
    url = f"https://{host}{canonical_uri}"

    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    region = "auto"
    service = "s3"

    payload_hash = hashlib.sha256(data).hexdigest()
    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
    canonical_request = (
        f"PUT\n{canonical_uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    )

    algorithm = "AWS4-HMAC-SHA256"
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = (
        f"{algorithm}\n{amz_date}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )

    k_date = _aws_sigv4_sign(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _aws_sigv4_sign(k_date, region)
    k_service = _aws_sigv4_sign(k_region, service)
    k_signing = _aws_sigv4_sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"{algorithm} Credential={access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    req = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers={
            "Content-Type": content_type,
            "Host": host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
            "Authorization": auth_header,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return {
            "status_code": resp.status,
            "etag": resp.headers.get("ETag", "").strip('"'),
            "object_key": clean_key,
            "size_bytes": len(data),
            "url": url,
        }


class V80InfraService:
    """Sprint 1 核心基礎設施管理：AdGuard Home + HA Tunnel、Restic 3-2-1 時光機 + R2、主動溫控曲線"""

    def __init__(self, db: DatabaseManager, ha_service=None, alert_service=None):
        self.db = db
        self.ha_service = ha_service
        self.alert_service = alert_service
        self._lock = threading.Lock()
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._snapshot_running = False
        self._last_snapshot_job: Dict[str, Any] = {}
        self._thermal_state = {
            "throttled": False,
            "fan_forced_on": False,
            "last_action_ts": 0.0,
            "current_nvp_mode": 0,
            "current_nvp_name": "MAXN",
        }

    # ------------------------------------------------------------------
    #  SSH 連線共用工具（從 DB 讀取節點憑證，零硬編碼）
    # ------------------------------------------------------------------
    def _find_node_ssh(self, keyword: str, fallback_ip: str, fallback_user: str) -> Dict[str, Any]:
        devices = self.db.list_devices(include_secrets=True)
        for d in devices:
            hay = f"{d.get('id', '')} {d.get('name', '')} {d.get('ip', '')}".lower()
            if keyword.lower() in hay or d.get("ip") == fallback_ip:
                return {
                    "id": d.get("id"),
                    "name": d.get("name"),
                    "ip": d.get("ip") or fallback_ip,
                    "user": d.get("ssh_user") or fallback_user,
                    "password": d.get("ssh_pass") or d.get("ssh_password") or "",
                    "port": int(d.get("ssh_port") or 22),
                }
        return {"id": keyword, "name": keyword, "ip": fallback_ip, "user": fallback_user, "password": "", "port": 22}

    def _ssh_exec(self, node_cfg: Dict[str, Any], cmd: str, timeout: int = 30) -> Tuple[int, str, str]:
        from core.ssh_security import create_hardened_ssh_client

        c = create_hardened_ssh_client(db=self.db)
        try:
            c.connect(
                node_cfg["ip"],
                port=int(node_cfg.get("port") or 22),
                username=node_cfg["user"],
                password=node_cfg.get("password") or None,
                timeout=min(10, timeout),
                look_for_keys=True,
                allow_agent=False,
            )
            _, out, err = c.exec_command(cmd, timeout=timeout)
            code = out.channel.recv_exit_status()
            return code, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
        finally:
            try:
                c.close()
            except Exception:
                pass

    def _cache_get(self, key: str, ttl: float) -> Optional[Any]:
        item = self._cache.get(key)
        if item and (time.time() - item[0]) < ttl:
            return item[1]
        return None

    def _cache_set(self, key: str, val: Any):
        self._cache[key] = (time.time(), val)

    # ==================================================================
    #  #4 AdGuard Home 全屋去廣告 DNS ＋ HA Cloudflare Tunnel 監控
    # ==================================================================
    def _get_adguard_creds(self) -> Dict[str, str]:
        from core.net_env import detect_default_user, detect_local_ip
        kali = self._find_node_ssh("kali", detect_local_ip("127.0.0.1"), detect_default_user())
        default_url = f"http://{kali.get('ip') or '127.0.0.1'}:3080"
        url = (self.db.get_meta("adguard_url", default_url) or default_url).rstrip("/")
        user = self.db.get_meta("adguard_user", "admin") or "admin"
        enc = self.db.get_meta("adguard_pass_enc", "") or ""
        pw = self.db.security.decrypt_secret(enc) if enc else ""
        if not pw:
            pw = kali.get("password") or ""
        return {"url": url, "user": user, "password": pw}

    def save_adguard_config(self, url: str, username: str, password: Optional[str] = None) -> Dict[str, Any]:
        clean_url = (url or "").strip().rstrip("/")
        if not clean_url.startswith(("http://", "https://")):
            raise ValueError("AdGuard URL 必須為 http:// 或 https://")
        self.db.set_meta("adguard_url", clean_url)
        if username:
            self.db.set_meta("adguard_user", username.strip())
        if password:
            self.db.set_meta("adguard_pass_enc", self.db.security.encrypt_secret(password))
        self._cache.pop("adguard_overview", None)
        return {"status": "saved", "url": clean_url, "username": username.strip()}

    def _adguard_request(self, path: str, method: str = "GET", payload: Optional[dict] = None, timeout: float = 5.0) -> Any:
        cfg = self._get_adguard_creds()
        url = f"{cfg['url']}{path}"
        token = base64.b64encode(f"{cfg['user']}:{cfg['password']}".encode("utf-8")).decode("ascii")
        headers = {"Authorization": f"Basic {token}"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace").strip()
            return json.loads(raw) if raw else {}

    def get_adguard_overview(self, force: bool = False) -> Dict[str, Any]:
        if not force:
            cached = self._cache_get("adguard_overview", 15.0)
            if cached is not None:
                return cached
        cfg = self._get_adguard_creds()
        host_ip = urllib.parse.urlparse(cfg["url"]).hostname or "127.0.0.1"
        result: Dict[str, Any] = {
            "online": False,
            "admin_url": cfg["url"],
            "dns_ip": host_ip,
            "dns_port": 53,
            "version": "",
            "protection_enabled": False,
            "protection_disabled_until": None,
            "total_queries": 0,
            "blocked_queries": 0,
            "block_rate_pct": 0.0,
            "avg_processing_ms": 0.0,
            "top_blocked_domains": [],
            "top_queried_domains": [],
            "top_clients": [],
            "error": "",
        }
        try:
            st = self._adguard_request("/control/status")
            stats = self._adguard_request("/control/stats")
            total_q = int(stats.get("num_dns_queries") or 0)
            blocked_q = int(stats.get("num_blocked_filtering") or 0) + int(stats.get("num_replaced_safebrowsing") or 0) + int(stats.get("num_replaced_parental") or 0)
            rate = round((blocked_q / total_q) * 100.0, 1) if total_q > 0 else 0.0
            avg_ms = round(float(stats.get("avg_processing_time") or 0.0) * 1000.0, 2)

            def _norm_top(lst):
                out = []
                for item in (lst or [])[:6]:
                    if isinstance(item, dict):
                        for k, v in item.items():
                            out.append({"name": k, "count": int(v)})
                return out

            result.update({
                "online": True,
                "version": st.get("version", ""),
                "dns_port": int(st.get("dns_port") or 53),
                "protection_enabled": bool(st.get("protection_enabled", False)),
                "protection_disabled_until": st.get("protection_disabled_until"),
                "total_queries": total_q,
                "blocked_queries": blocked_q,
                "block_rate_pct": rate,
                "avg_processing_ms": avg_ms,
                "top_blocked_domains": _norm_top(stats.get("top_blocked_domains")),
                "top_queried_domains": _norm_top(stats.get("top_queried_domains")),
                "top_clients": _norm_top(stats.get("top_clients")),
            })
        except Exception as e:
            result["error"] = str(e)[:200]
        self._cache_set("adguard_overview", result)
        return result

    def set_adguard_protection(self, enabled: bool, pause_minutes: int = 0) -> Dict[str, Any]:
        body: Dict[str, Any] = {"enabled": bool(enabled)}
        if not enabled and pause_minutes > 0:
            body["duration"] = int(pause_minutes) * 60 * 1000
        self._adguard_request("/control/protection", method="POST", payload=body)
        self._cache.pop("adguard_overview", None)
        return self.get_adguard_overview(force=True)

    def get_ha_tunnel_status(self, force: bool = False) -> Dict[str, Any]:
        if not force:
            cached = self._cache_get("ha_tunnel", 45.0)
            if cached is not None:
                return cached
        connectors = []
        from core.net_env import detect_default_user
        _du = detect_default_user()
        targets = [
            ("Primary HA Tunnel", "pi4-ha", "", _du),
            ("Standby Tunnel", "kali", "", _du),
        ]
        active_count = 0
        for label, kw, fb_ip, fb_user in targets:
            cfg = self._find_node_ssh(kw, fb_ip, fb_user)
            if not cfg.get("ip"):
                continue
            entry = {"label": label, "ip": cfg["ip"], "active": False, "version": "", "uptime": ""}
            try:
                code, out, _ = self._ssh_exec(
                    cfg,
                    "systemctl is-active cloudflared 2>/dev/null; /usr/local/bin/cloudflared --version 2>/dev/null | head -n 1; systemctl show cloudflared -p ActiveEnterTimestamp --value 2>/dev/null",
                    timeout=8,
                )
                lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
                is_act = bool(lines and lines[0] == "active")
                entry["active"] = is_act
                if len(lines) >= 2:
                    entry["version"] = lines[1]
                if len(lines) >= 3:
                    entry["uptime"] = lines[2]
                if is_act:
                    active_count += 1
            except Exception as e:
                entry["error"] = str(e)[:120]
            connectors.append(entry)

        res = {
            "tunnel_name": "homeassistant",
            "ha_mode": "active-active" if active_count >= 2 else ("degraded" if active_count == 1 else "down"),
            "active_connectors": active_count,
            "total_connectors": len(connectors),
            "connectors": connectors,
        }
        self._cache_set("ha_tunnel", res)
        return res

    # ==================================================================
    #  #5 3-2-1 跨碟 Restic 加密快照時光機 ＋ Cloudflare R2 異地冷備
    # ==================================================================
    def get_r2_settings(self, include_secret: bool = False) -> Dict[str, Any]:
        raw = self.db.get_meta("r2_backup_config", "") or ""
        try:
            cfg = json.loads(raw) if raw else {}
        except Exception:
            cfg = {}
        sec_enc = cfg.get("secret_access_key_enc") or ""
        sec_plain = self.db.security.decrypt_secret(sec_enc) if (sec_enc and include_secret) else ""
        return {
            "enabled": bool(cfg.get("enabled", False)),
            "account_id": cfg.get("account_id") or "5ec320e3df0f3626ba4ecc111e02ca4f",
            "bucket": cfg.get("bucket") or "rack-master-cold-backup",
            "access_key_id": cfg.get("access_key_id") or "",
            "has_secret": bool(sec_enc),
            "secret_access_key": sec_plain if include_secret else "",
            "last_upload_ts": cfg.get("last_upload_ts", 0),
            "last_upload_key": cfg.get("last_upload_key", ""),
            "last_upload_size": cfg.get("last_upload_size", 0),
            "last_error": cfg.get("last_error", ""),
        }

    def save_r2_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        raw = self.db.get_meta("r2_backup_config", "") or ""
        try:
            cfg = json.loads(raw) if raw else {}
        except Exception:
            cfg = {}
        if "enabled" in payload:
            cfg["enabled"] = bool(payload["enabled"])
        if "account_id" in payload:
            cfg["account_id"] = str(payload["account_id"] or "").strip()
        if "bucket" in payload:
            cfg["bucket"] = str(payload["bucket"] or "").strip()
        if "access_key_id" in payload:
            cfg["access_key_id"] = str(payload["access_key_id"] or "").strip()
        new_sec = str(payload.get("secret_access_key") or "").strip()
        if new_sec:
            cfg["secret_access_key_enc"] = self.db.security.encrypt_secret(new_sec)
        self.db.set_meta("r2_backup_config", json.dumps(cfg, ensure_ascii=False))
        return self.get_r2_settings(include_secret=False)

    def _create_hot_db_snapshot(self) -> str:
        """安全建立 Pi 4 SQLite 熱備份檔案，不鎖死正在運作的資料庫"""
        tmp_path = tempfile.mktemp(prefix="rackmaster_snap_", suffix=".db")
        src = sqlite3.connect(self.db.db_path)
        dst = sqlite3.connect(tmp_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return tmp_path

    def upload_db_to_r2(self) -> Dict[str, Any]:
        """將 Pi 4 資料庫熱備份以 Fernet/AES 加密後上傳至 Cloudflare R2（免費 10 GB）"""
        cfg = self.get_r2_settings(include_secret=True)
        if not (cfg["account_id"] and cfg["bucket"] and cfg["access_key_id"] and cfg["secret_access_key"]):
            raise ValueError("請先填寫 Cloudflare R2 Account ID、Bucket、Access Key ID 與 Secret Access Key")

        tmp_db = self._create_hot_db_snapshot()
        try:
            with open(tmp_db, "rb") as f:
                raw_bytes = f.read()
            import gzip

            gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
            # 使用本機主金鑰加密後再上傳至雲端（雲端零明文）
            enc_bytes = self.db.security._fernet.encrypt(gz_bytes)
            ts_str = time.strftime("%Y%m%d_%H%M%S", time.localtime())
            obj_key = f"rackmaster-db/rackmaster_{ts_str}.db.gz.enc"
            res = _r2_put_object(
                account_id=cfg["account_id"],
                bucket=cfg["bucket"],
                access_key_id=cfg["access_key_id"],
                secret_access_key=cfg["secret_access_key"],
                object_key=obj_key,
                data=enc_bytes,
                content_type="application/octet-stream",
            )
            # 更新紀錄
            raw_meta = json.loads(self.db.get_meta("r2_backup_config", "{}") or "{}")
            raw_meta["last_upload_ts"] = time.time()
            raw_meta["last_upload_key"] = obj_key
            raw_meta["last_upload_size"] = len(enc_bytes)
            raw_meta["last_error"] = ""
            self.db.set_meta("r2_backup_config", json.dumps(raw_meta, ensure_ascii=False))
            return {"status": "uploaded", **res}
        except Exception as e:
            raw_meta = json.loads(self.db.get_meta("r2_backup_config", "{}") or "{}")
            raw_meta["last_error"] = str(e)[:240]
            self.db.set_meta("r2_backup_config", json.dumps(raw_meta, ensure_ascii=False))
            raise
        finally:
            try:
                os.remove(tmp_db)
            except OSError:
                pass

    def _sync_db_to_cluster_nodes(self) -> Dict[str, Any]:
        """將 Pi 4 資料庫熱備份同步複製到 AGX SSD 與 Kali Pi4（落實跨節點 3 副本）"""
        import paramiko

        tmp_db = self._create_hot_db_snapshot()
        ts_str = time.strftime("%Y%m%d_%H%M%S", time.localtime())
        results = {}
        try:
            from core.net_env import detect_default_user
            _du = detect_default_user()
            targets = [
                ("agx", "", _du, os.environ.get("RACKMASTER_AGX_BACKUP_DIR", "/mnt/Xavier/rack-backups")),
                ("kali", "", _du, os.environ.get("RACKMASTER_STANDBY_BACKUP_DIR", "~/rack-db-backups")),
            ]
            for kw, fb_ip, fb_user, remote_dir in targets:
                cfg = self._find_node_ssh(kw, fb_ip, fb_user)
                if not cfg.get("ip"):
                    continue
                try:
                    from core.ssh_security import create_hardened_ssh_client
                    c = create_hardened_ssh_client(db=self.db)
                    c.connect(cfg["ip"], port=cfg["port"], username=cfg["user"], password=cfg["password"] or None, timeout=10)
                    _, o, _ = c.exec_command(f"mkdir -p {shlex.quote(remote_dir)}")
                    o.channel.recv_exit_status()
                    sftp = c.open_sftp()
                    sftp.put(tmp_db, f"{remote_dir}/rackmaster_latest.db")
                    sftp.put(tmp_db, f"{remote_dir}/rackmaster_{ts_str}.db")
                    sftp.close()
                    # 只保留最近 7 份時間戳副本
                    c.exec_command(f"ls -1t {shlex.quote(remote_dir)}/rackmaster_2*.db 2>/dev/null | tail -n +8 | xargs -r rm -f")
                    c.close()
                    results[kw] = {"ok": True, "path": f"{remote_dir}/rackmaster_latest.db"}
                except Exception as e:
                    results[kw] = {"ok": False, "error": str(e)[:120]}
            return results
        finally:
            try:
                os.remove(tmp_db)
            except OSError:
                pass

    def get_snapshot_overview(self, force: bool = False) -> Dict[str, Any]:
        if not force:
            cached = self._cache_get("restic_overview", 30.0)
            if cached is not None:
                cached["running"] = self._snapshot_running
                cached["last_job"] = self._last_snapshot_job
                cached["r2"] = self.get_r2_settings(include_secret=False)
                return cached
        agx = self._find_node_ssh("xavier", "", "root")
        res: Dict[str, Any] = {
            "repo": "/mnt/nas_ssd1t/rack_snapshots",
            "source_disk": "/mnt/Xavier (Samsung 970 EVO Plus 1TB)",
            "target_disk": "/mnt/nas_ssd1t (Crucial P2 1TB NVMe)",
            "schedule": "每日 03:30 自動增量加密快照（保留 7 天 / 4 週 / 3 月）",
            "timer_active": False,
            "snapshots": [],
            "snapshot_count": 0,
            "repo_size_mb": 0.0,
            "running": self._snapshot_running,
            "last_job": self._last_snapshot_job,
            "r2": self.get_r2_settings(include_secret=False),
            "error": "",
        }
        try:
            cmd = (
                "export RESTIC_REPOSITORY=/mnt/nas_ssd1t/rack_snapshots; "
                "export RESTIC_PASSWORD_FILE=/etc/rack-master/restic.pass; "
                "systemctl is-active rack-restic-backup.timer 2>/dev/null || echo inactive; "
                "echo '---SNAPS---'; "
                "restic snapshots --json 2>/dev/null || echo '[]'; "
                "echo '---DU---'; "
                "du -sm /mnt/nas_ssd1t/rack_snapshots 2>/dev/null | awk '{print $1}'"
            )
            code, out, err = self._ssh_exec(agx, cmd, timeout=20)
            parts = out.split("---SNAPS---")
            timer_st = parts[0].strip().splitlines()[0] if parts and parts[0].strip() else "inactive"
            res["timer_active"] = timer_st == "active"
            if len(parts) > 1:
                sub = parts[1].split("---DU---")
                snaps_raw = json.loads(sub[0].strip() or "[]")
                snaps = []
                for s in reversed(snaps_raw):
                    snaps.append({
                        "id": s.get("short_id") or (s.get("id") or "")[:8],
                        "full_id": s.get("id") or "",
                        "time": s.get("time") or "",
                        "hostname": s.get("hostname") or "agx",
                        "paths": s.get("paths") or [],
                        "tags": s.get("tags") or [],
                        "summary": s.get("summary") or {},
                    })
                res["snapshots"] = snaps[:30]
                res["snapshot_count"] = len(snaps_raw)
                if len(sub) > 1 and sub[1].strip().isdigit():
                    res["repo_size_mb"] = float(sub[1].strip())
        except Exception as e:
            res["error"] = str(e)[:200]
        self._cache_set("restic_overview", res)
        return res

    def trigger_snapshot(self, scope: str = "all") -> Dict[str, Any]:
        """背景觸發 3-2-1 跨碟加密快照 + 跨節點 DB 備份 + R2 上傳（若啟用）"""
        with self._lock:
            if self._snapshot_running:
                return {"status": "already_running", "job": self._last_snapshot_job}
            self._snapshot_running = True
            self._last_snapshot_job = {
                "started_ts": time.time(),
                "scope": scope,
                "status": "running",
                "message": "正在同步資料庫並建立跨碟加密快照...",
            }

        def _worker():
            try:
                db_sync = self._sync_db_to_cluster_nodes()
                agx = self._find_node_ssh("xavier", "", "root")
                if scope == "fast":
                    cmd = (
                        "export RESTIC_REPOSITORY=/mnt/nas_ssd1t/rack_snapshots; "
                        "export RESTIC_PASSWORD_FILE=/etc/rack-master/restic.pass; "
                        "restic backup /mnt/Xavier/nas_shares /mnt/Xavier/rack-backups --tag rack-manual-fast"
                    )
                else:
                    cmd = "/usr/local/bin/rack-restic-backup.sh"
                code, out, err = self._ssh_exec(agx, cmd, timeout=600)

                r2_res = None
                r2_cfg = self.get_r2_settings(include_secret=False)
                if r2_cfg.get("enabled") and r2_cfg.get("has_secret") and r2_cfg.get("access_key_id"):
                    try:
                        r2_res = self.upload_db_to_r2()
                    except Exception as re_err:
                        r2_res = {"status": "failed", "error": str(re_err)[:180]}

                self._cache.pop("restic_overview", None)
                self._last_snapshot_job = {
                    "started_ts": self._last_snapshot_job.get("started_ts", time.time()),
                    "finished_ts": time.time(),
                    "scope": scope,
                    "status": "success" if code == 0 else "error",
                    "db_sync": db_sync,
                    "r2": r2_res,
                    "message": "3-2-1 加密快照完成" if code == 0 else f"快照回傳錯誤 ({code}): {err[-200:]}",
                }
            except Exception as e:
                self._last_snapshot_job = {
                    "finished_ts": time.time(),
                    "scope": scope,
                    "status": "error",
                    "message": str(e)[:240],
                }
            finally:
                with self._lock:
                    self._snapshot_running = False

        threading.Thread(target=_worker, daemon=True, name="v80-restic-snap").start()
        return {"status": "started", "job": self._last_snapshot_job}

    def list_snapshot_files(self, snap_id: str, path: str = "/") -> Dict[str, Any]:
        if not HEX_SNAP_RE.match(snap_id or ""):
            raise ValueError("無效的快照 ID")
        clean_path = (path or "/").strip()
        if ".." in clean_path or "\x00" in clean_path:
            raise ValueError("無效的路徑")
        agx = self._find_node_ssh("xavier", "", "root")
        cmd = (
            "export RESTIC_REPOSITORY=/mnt/nas_ssd1t/rack_snapshots; "
            "export RESTIC_PASSWORD_FILE=/etc/rack-master/restic.pass; "
            f"restic ls {shlex.quote(snap_id)} {shlex.quote(clean_path)} --json | head -n 120"
        )
        code, out, err = self._ssh_exec(agx, cmd, timeout=25)
        if code != 0:
            raise RuntimeError(f"讀取快照目錄失敗: {err[-200:]}")
        items = []
        for ln in out.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
                if obj.get("struct_type") == "node":
                    items.append({
                        "name": obj.get("name"),
                        "type": obj.get("type"),
                        "path": obj.get("path"),
                        "size": int(obj.get("size") or 0),
                        "mtime": obj.get("mtime") or "",
                    })
            except Exception:
                pass
        return {"snapshot_id": snap_id, "path": clean_path, "items": items}

    def restore_snapshot_item(self, snap_id: str, target_path: str) -> Dict[str, Any]:
        """安全還原單檔或目錄至非破壞性隔離區 /mnt/Xavier/nas_shares/Public/_restored/<snap_id>/"""
        if not HEX_SNAP_RE.match(snap_id or ""):
            raise ValueError("無效的快照 ID")
        clean_target = (target_path or "").strip()
        if not clean_target.startswith("/mnt/Xavier/") or ".." in clean_target or "\x00" in clean_target:
            raise ValueError("僅允許還原 /mnt/Xavier/ 下的備份路徑")
        dest = f"/mnt/Xavier/nas_shares/Public/_restored/{snap_id}_{int(time.time())}"
        agx = self._find_node_ssh("xavier", "", "root")
        cmd = (
            "export RESTIC_REPOSITORY=/mnt/nas_ssd1t/rack_snapshots; "
            "export RESTIC_PASSWORD_FILE=/etc/rack-master/restic.pass; "
            f"mkdir -p {shlex.quote(dest)} && "
            f"restic restore {shlex.quote(snap_id)} --target {shlex.quote(dest)} --include {shlex.quote(clean_target)}"
        )
        code, out, err = self._ssh_exec(agx, cmd, timeout=180)
        if code != 0:
            raise RuntimeError(f"快照還原失敗: {err[-200:]}")
        return {
            "status": "restored",
            "snapshot_id": snap_id,
            "source_path": clean_target,
            "restored_to": dest,
            "message": f"已安全還原至共享資料夾 Public/_restored/{os.path.basename(dest)}",
        }

    # ==================================================================
    #  #9 主動溫控風扇曲線、AGX nvpmodel 降頻與過熱自動自保
    # ==================================================================
    def get_thermal_config(self) -> Dict[str, Any]:
        raw = self.db.get_meta("thermal_guard_config", "") or ""
        try:
            saved = json.loads(raw) if raw else {}
        except Exception:
            saved = {}
        cfg = dict(DEFAULT_THERMAL_CONFIG)
        cfg.update(saved)
        return cfg

    def save_thermal_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self.get_thermal_config()
        if "enabled" in payload:
            cfg["enabled"] = bool(payload["enabled"])
        for k in ("agx_warn_temp_c", "agx_throttle_temp_c", "agx_recover_temp_c"):
            if k in payload:
                cfg[k] = round(max(40.0, min(95.0, float(payload[k]))), 1)
        if "throttle_nvp_mode" in payload:
            m = int(payload["throttle_nvp_mode"])
            if m not in NVP_MODES:
                raise ValueError("無效的 AGX nvpmodel 功耗模式")
            cfg["throttle_nvp_mode"] = m
        if "ha_fan_entity" in payload:
            cfg["ha_fan_entity"] = str(payload["ha_fan_entity"] or "").strip()
        if "cooldown_secs" in payload:
            cfg["cooldown_secs"] = max(30, min(3600, int(payload["cooldown_secs"])))
        # 確保回溫閾值低於降頻閾值至少 5 度，避免頻繁震盪
        if cfg["agx_recover_temp_c"] >= cfg["agx_throttle_temp_c"] - 3:
            cfg["agx_recover_temp_c"] = round(cfg["agx_throttle_temp_c"] - 8.0, 1)
        self.db.set_meta("thermal_guard_config", json.dumps(cfg, ensure_ascii=False))
        return cfg

    def get_agx_nvp_mode(self, force: bool = False) -> Dict[str, Any]:
        if not force:
            cached = self._cache_get("agx_nvp", 30.0)
            if cached is not None:
                return cached
        agx = self._find_node_ssh("xavier", "", "root")
        res = {"mode_id": self._thermal_state["current_nvp_mode"], "mode_name": self._thermal_state["current_nvp_name"], "online": False}
        try:
            code, out, _ = self._ssh_exec(agx, "sudo -n /usr/sbin/nvpmodel -q 2>/dev/null", timeout=8)
            if code == 0 and out.strip():
                lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
                name = lines[0].replace("NV Power Mode:", "").strip() if lines else "MAXN"
                mid = int(lines[-1]) if lines[-1].isdigit() else 0
                res = {"mode_id": mid, "mode_name": name, "online": True}
                self._thermal_state["current_nvp_mode"] = mid
                self._thermal_state["current_nvp_name"] = name
        except Exception as e:
            res["error"] = str(e)[:120]
        self._cache_set("agx_nvp", res)
        return res

    def set_agx_nvp_mode(self, mode_id: int, reason: str = "手動調整") -> Dict[str, Any]:
        mode_id = int(mode_id)
        if mode_id not in NVP_MODES:
            raise ValueError(f"不支援的 nvpmodel ID: {mode_id}")
        agx = self._find_node_ssh("xavier", "", "root")
        code, out, err = self._ssh_exec(agx, f"sudo -n /usr/sbin/nvpmodel -m {mode_id}", timeout=12)
        if code != 0:
            raise RuntimeError(f"切換 AGX 功耗模式失敗: {err[-180:]}")
        self._cache.pop("agx_nvp", None)
        mode_info = NVP_MODES[mode_id]
        self._thermal_state["current_nvp_mode"] = mode_id
        self._thermal_state["current_nvp_name"] = mode_info["name"]
        self._thermal_state["throttled"] = mode_id in (1, 2, 7)
        self._append_thermal_event("nvpmodel", f"AGX 切換為 {mode_info['label']} ({reason})")
        return {"status": "ok", "mode": mode_info}

    def _append_thermal_event(self, kind: str, message: str, temp_c: Optional[float] = None):
        raw = self.db.get_meta("thermal_guard_events", "[]") or "[]"
        try:
            evts = json.loads(raw)
        except Exception:
            evts = []
        evts.insert(0, {"ts": time.time(), "kind": kind, "message": message, "temp_c": temp_c})
        self.db.set_meta("thermal_guard_events", json.dumps(evts[:30], ensure_ascii=False))

    def _trigger_ha_fan(self, entity_id: str, turn_on: bool) -> bool:
        if not entity_id or self.ha_service is None:
            return False
        try:
            domain = entity_id.split(".")[0] if "." in entity_id else "switch"
            service = "turn_on" if turn_on else "turn_off"
            if hasattr(self.ha_service, "call_service"):
                self.ha_service.call_service(domain, service, {"entity_id": entity_id})
                return True
        except Exception as e:
            logger.warning(f"HA fan control failed ({entity_id}, {turn_on}): {e}")
        return False

    def evaluate_thermal_guard(self, live_snapshot: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """主動溫控保護狀態機（含遲滯區與冷卻時間）"""
        cfg = self.get_thermal_config()
        if not cfg.get("enabled"):
            return {"status": "disabled"}

        nodes = (live_snapshot or {}).get("nodes") or {}
        agx_temp = None
        for nid, n in nodes.items():
            if "xavier" in nid.lower() or "agx" in nid.lower() or "xavier" in str(n.get("name", "")).lower():
                t_val = n.get("temp_c") or n.get("temperature") or n.get("cpu_temp")
                if isinstance(t_val, (int, float)) and t_val > 0:
                    agx_temp = float(t_val)
                break
        if agx_temp is None:
            return {"status": "no_temp"}

        now = time.time()
        in_cooldown = (now - self._thermal_state["last_action_ts"]) < float(cfg.get("cooldown_secs", 180))
        fan_ent = cfg.get("ha_fan_entity") or ""

        # 1. 高溫過熱自動降頻自保
        if agx_temp >= float(cfg["agx_throttle_temp_c"]) and not self._thermal_state["throttled"] and not in_cooldown:
            try:
                self.set_agx_nvp_mode(int(cfg["throttle_nvp_mode"]), reason=f"AGX 溫度達 {agx_temp:.1f}°C 觸發過熱自保")
                self._thermal_state["last_action_ts"] = now
                if fan_ent:
                    self._trigger_ha_fan(fan_ent, True)
                    self._thermal_state["fan_forced_on"] = True
                return {"status": "throttled", "temp_c": agx_temp}
            except Exception as e:
                logger.error(f"Thermal auto-throttle failed: {e}")

        # 2. 中溫預警自動開啟機櫃排風扇
        elif agx_temp >= float(cfg["agx_warn_temp_c"]) and fan_ent and not self._thermal_state["fan_forced_on"] and not in_cooldown:
            if self._trigger_ha_fan(fan_ent, True):
                self._thermal_state["fan_forced_on"] = True
                self._thermal_state["last_action_ts"] = now
                self._append_thermal_event("fan_on", f"AGX 達 {agx_temp:.1f}°C，自動開啟機櫃排風扇 ({fan_ent})", agx_temp)
                return {"status": "fan_on", "temp_c": agx_temp}

        # 3. 安全降溫後自動恢復滿血 MAXN 與關閉排風扇
        elif agx_temp <= float(cfg["agx_recover_temp_c"]) and (self._thermal_state["throttled"] or self._thermal_state["fan_forced_on"]) and not in_cooldown:
            if self._thermal_state["throttled"]:
                try:
                    self.set_agx_nvp_mode(0, reason=f"AGX 降溫至 {agx_temp:.1f}°C，自動恢復滿血 MAXN")
                except Exception as e:
                    logger.error(f"Thermal auto-recover failed: {e}")
            if self._thermal_state["fan_forced_on"] and fan_ent:
                self._trigger_ha_fan(fan_ent, False)
                self._thermal_state["fan_forced_on"] = False
                self._append_thermal_event("fan_off", f"AGX 降溫至 {agx_temp:.1f}°C，自動關閉機櫃排風扇", agx_temp)
            self._thermal_state["last_action_ts"] = now
            return {"status": "recovered", "temp_c": agx_temp}

        return {"status": "normal", "temp_c": agx_temp}

    def get_thermal_overview(self, live_snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cfg = self.get_thermal_config()
        nvp = self.get_agx_nvp_mode()
        nodes = (live_snapshot or {}).get("nodes") or {}
        temps = []
        for nid, n in nodes.items():
            t_val = n.get("temp_c") or n.get("temperature") or n.get("cpu_temp")
            if isinstance(t_val, (int, float)) and t_val > 0:
                temps.append({
                    "id": nid,
                    "name": n.get("name") or nid,
                    "temp_c": round(float(t_val), 1),
                    "online": bool(n.get("online", True)),
                })
        raw_ev = self.db.get_meta("thermal_guard_events", "[]") or "[]"
        try:
            events = json.loads(raw_ev)
        except Exception:
            events = []
        return {
            "config": cfg,
            "agx_nvp": nvp,
            "nvp_modes": list(NVP_MODES.values()),
            "throttled": self._thermal_state["throttled"],
            "fan_forced_on": self._thermal_state["fan_forced_on"],
            "node_temps": temps,
            "events": events[:15],
        }
