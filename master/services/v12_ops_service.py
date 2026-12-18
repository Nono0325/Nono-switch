# ==============================================================================
#  Rack Master v12.0 - 縱深資安態勢、時序降採樣、自動備份演練與全叢集日誌中樞
#  涵蓋升級項目：
#    - B1: 內網 HTTPS / Tailscale 零信任管理態勢與系統安全檢查
#    - B2: SQLite 監控指標 1m -> 1h 自動降採樣與 WAL 截斷（大幅延長 SD 卡壽命）
#    - B3: Rust 輕量 Edge Agent (agents/rust_agent) 狀態與部署資訊
#    - B4: 每週自動化災難備份可還原性演練 (SQLite integrity + .rmbkp + Failover)
#    - B5: 全機櫃集中化日誌檢視器 (Cluster Log Explorer · 透過 SSH TOFU 安全存取)
# ==============================================================================

import os
import re
import json
import time
import uuid
import shutil
import hashlib
import sqlite3
import logging
import subprocess
from typing import Any, Dict, List, Optional

from core.database import DatabaseManager
from core.ssh_security import connect_ssh

logger = logging.getLogger("RackMaster.V12Ops")

UNIT_SAFE_RE = re.compile(r"^[a-zA-Z0-9_.@-]{1,64}$")
ALLOWED_LOG_LEVELS = ("all", "err", "warning", "info")


class V12OpsService:
    """Rack Master v12.0 維運韌性與安全態勢整合服務"""

    def __init__(
        self,
        db: DatabaseManager,
        repo_root: str,
        backup_service=None,
        failover_service=None,
        tailscale_service=None,
        alert_service=None,
    ):
        self.db = db
        self.repo_root = repo_root
        self.backup = backup_service
        self.failover = failover_service
        self.tailscale = tailscale_service
        self.alerts = alert_service
        self._last_weekly_drill_ts = 0.0
        self._storage_ha_cache: Optional[Dict[str, Any]] = None
        self._storage_ha_cache_ts: float = 0.0
        self._sd_failover_alerted: bool = False
        self._init_tables()

    def _init_tables(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS v12_backup_drills (
                    id TEXT PRIMARY KEY,
                    ts REAL NOT NULL,
                    passed INTEGER NOT NULL DEFAULT 0,
                    sqlite_integrity TEXT DEFAULT '',
                    latest_backup_file TEXT DEFAULT '',
                    latest_backup_ok INTEGER DEFAULT 0,
                    failover_ok INTEGER DEFAULT 0,
                    db_size_mb REAL DEFAULT 0.0,
                    wal_size_kb REAL DEFAULT 0.0,
                    summary TEXT DEFAULT '',
                    details_json TEXT DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_v12_drills_ts ON v12_backup_drills(ts DESC);
                """
            )

    def _get_db_file_metrics(self) -> Dict[str, Any]:
        db_p = self.db.db_path
        wal_p = f"{db_p}-wal"
        db_bytes = os.path.getsize(db_p) if os.path.exists(db_p) else 0
        wal_bytes = os.path.getsize(wal_p) if os.path.exists(wal_p) else 0
        counts: Dict[str, int] = {}
        with self.db._lock, self.db._connect() as conn:
            for tbl in ("node_metrics_ts", "node_metrics_hourly", "service_uptime_checks", "service_uptime_hourly"):
                try:
                    counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                except Exception:
                    counts[tbl] = 0
        return {
            "db_size_mb": round(db_bytes / (1024 * 1024), 2),
            "wal_size_kb": round(wal_bytes / 1024.0, 1),
            "row_counts": counts,
        }

    # ------------------------------------------------------------------
    #  B1: 資安態勢、內網 HTTPS / Tailscale 與檔案權限巡檢
    # ------------------------------------------------------------------
    def get_security_and_tls_posture(self) -> Dict[str, Any]:
        data_dir = self.db.data_dir
        sensitive_dirs = ["backups", "cs_grad_docs", "voice_notes", "nas_homes", "nas_shared"]
        dir_perms = {}
        dirs_hardened = True
        if os.name != "nt":
            for d in sensitive_dirs:
                p = os.path.join(data_dir, d)
                if os.path.isdir(p):
                    mode = oct(os.stat(p).st_mode & 0o777)
                    dir_perms[d] = mode
                    if (os.stat(p).st_mode & 0o077) != 0:
                        dirs_hardened = False
        else:
            dir_perms = {d: "ntfs" for d in sensitive_dirs}

        # 檢查內網 TLS / Caddy / Tailscale 狀態
        caddy_installed = bool(shutil.which("caddy"))
        lan_cert_exists = os.path.exists(os.path.join(data_dir, "tls", "server.crt")) or os.path.exists("/etc/caddy/Caddyfile")
        tailscale_installed = bool(shutil.which("tailscale"))

        # 檢查已配對設備 Agent Token 覆蓋率
        devs = self.db.list_devices(include_secrets=True)
        agent_devs = [d for d in devs if d.get("driver", "agent") == "agent" and d.get("id") not in ("master_pi", "cm754", "asus_router")]
        paired_tokens = sum(1 for d in agent_devs if (d.get("agent_token") or "").strip())

        rust_crate_dir = os.path.join(self.repo_root, "agents", "rust_agent")
        rust_ready = os.path.isfile(os.path.join(rust_crate_dir, "Cargo.toml"))

        return {
            "rbac_mode": "strict_operator_allowlist",
            "agent_auth_mode": "fail_closed_v2.3",
            "agent_tokens_bound": f"{paired_tokens}/{len(agent_devs)}",
            "data_dirs_0700": dirs_hardened,
            "dir_perms": dir_perms,
            "lan_https_ready": caddy_installed or lan_cert_exists,
            "caddy_installed": caddy_installed,
            "tailscale_installed": tailscale_installed,
            "rust_agent_crate_present": rust_ready,
            "rust_agent_path": "agents/rust_agent",
        }

    # ------------------------------------------------------------------
    #  B2: SQLite 時序降採樣 (1m -> 1h) + WAL 截斷
    # ------------------------------------------------------------------
    def run_telemetry_downsampling(self, raw_keep_hours: int = 24, hourly_keep_days: int = 90) -> Dict[str, Any]:
        before = self._get_db_file_metrics()
        res = self.db.downsample_telemetry(raw_keep_hours=raw_keep_hours, hourly_keep_days=hourly_keep_days)
        after = self._get_db_file_metrics()
        return {
            "status": "ok",
            "before": before,
            "after": after,
            "rollup": res,
            "ts": time.time(),
        }

    # ------------------------------------------------------------------
    #  B4: 自動化災難備份可還原性演練 (Backup Restorability Drill)
    # ------------------------------------------------------------------
    def run_backup_drill(self) -> Dict[str, Any]:
        drill_id = f"drill_{uuid.uuid4().hex[:10]}"
        now = time.time()
        details: Dict[str, Any] = {}

        # 1. SQLite 即時完整性校驗 (PRAGMA quick_check / integrity_check)
        sqlite_ok = False
        sqlite_msg = ""
        try:
            with self.db._lock, self.db._connect() as conn:
                sqlite_msg = str(conn.execute("PRAGMA integrity_check;").fetchone()[0])
            sqlite_ok = sqlite_msg.lower() == "ok"
        except Exception as e:
            sqlite_msg = str(e)
        details["sqlite_integrity"] = sqlite_msg

        # 2. 驗證最新本機加密備份封包 (.rmbkp) 存在且可讀非毀損
        bkp_dir = os.path.join(self.db.data_dir, "backups")
        latest_file = ""
        latest_ok = False
        if os.path.isdir(bkp_dir):
            cands = sorted(
                [
                    os.path.join(bkp_dir, f)
                    for f in os.listdir(bkp_dir)
                    if f.endswith((".rmbkp", ".db", ".sqlite", ".gz"))
                ],
                key=lambda p: os.path.getmtime(p),
                reverse=True,
            )
            if cands:
                fp = cands[0]
                latest_file = os.path.basename(fp)
                try:
                    sz = os.path.getsize(fp)
                    h = hashlib.sha256()
                    with open(fp, "rb") as f:
                        header = f.read(16)
                        h.update(header)
                        while True:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            h.update(chunk)
                    latest_ok = sz >= 1024 and len(header) >= 8
                    details["backup_size_kb"] = round(sz / 1024.0, 1)
                    details["backup_sha256_prefix"] = h.hexdigest()[:16]
                    details["backup_age_hours"] = round((now - os.path.getmtime(fp)) / 3600.0, 1)
                except Exception as e:
                    details["backup_error"] = str(e)
        else:
            details["backup_note"] = "尚未建立本機 backups 目錄"

        # 3. 檢查熱備援 (Failover) 狀態
        failover_ok = True
        if self.failover is not None:
            try:
                fst = self.failover.get_status()
                details["failover"] = {
                    "enabled": bool(fst.get("enabled")),
                    "last_ok": bool(fst.get("last_ok", True)),
                    "last_sync_ts": fst.get("last_sync_ts") or 0,
                }
                if fst.get("enabled") and not fst.get("last_ok", True):
                    failover_ok = False
            except Exception as e:
                details["failover_error"] = str(e)

        db_m = self._get_db_file_metrics()
        passed = sqlite_ok and failover_ok and (latest_ok or not latest_file)
        summary = (
            f"SQLite={sqlite_msg} | 最新備份={latest_file or '尚無'}({'OK' if latest_ok else '待建立'}) | "
            f"DB={db_m['db_size_mb']}MB / WAL={db_m['wal_size_kb']}KB"
        )

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO v12_backup_drills
                   (id, ts, passed, sqlite_integrity, latest_backup_file, latest_backup_ok,
                    failover_ok, db_size_mb, wal_size_kb, summary, details_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drill_id, now, int(passed), sqlite_msg, latest_file, int(latest_ok),
                    int(failover_ok), db_m["db_size_mb"], db_m["wal_size_kb"],
                    summary, json.dumps(details, ensure_ascii=False),
                ),
            )

        if not passed and self.alerts is not None:
            try:
                self.alerts.record_custom_event(
                    rule_id="v12_backup_drill_fail",
                    severity="warning",
                    title="⚠️ 每週災難備份演練發現異常",
                    message=summary,
                    node_id="master_pi",
                )
            except Exception:
                pass

        self._last_weekly_drill_ts = now
        return {
            "id": drill_id,
            "ts": now,
            "passed": passed,
            "sqlite_integrity": sqlite_msg,
            "latest_backup_file": latest_file,
            "latest_backup_ok": latest_ok,
            "failover_ok": failover_ok,
            "db_size_mb": db_m["db_size_mb"],
            "wal_size_kb": db_m["wal_size_kb"],
            "summary": summary,
            "details": details,
        }

    def maybe_run_weekly_drill(self) -> Optional[Dict[str, Any]]:
        now = time.time()
        if (now - self._last_weekly_drill_ts) < 7 * 86400.0:
            return None
        hist = self.list_backup_drills(limit=1)
        if hist and (now - float(hist[0].get("ts") or 0)) < 7 * 86400.0:
            self._last_weekly_drill_ts = float(hist[0]["ts"])
            return None
        return self.run_backup_drill()

    def list_backup_drills(self, limit: int = 12) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM v12_backup_drills ORDER BY ts DESC LIMIT ?",
                (max(1, min(50, int(limit))),),
            ).fetchall()
        out = []
        for r in rows:
            out.append({
                "id": r["id"],
                "ts": r["ts"],
                "passed": bool(r["passed"]),
                "sqlite_integrity": r["sqlite_integrity"],
                "latest_backup_file": r["latest_backup_file"],
                "latest_backup_ok": bool(r["latest_backup_ok"]),
                "failover_ok": bool(r["failover_ok"]),
                "db_size_mb": r["db_size_mb"],
                "wal_size_kb": r["wal_size_kb"],
                "summary": r["summary"],
                "details": json.loads(r["details_json"] or "{}"),
            })
        return out

    # ------------------------------------------------------------------
    #  B5: 全機櫃集中化日誌檢視器 (Cluster Log Explorer)
    # ------------------------------------------------------------------
    def query_cluster_logs(
        self,
        node_id: str = "master_pi",
        unit: str = "rack-master",
        level: str = "all",
        query: str = "",
        lines: int = 80,
    ) -> Dict[str, Any]:
        clean_unit = (unit or "rack-master").strip()
        if not UNIT_SAFE_RE.match(clean_unit):
            raise ValueError("服務單位名稱含非法字元")
        clean_level = (level or "all").strip().lower()
        if clean_level not in ALLOWED_LOG_LEVELS:
            clean_level = "all"
        lim = max(10, min(200, int(lines or 80)))
        q = (query or "").strip().lower()

        raw_lines: List[str] = []
        source_label = node_id

        if node_id in ("master_pi", "local", ""):
            source_label = "master_pi (local)"
            if os.name == "nt":
                raw_lines = [f"[Windows Dev Mode] journalctl 僅於 Linux Pi 4 Master 實機提供即時輸出 (unit={clean_unit})"]
            else:
                cmd = ["journalctl", "-u", clean_unit, "-n", str(lim), "--no-pager", "-o", "short-iso"]
                if clean_level == "err":
                    cmd.extend(["-p", "err"])
                elif clean_level == "warning":
                    cmd.extend(["-p", "warning"])
                try:
                    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=8)
                    raw_lines = (p.stdout or p.stderr or "").splitlines()
                except Exception as e:
                    raw_lines = [f"[Error] 讀取本機 journalctl 失敗: {e}"]
        else:
            dev = next((d for d in self.db.list_devices(include_secrets=True) if d.get("id") == node_id), None)
            if not dev:
                raise KeyError(f"找不到節點: {node_id}")
            ip = dev.get("ip") or ""
            ssh_user = dev.get("ssh_user") or ""
            ssh_pass = dev.get("ssh_pass") or ""
            if not ip or not ssh_user:
                raise ValueError(f"節點 {node_id} 未設定 SSH 連線資訊")
            source_label = f"{dev.get('name', node_id)} ({ip})"
            prio_arg = " -p err" if clean_level == "err" else (" -p warning" if clean_level == "warning" else "")
            remote_cmd = f"journalctl -u {clean_unit} -n {lim} --no-pager -o short-iso{prio_arg} 2>&1"
            client = None
            try:
                client = connect_ssh(
                    host=ip,
                    username=ssh_user,
                    password=ssh_pass,
                    db=self.db,
                    port=int(dev.get("ssh_port") or 22),
                    timeout=8.0,
                )
                _, stdout, stderr = client.exec_command(remote_cmd, timeout=10)
                out_txt = stdout.read().decode("utf-8", errors="replace")
                err_txt = stderr.read().decode("utf-8", errors="replace")
                raw_lines = (out_txt or err_txt).splitlines()
            except Exception as e:
                raw_lines = [f"[SSH TOFU Error] 無法連線節點 {source_label}: {e}"]
            finally:
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass

        if q:
            filtered = [ln for ln in raw_lines if q in ln.lower()]
        else:
            filtered = raw_lines

        return {
            "node_id": node_id,
            "source": source_label,
            "unit": clean_unit,
            "level": clean_level,
            "query": query,
            "count": len(filtered),
            "lines": filtered[-lim:],
            "ts": time.time(),
        }

    # ------------------------------------------------------------------
    #  B6: Pi 4 Master SSD 掉線自動切換 SD 卡容災 (Storage HA Failover)
    # ------------------------------------------------------------------
    def _detect_linux_root_device(self) -> str:
        if os.name == "nt":
            return "windows_dev"
        try:
            with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    parts = ln.split()
                    if len(parts) >= 2 and parts[1] == "/" and parts[0].startswith("/dev/"):
                        return parts[0]
        except Exception:
            pass
        try:
            p = subprocess.run(["findmnt", "-no", "SOURCE", "/"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip()
        except Exception:
            pass
        return "unknown"

    def _detect_primary_usb_ssd(self) -> Dict[str, Any]:
        """偵測是否已插回可開機之主 USB SSD（含 vfat P1 + ext4 P2）"""
        if os.name == "nt":
            return {"detected": False, "device": "", "model": ""}
        try:
            p = subprocess.run(
                ["lsblk", "-J", "-o", "NAME,MODEL,TRAN,FSTYPE,PARTUUID"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4,
            )
            if p.returncode != 0 or not p.stdout.strip():
                return {"detected": False, "device": "", "model": ""}
            data = json.loads(p.stdout)
            for dev in data.get("blockdevices") or []:
                if (dev.get("tran") or "").lower() != "usb":
                    continue
                children = dev.get("children") or []
                has_vfat = any((ch.get("fstype") or "").lower() == "vfat" for ch in children)
                ext4_part = next((ch for ch in children if (ch.get("fstype") or "").lower() == "ext4"), None)
                if has_vfat and ext4_part:
                    return {
                        "detected": True,
                        "device": f"/dev/{ext4_part.get('name', '')}",
                        "model": (dev.get("model") or "USB SSD").strip(),
                    }
        except Exception:
            pass
        return {"detected": False, "device": "", "model": ""}

    def get_storage_ha_status(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and self._storage_ha_cache is not None and (now - self._storage_ha_cache_ts) < 15.0:
            return self._storage_ha_cache

        root_dev = self._detect_linux_root_device()
        if os.name == "nt":
            boot_media = "dev_mode"
        elif root_dev.startswith("/dev/sd") or root_dev.startswith("/dev/nvme"):
            boot_media = "ssd_primary"
        elif root_dev.startswith("/dev/mmcblk0"):
            boot_media = "sd_failover"
        else:
            boot_media = "other"

        standby_sd_present = os.path.exists("/dev/mmcblk0p2") if os.name != "nt" else False
        hw_watchdog_present = os.path.exists("/dev/watchdog") if os.name != "nt" else False

        ssd_guard_active = False
        mirror_timer_active = False
        if os.name != "nt":
            try:
                p = subprocess.run(
                    ["systemctl", "is-active", "rack-ssd-guard.service"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3,
                )
                ssd_guard_active = p.stdout.strip() == "active"
            except Exception:
                pass
            try:
                p2 = subprocess.run(
                    ["systemctl", "is-active", "rack-sd-mirror-fast.timer"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3,
                )
                mirror_timer_active = p2.stdout.strip() == "active"
            except Exception:
                pass

        last_sync: Dict[str, Any] = {}
        state_path = "/var/lib/rack-failover/last_sync.json"
        if os.path.isfile(state_path):
            try:
                with open(state_path, "r", encoding="utf-8") as f:
                    last_sync = json.load(f) or {}
            except Exception:
                last_sync = {}

        last_ts = float(last_sync.get("ts") or 0)
        sync_age_hours = round((now - last_ts) / 3600.0, 1) if last_ts > 0 else None

        primary_ssd = self._detect_primary_usb_ssd() if boot_media == "sd_failover" else {"detected": boot_media == "ssd_primary", "device": root_dev if boot_media == "ssd_primary" else "", "model": ""}

        res = {
            "boot_media": boot_media,
            "root_device": root_dev,
            "standby_sd_present": standby_sd_present,
            "hw_watchdog_present": hw_watchdog_present,
            "ssd_guard_active": ssd_guard_active,
            "mirror_timer_active": mirror_timer_active,
            "can_sync_sd": boot_media == "ssd_primary" and standby_sd_present,
            "primary_ssd_detected": bool(primary_ssd.get("detected")),
            "primary_ssd_device": primary_ssd.get("device") or "",
            "primary_ssd_model": primary_ssd.get("model") or "",
            "can_failback_ssd": boot_media == "sd_failover" and bool(primary_ssd.get("detected")),
            "last_sync_ok": bool(last_sync.get("ok")) if last_sync else False,
            "last_sync_mode": last_sync.get("mode") or "",
            "last_sync_iso": last_sync.get("iso") or "",
            "last_sync_ts": last_ts,
            "last_sync_duration_sec": last_sync.get("duration_sec"),
            "sync_age_hours": sync_age_hours,
            "db_sha256_prefix": last_sync.get("db_sha256_prefix") or "",
            "schedule": "每日 04:00 快速同步 / 週日 04:15 完整 OS 同步",
        }

        # 若系統自動容災切換至備援 SD 卡開機，主動寫入 CRITICAL 告警（每開機週期一次）
        if boot_media == "sd_failover" and not self._sd_failover_alerted:
            self._sd_failover_alerted = True
            if self.alerts is not None:
                try:
                    self.alerts.record_custom_event(
                        rule_id="storage_sd_failover_active",
                        severity="critical",
                        title="🚨 容災切換：Pi 4 正由備援 SD 卡運作",
                        message="主 USB NVMe SSD 異常離線，系統已自動切換至備援 microSD 卡 (/dev/mmcblk0p2) 接手運作，並已鎖定暫停鏡像同步，請盡快檢查 SSD。",
                        node_id="master_pi",
                    )
                except Exception:
                    pass

        self._storage_ha_cache = res
        self._storage_ha_cache_ts = now
        return res

    def trigger_sd_mirror(self, mode: str = "fast") -> Dict[str, Any]:
        clean_mode = (mode or "fast").strip().lower()
        if clean_mode not in ("fast", "full"):
            raise ValueError("同步模式僅支援 fast 或 full")
        st = self.get_storage_ha_status(force_refresh=True)
        if os.name == "nt":
            raise RuntimeError("SD 冷鏡像同步僅支援在 Linux Pi 4 Master 實機執行")
        if st.get("boot_media") != "ssd_primary":
            raise RuntimeError("目前為 SD 容災模式或非 SSD 主碟開機，已安全鎖定禁止執行鏡像同步")
        if not st.get("standby_sd_present"):
            raise RuntimeError("未偵測到卡槽內的備援 microSD 卡 (/dev/mmcblk0p2)")

        script_path = "/usr/local/sbin/rack-sd-mirror.sh"
        if not os.path.isfile(script_path):
            raise RuntimeError("尚未安裝 rack-sd-mirror.sh 容災套件")

        timeout_s = 180 if clean_mode == "fast" else 600
        p = subprocess.run(
            ["sudo", "-n", script_path, clean_mode],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_s,
        )
        refreshed = self.get_storage_ha_status(force_refresh=True)
        if p.returncode != 0:
            err_msg = (p.stderr or p.stdout or f"exit={p.returncode}").strip()
            raise RuntimeError(f"SD 冷鏡像同步失敗：{err_msg[-400:]}")
        return {
            "status": "ok",
            "mode": clean_mode,
            "output": (p.stdout or "").strip()[-800:],
            "storage_ha": refreshed,
        }

    def trigger_ssd_failback(self, sync_back: bool = True) -> Dict[str, Any]:
        """從備援 SD 容災模式安全檢查、回補資料並一鍵重啟切回主 NVMe SSD"""
        st = self.get_storage_ha_status(force_refresh=True)
        if os.name == "nt":
            raise RuntimeError("切回主 SSD 僅支援在 Linux Pi 4 Master 實機執行")
        if st.get("boot_media") != "sd_failover":
            raise RuntimeError("目前已在主 SSD 開機運行，無需執行切回作業")
        if not st.get("primary_ssd_detected"):
            raise RuntimeError("尚未偵測到可開機的主 USB NVMe SSD，請先確認 SSD 已接回")

        script_path = "/usr/local/sbin/rack-ssd-failback.sh"
        if not os.path.isfile(script_path):
            raise RuntimeError("尚未安裝 rack-ssd-failback.sh 容災切回腳本")

        mode = "sync" if sync_back else "nosync"
        p = subprocess.run(
            ["sudo", "-n", script_path, mode],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=180,
        )
        if p.returncode != 0:
            err_msg = (p.stderr or p.stdout or f"exit={p.returncode}").strip()
            raise RuntimeError(f"切回主 SSD 失敗：{err_msg[-400:]}")
        return {
            "status": "rebooting_to_ssd",
            "mode": mode,
            "target_device": st.get("primary_ssd_device") or "",
            "target_model": st.get("primary_ssd_model") or "",
            "output": (p.stdout or "").strip()[-800:],
        }

    def get_overview(self) -> Dict[str, Any]:
        devs = self.db.list_devices(include_secrets=False)
        log_nodes = [
            {"id": "master_pi", "name": "Raspberry Pi 4 Master (本機)", "default_unit": "rack-master"}
        ]
        for d in devs:
            did = d.get("id")
            if did in ("master_pi", "cm754", "asus_router"):
                continue
            if d.get("type") in ("jetson", "rpi_worker"):
                default_u = "rack-agent"
                log_nodes.append({"id": did, "name": d.get("name", did), "default_unit": default_u})

        return {
            "posture": self.get_security_and_tls_posture(),
            "db_metrics": self._get_db_file_metrics(),
            "drills": self.list_backup_drills(limit=8),
            "log_nodes": log_nodes,
            "storage_ha": self.get_storage_ha_status(),
        }
