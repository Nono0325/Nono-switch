# ==============================================================================
#  Rack Master v10.0 (S6) - Pi 4 Master → Kali Pi 4 中控熱備援同步服務
#  核心職責：
#    1. 使用 sqlite3 原生線上熱備 API (Connection.backup) 產生 100% 一致性 DB 快照
#    2. 安全同步 rackmaster.db、config.yaml、systemd 單元檔至 Kali Pi 4 (/opt/rack-failover/)
#    3. 自動生成並維護一鍵接管腳本 /opt/rack-failover/failover-takeover.sh，
#       萬一 Pi 4 Master SD 卡故障，3 分鐘內即可在 Kali Pi 4 (8GB) 接管全機櫃！
# ==============================================================================

import asyncio
import json
import logging
import os
import sqlite3
import tempfile
import time
from typing import Any, Dict, Optional

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.FailoverSync")

TAKEOVER_SCRIPT = """#!/usr/bin/env bash
set -euo pipefail
# ==============================================================================
# Rack Master v13.0 — 熱備援節點中控一鍵故障接管腳本
# 用法：當 Master 節點故障時，於備援節點執行：
#       sudo bash /opt/rack-failover/failover-takeover.sh
# ==============================================================================

BACKUP_DIR="/opt/rack-failover"
APP_DIR="/opt/rack-master-standby"
REPO_URL="${RACKMASTER_REPO_URL:-https://github.com/Nono0325/Nono-switch.git}"
LAN_CIDR="${RACKMASTER_LAN_CIDR:-$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {split($(i+1),a,"."); print a[1]"."a[2]"."a[3]".0/24"; exit}}')}"
LAN_CIDR="${LAN_CIDR:-192.168.1.0/24}"
HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"

echo "[1/5] 檢查備援資料庫快照..."
if [ ! -f "$BACKUP_DIR/rackmaster.db" ]; then
  echo "錯誤：找不到 $BACKUP_DIR/rackmaster.db"
  exit 1
fi

echo "[2/5] 同步 Rack Master 程式碼至 $APP_DIR ..."
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch origin product-v2
  git -C "$APP_DIR" checkout product-v2
  git -C "$APP_DIR" reset --hard origin/product-v2
else
  git clone -b product-v2 "$REPO_URL" "$APP_DIR"
fi

echo "[3/5] 還原加密資料庫與機櫃設定..."
mkdir -p "$APP_DIR/master/data"
cp -f "$BACKUP_DIR/rackmaster.db" "$APP_DIR/master/data/rackmaster.db"
if [ -f "$BACKUP_DIR/config.yaml" ]; then
  cp -f "$BACKUP_DIR/config.yaml" "$APP_DIR/master/config.yaml"
fi

echo "[4/5] 準備 Python 虛擬環境與相依套件..."
if [ ! -x "$APP_DIR/venv/bin/python" ]; then
  python3 -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/master/requirements.txt"

echo "[5/5] 啟動熱備援 Rack Master 服務 (Port 8080 / 8090)..."
cat <<EOF > /etc/systemd/system/rack-master-standby.service
[Unit]
Description=Rack Master Standby Controller (Failover on Kali Pi 4)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$APP_DIR/master
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/master/server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

ufw allow from "$LAN_CIDR" to any port 8080 proto tcp comment "Rack Standby Admin" || true
ufw allow from "$LAN_CIDR" to any port 8090 proto tcp comment "Rack Standby NAS" || true
systemctl daemon-reload
systemctl enable --now rack-master-standby.service
sleep 2
systemctl is-active rack-master-standby.service
echo "✓ 接管完成！請開啟 http://${HOST_IP:-localhost}:8080 進入備援中控台。"
"""


class FailoverSyncService:
    """Pi 4 Master 至 Kali Pi 4 熱備援同步服務"""

    REMOTE_DIR = "/opt/rack-failover"
    SYNC_INTERVAL_SECS = 24 * 3600  # 預設每 24 小時自動熱同步一次

    def __init__(self, db: DatabaseManager, repo_root: str = ""):
        self.db = db
        self.repo_root = repo_root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self._last_check_ts = 0.0
        self._syncing = False

    def get_status(self) -> Dict[str, Any]:
        raw = self.db.get_meta("failover_sync_status", "")
        kali_dev = self.db.get_device("kali_pi4_8g", include_secrets=False) or {}
        st = {
            "target_node_id": "kali_pi4_8g",
            "target_ip": kali_dev.get("ip") or os.environ.get("RACKMASTER_STANDBY_IP", ""),
            "remote_dir": self.REMOTE_DIR,
            "last_sync_ts": 0.0,
            "last_status": "never",
            "db_size_kb": 0.0,
            "last_error": "",
            "takeover_cmd": f"sudo bash {self.REMOTE_DIR}/failover-takeover.sh",
            "syncing": self._syncing,
        }
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    st.update(parsed)
            except Exception:
                pass
        st["syncing"] = self._syncing
        return st

    def _save_status(self, st: Dict[str, Any]):
        self.db.set_meta("failover_sync_status", json.dumps(st, ensure_ascii=False))

    def _create_hot_sqlite_copy(self, dst_path: str) -> float:
        src_path = getattr(self.db, "db_path", "")
        if not src_path or not os.path.exists(src_path):
            raise FileNotFoundError(f"找不到主資料庫檔案: {src_path}")
        with self.db._lock:
            src_conn = sqlite3.connect(src_path)
            dst_conn = sqlite3.connect(dst_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
        return round(os.path.getsize(dst_path) / 1024.0, 1)

    def sync_now_sync(self, target_node_id: str = "kali_pi4_8g") -> Dict[str, Any]:
        if self._syncing:
            return {**self.get_status(), "message": "熱備援同步已在執行中"}
        self._syncing = True
        st = self.get_status()
        try:
            dev = self.db.get_device(target_node_id, include_secrets=True)
            if not dev or not dev.get("ip") or not dev.get("ssh_pass"):
                raise RuntimeError(f"找不到備援節點 {target_node_id} 或未配置 SSH 憑證")

            ip = dev["ip"]
            user = dev.get("ssh_user") or "nono-pi4-8g"
            pwd = dev["ssh_pass"]
            st["target_node_id"] = target_node_id
            st["target_ip"] = ip

            with tempfile.TemporaryDirectory() as tmpdir:
                db_snap = os.path.join(tmpdir, "rackmaster.db")
                db_kb = self._create_hot_sqlite_copy(db_snap)

                from core.ssh_security import connect_ssh, exec_sudo

                ssh = connect_ssh(ip, username=user, password=pwd, db=self.db, timeout=12)
                try:
                    # 確保遠端目錄存在並開放寫入權限給當前 SSH 使用者（透過 stdin 安全 sudo）
                    rc_p, _, err_p = exec_sudo(
                        ssh,
                        f"mkdir -p {self.REMOTE_DIR} && chown -R {user}:{user} {self.REMOTE_DIR}",
                        password=pwd,
                        timeout=15,
                    )
                    if rc_p != 0:
                        raise RuntimeError(f"建立遠端目錄失敗: {err_p[:160]}")

                    sftp = ssh.open_sftp()
                    sftp.put(db_snap, f"{self.REMOTE_DIR}/rackmaster.db.tmp")

                    cfg_path = os.path.join(self.repo_root, "master", "config.yaml")
                    if os.path.exists(cfg_path):
                        sftp.put(cfg_path, f"{self.REMOTE_DIR}/config.yaml")

                    with sftp.file(f"{self.REMOTE_DIR}/failover-takeover.sh", "w") as f:
                        f.write(TAKEOVER_SCRIPT)
                    sftp.close()

                    fin = (
                        f"mv -f {self.REMOTE_DIR}/rackmaster.db.tmp {self.REMOTE_DIR}/rackmaster.db && "
                        f"chmod 600 {self.REMOTE_DIR}/rackmaster.db && "
                        f"chmod 755 {self.REMOTE_DIR}/failover-takeover.sh"
                    )
                    _, out2, err2 = ssh.exec_command(fin, timeout=15)
                    if out2.channel.recv_exit_status() != 0:
                        raise RuntimeError(err2.read().decode("utf-8", "ignore")[:160])
                finally:
                    ssh.close()

            st.update({
                "last_sync_ts": time.time(),
                "last_status": "ok",
                "db_size_kb": db_kb,
                "last_error": "",
            })
            self._save_status(st)
            logger.info(f"[Failover] 熱備援同步成功 -> {ip}:{self.REMOTE_DIR} ({db_kb} KB)")
            return {**st, "message": f"已熱同步加密資料庫 ({db_kb} KB) 與接管腳本至 Kali Pi 4 ({ip})"}
        except Exception as e:
            st.update({"last_status": "error", "last_error": str(e)[:200]})
            self._save_status(st)
            raise
        finally:
            self._syncing = False

    async def sync_now(self, target_node_id: str = "kali_pi4_8g") -> Dict[str, Any]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.sync_now_sync, target_node_id)

    async def check_schedule(self):
        now = time.time()
        if (now - self._last_check_ts) < 600:
            return
        self._last_check_ts = now
        st = self.get_status()
        if (now - float(st.get("last_sync_ts") or 0)) < self.SYNC_INTERVAL_SECS:
            return
        if self._syncing:
            return
        asyncio.create_task(self._bg_sync())

    async def _bg_sync(self):
        try:
            await self.sync_now()
        except Exception as e:
            logger.debug(f"[Failover] 排程熱備援同步略過: {e}")
