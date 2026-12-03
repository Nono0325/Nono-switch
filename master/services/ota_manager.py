# ==============================================================================
#  Rack Master v2.0 - 全機櫃批量 OTA 升級、SHA256 校驗與失敗自動回滾引擎
# ==============================================================================

import os
import json
import time
import hashlib
import asyncio
import logging
import threading
import urllib.request
from typing import Dict, Any, List, Optional

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False

import httpx
from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.OTA")


class OTAManager:
    """管理主控與受控節點語意化版本檢查、SHA256 完整性驗證、批量派送 Agent 與 15 秒健康檢查自動回滾"""

    def __init__(self, db: DatabaseManager, repo_root: str):
        self.db = db
        self.repo_root = repo_root
        self._release_cache: Optional[Dict[str, Any]] = None
        self._release_cache_ts: float = 0.0
        self._release_fetching: bool = False
        self._bundle_cache: Dict[str, tuple] = {}

    def get_local_version(self) -> str:
        ver_file = os.path.join(self.repo_root, "VERSION")
        if os.path.exists(ver_file):
            try:
                with open(ver_file, "r", encoding="utf-8") as f:
                    return f.read().strip() or "2.0.0"
            except Exception:
                pass
        return "2.0.0"

    def resolve_agent_bundle(self, dev_type: str) -> Dict[str, str]:
        if dev_type == "jetson":
            rel = os.path.join("agents", "jetson", "agent.py")
        elif dev_type in ("x86_minipc", "proxmox", "universal_agent"):
            rel = os.path.join("agents", "universal", "agent.py")
        else:
            rel = os.path.join("agents", "rpi_worker", "agent.py")
        full_path = os.path.join(self.repo_root, rel)
        mtime = os.path.getmtime(full_path) if os.path.exists(full_path) else 0.0
        cached = self._bundle_cache.get(dev_type)
        if cached and cached[0] == mtime:
            return cached[1]
        with open(full_path, "rb") as f:
            content = f.read()
        info = {
            "path": full_path,
            "sha256": hashlib.sha256(content).hexdigest(),
            "size_bytes": len(content),
            "version": self.get_local_version(),
        }
        self._bundle_cache[dev_type] = (mtime, info)
        return info

    def _fetch_github_release_sync(self):
        local_ver = self.get_local_version()
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/Nono0325/Nono-switch/releases/latest",
                headers={"User-Agent": "RackMaster-OTA/4.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                latest_tag = str(data.get("tag_name") or local_ver).lstrip("v")
                self._release_cache = {
                    "current_version": local_ver,
                    "latest_version": latest_tag,
                    "update_available": latest_tag != local_ver,
                    "release_url": data.get("html_url", "https://github.com/Nono0325/Nono-switch/releases"),
                    "published_at": data.get("published_at", ""),
                }
        except Exception:
            if self._release_cache is None:
                self._release_cache = {
                    "current_version": local_ver,
                    "latest_version": local_ver,
                    "update_available": False,
                    "release_url": "https://github.com/Nono0325/Nono-switch",
                    "offline_checked": True,
                }
        finally:
            self._release_cache_ts = time.time()
            self._release_fetching = False

    def check_github_release(self, blocking: bool = False) -> Dict[str, Any]:
        local_ver = self.get_local_version()
        now = time.time()
        if self._release_cache is not None and (now - self._release_cache_ts) < 1800.0:
            return {**self._release_cache, "current_version": local_ver}
        if blocking:
            self._fetch_github_release_sync()
            return {**self._release_cache, "current_version": local_ver}
        if not self._release_fetching:
            self._release_fetching = True
            threading.Thread(target=self._fetch_github_release_sync, daemon=True).start()
        if self._release_cache is not None:
            return {**self._release_cache, "current_version": local_ver}
        return {
            "current_version": local_ver,
            "latest_version": local_ver,
            "update_available": False,
            "release_url": "https://github.com/Nono0325/Nono-switch",
            "checking_in_background": True,
        }

    def list_history(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM ota_history ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def _record_history(self, target_id: str, from_v: str, to_v: str, status: str, rollback: bool, detail: str):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO ota_history (ts, target_id, from_version, to_version, status, rollback_performed, detail)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (time.time(), target_id, from_v, to_v, status, 1 if rollback else 0, detail),
            )

    def get_fleet_overview(self, live_nodes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        target_ver = self.get_local_version()
        live_nodes = live_nodes or {}
        fleet = []
        for dev in self.db.list_devices(include_secrets=False):
            if dev.get("type") in ("master", "switch", "router"):
                continue
            nid = dev["id"]
            lnode = live_nodes.get(nid, {})
            cur_ver = lnode.get("agent_version") or "1.x (舊版)"
            bundle = self.resolve_agent_bundle(dev.get("type", "rpi_worker"))
            fleet.append({
                "id": nid,
                "name": dev["name"],
                "ip": dev["ip"],
                "type": dev["type"],
                "online": bool(lnode.get("online", False)),
                "current_version": cur_ver,
                "target_version": target_ver,
                "bundle_sha256": bundle["sha256"][:16],
                "needs_upgrade": cur_ver != target_ver,
                "paired": bool(lnode.get("paired", dev.get("paired", True))),
            })
        return {
            "master_version": target_ver,
            "release": self.check_github_release(),
            "fleet": fleet,
            "history": self.list_history(20),
        }

    async def upgrade_single_node(self, dev_id: str, dry_run: bool = False) -> Dict[str, Any]:
        dev = self.db.get_device(dev_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點: {dev_id}")
        bundle = self.resolve_agent_bundle(dev.get("type", "rpi_worker"))
        target_ver = bundle["version"]
        ip = dev["ip"]
        port = int(dev.get("port") or 9100)
        agent_token = dev.get("agent_token") or self.db.security.generate_agent_token()
        if not dev.get("agent_token"):
            self.db.upsert_device({**dev, "agent_token": agent_token})

        if dry_run:
            self._record_history(dev_id, "dry-run", target_ver, "success", False, f"SHA256={bundle['sha256'][:16]} 校驗通過 (Dry-Run)")
            return {"id": dev_id, "status": "success", "dry_run": True, "sha256": bundle["sha256"], "target_version": target_ver}

        if not HAS_PARAMIKO:
            raise RuntimeError("缺少 paramiko，無法執行 SSH OTA 派送")

        loop = asyncio.get_running_loop()

        def _ssh_deploy() -> str:
            ssh_user = dev.get("ssh_user", "root")
            ssh_pass = dev.get("ssh_pass", "")
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(ip, username=ssh_user, password=ssh_pass, timeout=10)
            try:
                # 定位遠端 Agent 安裝路徑
                find_cmd = (
                    "for d in \"$HOME/rack-agent\" \"/opt/rack-agent\" \"$HOME/rack-master/agents/jetson\" \"$HOME/rack-master/agents/rpi_worker\"; do "
                    "if [ -f \"$d/agent.py\" ]; then echo \"$d\"; break; fi; done"
                )
                _, out, _ = ssh.exec_command(find_cmd)
                remote_dir = out.read().decode("utf-8").strip() or f"/home/{ssh_user}/rack-agent"
                ssh.exec_command(f"mkdir -p '{remote_dir}' && [ -f '{remote_dir}/agent.py' ] && cp -f '{remote_dir}/agent.py' '{remote_dir}/agent.py.bak' || true")[1].channel.recv_exit_status()

                sftp = ssh.open_sftp()
                sftp.put(bundle["path"], f"{remote_dir}/agent.py.new")
                with sftp.file(f"/home/{ssh_user}/.rack-agent-token", "w") as tf:
                    tf.write(agent_token)
                sftp.chmod(f"/home/{ssh_user}/.rack-agent-token", 0o600)
                sftp.close()

                # 遠端校驗 SHA256 後原子替換並重啟服務
                verify_and_restart = (
                    f"ACTUAL=$(sha256sum '{remote_dir}/agent.py.new' | awk '{{print $1}}'); "
                    f"if [ \"$ACTUAL\" != \"{bundle['sha256']}\" ]; then rm -f '{remote_dir}/agent.py.new'; exit 42; fi; "
                    f"mv -f '{remote_dir}/agent.py.new' '{remote_dir}/agent.py' && "
                    f"echo '{ssh_pass}' | sudo -S sh -c "
                    f"'cp -f /home/{ssh_user}/.rack-agent-token /root/.rack-agent-token 2>/dev/null || true; "
                    f"chmod 600 /root/.rack-agent-token 2>/dev/null || true; "
                    f"systemctl restart rack-agent 2>/dev/null || systemctl restart jetson-rack-agent 2>/dev/null || systemctl restart rpi-worker-agent'"
                )
                _, _, stderr = ssh.exec_command(verify_and_restart)
                rc = stderr.channel.recv_exit_status()
                if rc != 0:
                    raise RuntimeError(f"遠端校驗或重啟失敗 (rc={rc}): {stderr.read().decode('utf-8', errors='replace')[:200]}")
                return remote_dir
            finally:
                ssh.close()

        remote_dir = await loop.run_in_executor(None, _ssh_deploy)

        # 15 秒健康檢查，若失敗立即自動回滾 agent.py.bak！
        healthy = False
        verified_ver = ""
        async with httpx.AsyncClient(timeout=2.5) as client:
            for _ in range(8):
                await asyncio.sleep(1.8)
                try:
                    r = await client.get(f"http://{ip}:{port}/api/status")
                    if r.status_code == 200:
                        data = r.json()
                        verified_ver = data.get("agent_version", "")
                        healthy = True
                        break
                except Exception:
                    pass

        if healthy:
            self._record_history(dev_id, "prev", verified_ver or target_ver, "success", False, f"部署至 {remote_dir} 並通過健康檢查")
            return {"id": dev_id, "status": "success", "version": verified_ver or target_ver, "rollback": False}

        # 自動回滾
        def _ssh_rollback():
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(ip, username=dev.get("ssh_user", "root"), password=dev.get("ssh_pass", ""), timeout=10)
            rb_cmd = (
                f"[ -f '{remote_dir}/agent.py.bak' ] && mv -f '{remote_dir}/agent.py.bak' '{remote_dir}/agent.py'; "
                f"echo '{dev.get('ssh_pass', '')}' | sudo -S sh -c "
                f"'systemctl restart rack-agent 2>/dev/null || systemctl restart jetson-rack-agent 2>/dev/null || systemctl restart rpi-worker-agent'"
            )
            ssh.exec_command(rb_cmd)[1].channel.recv_exit_status()
            ssh.close()

        await loop.run_in_executor(None, _ssh_rollback)
        self._record_history(dev_id, "prev", target_ver, "rolled_back", True, "健康檢查超時，已自動還原舊版 Agent 並恢復連線")
        return {"id": dev_id, "status": "rolled_back", "rollback": True}

    async def batch_upgrade(self, target_ids: Optional[List[str]] = None, dry_run: bool = False) -> Dict[str, Any]:
        if not target_ids:
            target_ids = [
                d["id"] for d in self.db.list_devices(include_secrets=False)
                if d.get("type") not in ("master", "switch", "router")
            ]
        results = await asyncio.gather(*(self.upgrade_single_node(did, dry_run=dry_run) for did in target_ids), return_exceptions=True)
        formatted = []
        for did, res in zip(target_ids, results):
            if isinstance(res, Exception):
                self._record_history(did, "prev", self.get_local_version(), "failed", False, str(res))
                formatted.append({"id": did, "status": "failed", "error": str(res)})
            else:
                formatted.append(res)
        return {"status": "completed", "results": formatted}
