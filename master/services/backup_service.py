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

    def restore_from_bytes(self, archive_bytes: bytes, source_label: str = "upload") -> Dict[str, Any]:
        """從 .tar.gz 備份檔安全校驗並原子還原資料庫與主金鑰（先自動建立還原前快照）"""
        if not archive_bytes or len(archive_bytes) > 100 * 1024 * 1024:
            raise ValueError("備份檔案無效或超過 100 MB 安全上限")

        with tempfile.TemporaryDirectory(prefix="rm_restore_") as tmpd:
            try:
                with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
                    members = tf.getmembers()
                    allowed = {"rackmaster.db", "master.key", "backup_meta.json"}
                    extracted_db = None
                    extracted_key = None
                    for m in members:
                        # 嚴格防範 Path Traversal 與非預期檔案
                        norm = os.path.normpath(m.name).replace("\\", "/")
                        if norm.startswith("/") or ".." in norm.split("/") or norm not in allowed or not m.isfile():
                            raise ValueError(f"備份壓縮包包含不允許的路徑或項目: {m.name}")
                        data_f = tf.extractfile(m)
                        if not data_f:
                            continue
                        dest = os.path.join(tmpd, os.path.basename(norm))
                        with open(dest, "wb") as wf:
                            wf.write(data_f.read())
                        if norm == "rackmaster.db":
                            extracted_db = dest
                        elif norm == "master.key":
                            extracted_key = dest
            except ValueError:
                raise
            except Exception as e:
                raise ValueError(f"無法解析 .tar.gz 備份檔: {e}")

            if not extracted_db or not os.path.isfile(extracted_db):
                raise ValueError("備份檔缺少核心資料庫 rackmaster.db")

            # 校驗 SQLite 完整性與必要資料表
            chk_conn = sqlite3.connect(extracted_db)
            try:
                res = chk_conn.execute("PRAGMA integrity_check").fetchone()
                if not res or str(res[0]).lower() != "ok":
                    raise ValueError(f"SQLite 資料庫完整性校驗失敗: {res}")
                tables = {r[0] for r in chk_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "users" not in tables or "system_meta" not in tables:
                    raise ValueError("資料庫結構不完整（缺少 users 或 system_meta 資料表）")
            finally:
                chk_conn.close()

            # 還原前先建立一次安全本機快照
            pre_bkp = self.create_backup(sync_remote=False, triggered_by="pre_restore")

            # 原子熱還原資料庫 + 金鑰
            with self.db._lock:
                src_conn = sqlite3.connect(extracted_db)
                dst_conn = sqlite3.connect(self.db.db_path)
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                if extracted_key and os.path.isfile(extracted_key):
                    with open(extracted_key, "rb") as rf:
                        key_bytes = rf.read()
                    if len(key_bytes) >= 16:
                        with open(self.db.security.key_path, "wb") as wf:
                            wf.write(key_bytes)
                        try:
                            os.chmod(self.db.security.key_path, 0o600)
                        except Exception:
                            pass

        self._record_history(source_label, len(archive_bytes), "restore", "success", f"還原完成（已留存還原前快照 {pre_bkp['filename']}）")
        return {
            "status": "restored",
            "source": source_label,
            "pre_restore_snapshot": pre_bkp["filename"],
            "integrity": "ok",
        }

    def restore_from_local(self, filename: str) -> Dict[str, Any]:
        path = self.get_backup_path(filename)
        if not path:
            raise FileNotFoundError("找不到指定的本機備份檔")
        with open(path, "rb") as f:
            return self.restore_from_bytes(f.read(), source_label=os.path.basename(path))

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
