# ==============================================================================
#  Rack Master v3.1 - 加密災難備份與異地 NVMe 同步引擎 (DisasterBackupService)
#  對標 Home Assistant Backup：
#    1. 使用 sqlite3.backup 熱備份確保資料庫零損毀，連同 master.key 打包成 .tar.gz
#    2. 支援一鍵下載本機保存，並支援每日 04:00 自動透過加密 SSH 備份至
#       Jetson AGX Xavier 908GB NVMe (/mnt/Xavier/rack-backups/, 自動保留 14 份)
# ==============================================================================

import os
import io
import json
import time
import sqlite3
import tarfile
import logging
import datetime
import tempfile
from typing import Dict, Any, List, Optional

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.Backup")


class DisasterBackupService:
    """消除 Pi 4 SD 卡單點故障：自動化熱備份 + Xavier NVMe 異地同步"""

    def __init__(self, db: DatabaseManager, alert_service=None):
        self.db = db
        self.alerts = alert_service
        self.backup_dir = os.path.join(self.db.data_dir, "backups")
        os.makedirs(self.backup_dir, exist_ok=True)
        self._load_or_init_config()

    def _default_config(self) -> Dict[str, Any]:
        return {
            "auto_backup_enabled": True,
            "auto_backup_time": "04:00",
            "remote_sync_enabled": True,
            "remote_node_id": "jetson_agx",
            "remote_dir": "/mnt/Xavier/rack-backups",
            "local_retain": 7,
            "remote_retain": 14,
            "last_backup_date": "",
        }

    def _load_or_init_config(self):
        stored = self.db.get_service_config("disaster_backup", include_secrets=False)
        defaults = self._default_config()
        if not stored:
            self.cfg = defaults
            self.db.set_service_config("disaster_backup", True, self.cfg, {})
        else:
            merged = dict(defaults)
            merged.update(stored)
            self.cfg = merged

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        for k in ("auto_backup_enabled", "remote_sync_enabled"):
            if k in payload:
                self.cfg[k] = bool(payload[k])
        for k in ("auto_backup_time", "remote_node_id", "remote_dir"):
            if k in payload and payload[k]:
                self.cfg[k] = str(payload[k]).strip()
        for k in ("local_retain", "remote_retain"):
            if k in payload:
                self.cfg[k] = max(1, min(60, int(payload[k])))
        self.db.set_service_config("disaster_backup", True, self.cfg, {})
        return dict(self.cfg)

    def _record_history(self, filename: str, size_bytes: int, destination: str, status: str, note: str = ""):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO backup_history (ts, filename, size_bytes, destination, status, note)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (time.time(), filename, int(size_bytes), destination, status, note[:300]),
            )

    def create_backup(self, sync_remote: Optional[bool] = None, triggered_by: str = "manual") -> Dict[str, Any]:
        """建立熱備份封存檔 (.tar.gz) 並選擇性同步至 Jetson Xavier NVMe"""
        ts_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"rackmaster_backup_{ts_str}.tar.gz"
        archive_path = os.path.join(self.backup_dir, filename)

        # 使用 SQLite Online Backup API 產出 100% 一致的暫存資料庫副本
        with tempfile.TemporaryDirectory(prefix="rm_bkp_") as tmpd:
            db_copy = os.path.join(tmpd, "rackmaster.db")
            with self.db._lock:
                src_conn = sqlite3.connect(self.db.db_path)
                dst_conn = sqlite3.connect(db_copy)
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()

            meta_bytes = json.dumps({
                "created_at": time.time(),
                "created_iso": datetime.datetime.now().isoformat(),
                "triggered_by": triggered_by,
                "includes_master_key": os.path.exists(self.db.security.key_path),
            }, indent=2, ensure_ascii=False).encode("utf-8")

            with tarfile.open(archive_path, "w:gz") as tf:
                tf.add(db_copy, arcname="rackmaster.db")
                if os.path.exists(self.db.security.key_path):
                    tf.add(self.db.security.key_path, arcname="master.key")
                info = tarfile.TarInfo(name="backup_meta.json")
                info.size = len(meta_bytes)
                info.mtime = time.time()
                tf.addfile(info, io.BytesIO(meta_bytes))

        size_bytes = os.path.getsize(archive_path)
        self._prune_local()

        do_remote = bool(self.cfg.get("remote_sync_enabled", True)) if sync_remote is None else bool(sync_remote)
        remote_ok = False
        remote_note = "僅本機備份"
        if do_remote:
            remote_ok, remote_note = self._sync_to_remote(archive_path, filename)

        dest = "local+xavier_nvme" if remote_ok else "local"
        self._record_history(filename, size_bytes, dest, "success", f"[{triggered_by}] {remote_note}")
        return {
            "status": "success",
            "filename": filename,
            "size_bytes": size_bytes,
            "destination": dest,
            "remote_synced": remote_ok,
            "note": remote_note,
        }

    def _prune_local(self):
        keep = int(self.cfg.get("local_retain", 7))
        files = sorted(
            [f for f in os.listdir(self.backup_dir) if f.startswith("rackmaster_backup_") and f.endswith(".tar.gz")],
            reverse=True,
        )
        for old in files[keep:]:
            try:
                os.remove(os.path.join(self.backup_dir, old))
            except Exception:
                pass

    def _sync_to_remote(self, local_path: str, filename: str) -> tuple:
        if not HAS_PARAMIKO:
            return False, "缺少 paramiko，略過遠端同步"
        node_id = self.cfg.get("remote_node_id") or "jetson_agx"
        remote_dir = self.cfg.get("remote_dir") or "/mnt/Xavier/rack-backups"
        dev = self.db.get_device(node_id, include_secrets=True)
        if not dev or not dev.get("ip") or not dev.get("ssh_pass"):
            return False, f"找不到遠端節點 {node_id} SSH 憑證"

        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            ssh.connect(
                dev["ip"],
                username=dev.get("ssh_user") or "mark",
                password=dev["ssh_pass"],
                timeout=8,
            )
            ssh.exec_command(f"mkdir -p '{remote_dir}'")
            sftp = ssh.open_sftp()
            remote_path = f"{remote_dir}/{filename}"
            sftp.put(local_path, remote_path)
            sftp.chmod(remote_path, 0o600)

            # 遠端滾動保留最新 N 份
            keep = int(self.cfg.get("remote_retain", 14))
            rfiles = sorted(
                [f for f in sftp.listdir(remote_dir) if f.startswith("rackmaster_backup_") and f.endswith(".tar.gz")],
                reverse=True,
            )
            for old in rfiles[keep:]:
                try:
                    sftp.remove(f"{remote_dir}/{old}")
                except Exception:
                    pass
            sftp.close()
            return True, f"已同步至 {node_id} ({dev['ip']}:{remote_path})"
        except Exception as e:
            return False, f"遠端同步略過 ({str(e)[:80]})"
        finally:
            try:
                ssh.close()
            except Exception:
                pass

    def check_schedule(self) -> Optional[Dict[str, Any]]:
        """每日定時檢查 (預設 04:00) 自動建立本機 + Xavier NVMe 備份"""
        if not self.cfg.get("auto_backup_enabled"):
            return None
        now = datetime.datetime.now()
        today = now.date().isoformat()
        if self.cfg.get("last_backup_date") == today:
            return None
        hhmm = str(self.cfg.get("auto_backup_time") or "04:00")
        try:
            th, tm = [int(x) for x in hhmm.split(":", 1)]
        except Exception:
            th, tm = 4, 0
        if (now.hour, now.minute) < (th, tm):
            return None
        self.cfg["last_backup_date"] = today
        self.db.set_service_config("disaster_backup", True, self.cfg, {})
        return self.create_backup(triggered_by="scheduled")

    def get_backup_path(self, filename: str) -> Optional[str]:
        safe = os.path.basename(filename or "")
        if not safe.startswith("rackmaster_backup_") or not safe.endswith(".tar.gz"):
            return None
        full = os.path.join(self.backup_dir, safe)
        return full if os.path.isfile(full) else None

    def get_overview(self) -> Dict[str, Any]:
        local_files = []
        for fn in sorted(os.listdir(self.backup_dir), reverse=True):
            if fn.startswith("rackmaster_backup_") and fn.endswith(".tar.gz"):
                p = os.path.join(self.backup_dir, fn)
                st = os.stat(p)
                local_files.append({
                    "filename": fn,
                    "size_bytes": st.st_size,
                    "created_at": st.st_mtime,
                })
        with self.db._lock, self.db._connect() as conn:
            hist = [dict(r) for r in conn.execute("SELECT * FROM backup_history ORDER BY ts DESC LIMIT 15").fetchall()]
        return {
            "config": dict(self.cfg),
            "local_backups": local_files,
            "history": hist,
        }
