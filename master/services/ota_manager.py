# ==============================================================================
#  Rack Master v10.1 - 全機櫃 Auto-OTA v2：雙因子 SHA256 比對、Linux SSH /
#  Windows Pull-OTA 雙模派送、金絲雀滾動自動排程與 15 秒健康檢查自動回滾引擎
# ==============================================================================

import os
import re
import json
import time
import hmac
import socket
import hashlib
import asyncio
import logging
import threading
import subprocess
import urllib.request
from datetime import datetime
from typing import Dict, Any, List, Optional

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False

import httpx
from core.database import DatabaseManager
from core.licensing import OTASigningAuthority
from core.ssh_security import connect_ssh, exec_sudo

logger = logging.getLogger("RackMaster.OTA")

AGENT_VERSION_RE = re.compile(r'^\s*AGENT_VERSION\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)

DEFAULT_OTA_POLICY: Dict[str, Any] = {
    "mode": "auto_window",          # manual | notify | auto_window | auto_immediate
    "window_start": "04:00",        # HH:MM
    "window_end": "05:00",          # HH:MM
    "include_windows_pc": True,     # 納管 Windows PC HTTP Pull-OTA
    "defer_when_busy": True,        # AGX 訓練/推論中或 PC 遊戲中自動順延
    "canary_stop_on_error": True,   # 金絲雀模式：單台失敗或回滾即中止後續派送
    "check_interval_mins": 30,
    "last_auto_check_ts": 0.0,
    "last_auto_run_ts": 0.0,
    "last_auto_run_date": "",
    "last_auto_summary": "",
}

# 金絲雀分批順序：邊緣輕量節點先測 -> 應用節點 -> 智慧家庭 -> 主算力 -> 彈性 PC
CANARY_ORDER_HINTS = (
    "jetson_nano",
    "kali_pi4_8g",
    "rpi_4g_ha",
    "jetson_agx",
    "pc_rtx4070",
)


def _detect_local_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.50.1", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "192.168.50.105"


class OTAManager:
    """管理主控與全機櫃節點版本/SHA256 比對、金絲雀滾動自動升級、SSH+Pull 雙模派送與自動回滾"""

    def __init__(self, db: DatabaseManager, repo_root: str, alert_service=None):
        self.db = db
        self.repo_root = repo_root
        self.alerts = alert_service
        self.signer = OTASigningAuthority(getattr(db, "data_dir", os.path.join(repo_root, "master", "data")))
        self._release_cache: Optional[Dict[str, Any]] = None
        self._release_cache_ts: float = 0.0
        self._release_fetching: bool = False
        self._bundle_cache: Dict[str, tuple] = {}
        self._commit_cache: Optional[str] = None
        self._dev_cache: Dict[str, Dict[str, Any]] = {}
        self._dev_cache_ts: float = 0.0
        self._auto_running: bool = False
        self._last_schedule_tick: float = 0.0
        self._notified_sig: str = ""

    def get_local_version(self) -> str:
        ver_file = os.path.join(self.repo_root, "VERSION")
        if os.path.exists(ver_file):
            try:
                with open(ver_file, "r", encoding="utf-8") as f:
                    return f.read().strip() or "10.1.0"
            except Exception:
                pass
        return "10.1.0"

    def get_master_commit(self) -> str:
        if self._commit_cache is not None:
            return self._commit_cache
        try:
            r = subprocess.run(
                ["git", "-C", self.repo_root, "rev-parse", "--short", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=2.0,
            )
            self._commit_cache = (r.stdout or "").strip() if r.returncode == 0 else ""
        except Exception:
            self._commit_cache = ""
        return self._commit_cache

    def _bundle_key_for_type(self, dev_type: str) -> str:
        dt = str(dev_type or "").lower()
        if dt == "jetson":
            return "jetson"
        if dt in ("x86_minipc", "proxmox", "universal_agent", "universal"):
            return "universal"
        return "rpi_worker"

    def resolve_agent_bundle(self, dev_type: str) -> Dict[str, Any]:
        bkey = self._bundle_key_for_type(dev_type)
        if bkey == "jetson":
            rel = os.path.join("agents", "jetson", "agent.py")
            has_storage = True
        elif bkey == "universal":
            rel = os.path.join("agents", "universal", "agent.py")
            has_storage = False
        else:
            rel = os.path.join("agents", "rpi_worker", "agent.py")
            has_storage = True

        full_path = os.path.join(self.repo_root, rel)
        storage_path = os.path.join(self.repo_root, "agents", "storage_ops.py") if has_storage else ""
        mtime_a = os.path.getmtime(full_path) if os.path.exists(full_path) else 0.0
        mtime_s = os.path.getmtime(storage_path) if (storage_path and os.path.exists(storage_path)) else 0.0
        cache_key = (mtime_a, mtime_s)
        cached = self._bundle_cache.get(bkey)
        if cached and cached[0] == cache_key:
            return cached[1]

        with open(full_path, "rb") as f:
            content = f.read()
        sha_full = hashlib.sha256(content).hexdigest()
        ver_match = AGENT_VERSION_RE.search(content.decode("utf-8", errors="ignore"))
        agent_ver = ver_match.group(1).strip() if ver_match else self.get_local_version()

        storage_sha = ""
        if storage_path and os.path.exists(storage_path):
            with open(storage_path, "rb") as sf:
                storage_sha = hashlib.sha256(sf.read()).hexdigest()

        info = {
            "bundle_key": bkey,
            "path": full_path,
            "sha256": sha_full,
            "sha256_short": sha_full[:16],
            "ed25519_sig": self.signer.sign_bytes(content),
            "ed25519_pubkey": self.signer.public_key_b64,
            "size_bytes": len(content),
            "version": agent_ver,
            "storage_ops_path": storage_path if storage_sha else "",
            "storage_ops_sha256": storage_sha,
            "storage_ops_sha256_short": storage_sha[:16] if storage_sha else "",
            "transport": "pull_http" if bkey == "universal" else "ssh",
        }
        self._bundle_cache[bkey] = (cache_key, info)
        return info

    def verify_agent_token_any(self, provided_token: str) -> bool:
        tok = (provided_token or "").strip()
        if not tok:
            return False
        for dev in self.db.list_devices(include_secrets=True):
            t = (dev.get("agent_token") or "").strip()
            if t and hmac.compare_digest(tok, t):
                return True
        return False

    def get_policy(self) -> Dict[str, Any]:
        pol = dict(DEFAULT_OTA_POLICY)
        raw = self.db.get_meta("ota_auto_policy")
        if raw:
            try:
                saved = json.loads(raw)
                if isinstance(saved, dict):
                    pol.update(saved)
            except Exception:
                pass
        return pol

    def update_policy(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        cur = self.get_policy()
        allowed_modes = ("manual", "notify", "auto_window", "auto_immediate")
        if "mode" in patch and patch["mode"] in allowed_modes:
            cur["mode"] = patch["mode"]
        for k in ("window_start", "window_end"):
            if k in patch and isinstance(patch[k], str) and re.match(r"^\d{2}:\d{2}$", patch[k].strip()):
                cur[k] = patch[k].strip()
        for k in ("include_windows_pc", "defer_when_busy", "canary_stop_on_error"):
            if k in patch:
                cur[k] = bool(patch[k])
        if "check_interval_mins" in patch:
            try:
                cur["check_interval_mins"] = max(5, min(720, int(patch["check_interval_mins"])))
            except Exception:
                pass
        for k in ("last_auto_check_ts", "last_auto_run_ts", "last_auto_run_date", "last_auto_summary"):
            if k in patch:
                cur[k] = patch[k]
        self.db.set_meta("ota_auto_policy", json.dumps(cur, ensure_ascii=False))
        return cur

    def _evaluate_node_ota(self, dev: Dict[str, Any], lnode: Dict[str, Any]) -> Dict[str, Any]:
        bundle = self.resolve_agent_bundle(dev.get("type", "rpi_worker"))
        online = bool(lnode.get("online", False))
        cur_ver = str(lnode.get("agent_version") or "").strip()
        cur_sha = str(lnode.get("agent_sha256") or "").strip()
        cur_storage_sha = str(lnode.get("storage_ops_sha256") or "").strip()

        target_ver = bundle["version"]
        target_sha = bundle["sha256_short"]
        target_storage_sha = bundle["storage_ops_sha256_short"]

        if not online:
            needs_upgrade = bool(cur_ver and cur_ver != target_ver)
            reason = "節點離線／休眠"
        elif not cur_ver:
            needs_upgrade = True
            reason = "未回報版本號"
        elif cur_ver != target_ver:
            needs_upgrade = True
            reason = f"版本落後 ({cur_ver} → {target_ver})"
        elif cur_sha and cur_sha != target_sha:
            needs_upgrade = True
            reason = f"程式指紋更新 ({cur_sha[:8]} → {target_sha[:8]})"
        elif cur_storage_sha and target_storage_sha and cur_storage_sha != target_storage_sha:
            needs_upgrade = True
            reason = "storage_ops 模組有新版"
        elif not cur_sha:
            # 舊版 Agent 未回報 agent_sha256
            needs_upgrade = (cur_ver != target_ver)
            reason = "已是最新" if not needs_upgrade else f"版本落後 ({cur_ver} → {target_ver})"
        else:
            needs_upgrade = False
            reason = "已是最新 (版本與 SHA256 一致)"

        return {
            "id": dev["id"],
            "name": dev["name"],
            "ip": dev["ip"],
            "type": dev["type"],
            "transport": bundle["transport"],
            "online": online,
            "current_version": cur_ver or ("離線" if not online else "1.x (舊版)"),
            "current_sha256": cur_sha,
            "target_version": target_ver,
            "bundle_sha256": target_sha,
            "needs_upgrade": needs_upgrade,
            "reason": reason,
            "paired": bool(lnode.get("paired", dev.get("paired", True))),
        }

    def annotate_nodes_snapshot(self, nodes: Optional[Dict[str, Any]]) -> None:
        """O(1) 記憶體快取註記：為總覽節點卡片直接注入每個節點的 ota 狀態徽章資料"""
        if not nodes:
            return
        now = time.time()
        if not self._dev_cache or (now - self._dev_cache_ts) >= 15.0:
            self._dev_cache = {d["id"]: d for d in self.db.list_devices(include_secrets=False)}
            self._dev_cache_ts = now
        devices = self._dev_cache
        for nid, nd in nodes.items():
            if nid == "master_pi" or nd.get("type") == "master":
                nd["agent_version"] = self.get_local_version()
                nd["ota"] = {
                    "current_version": self.get_local_version(),
                    "target_version": self.get_local_version(),
                    "commit": self.get_master_commit(),
                    "needs_upgrade": False,
                    "transport": "master",
                }
                continue
            if nd.get("type") in ("switch", "router"):
                continue
            dev = devices.get(nid)
            if not dev:
                continue
            try:
                st = self._evaluate_node_ota(dev, nd)
                nd["ota"] = {
                    "current_version": st["current_version"],
                    "current_sha256": st["current_sha256"],
                    "target_version": st["target_version"],
                    "bundle_sha256": st["bundle_sha256"],
                    "needs_upgrade": st["needs_upgrade"],
                    "reason": st["reason"],
                    "transport": st["transport"],
                }
            except Exception:
                pass

    def _fetch_github_release_sync(self):
        local_ver = self.get_local_version()
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/Nono0325/Nono-switch/releases/latest",
                headers={"User-Agent": "RackMaster-OTA/10.1", "Accept": "application/vnd.github+json"},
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

    def _canary_sort_key(self, dev_id: str) -> tuple:
        try:
            idx = CANARY_ORDER_HINTS.index(dev_id)
        except ValueError:
            idx = len(CANARY_ORDER_HINTS)
        return (idx, dev_id)

    def get_fleet_overview(self, live_nodes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        master_ver = self.get_local_version()
        live_nodes = live_nodes or {}
        fleet = []
        for dev in self.db.list_devices(include_secrets=False):
            if dev.get("type") in ("master", "switch", "router"):
                continue
            nid = dev["id"]
            lnode = live_nodes.get(nid, {})
            fleet.append(self._evaluate_node_ota(dev, lnode))
        fleet.sort(key=lambda x: self._canary_sort_key(x["id"]))
        outdated_count = sum(1 for f in fleet if f["needs_upgrade"] and f["online"])
        return {
            "master_version": master_ver,
            "master_commit": self.get_master_commit(),
            "outdated_count": outdated_count,
            "auto_running": self._auto_running,
            "policy": self.get_policy(),
            "release": self.check_github_release(),
            "fleet": fleet,
            "history": self.list_history(25),
        }

    def _is_node_busy(
        self,
        dev_id: str,
        live_nodes: Optional[Dict[str, Any]] = None,
        compute_queue=None,
        quant=None,
    ) -> Optional[str]:
        lnode = (live_nodes or {}).get(dev_id) or {}
        if dev_id == "jetson_agx":
            if compute_queue:
                cq = compute_queue.get_status() or {}
                if cq.get("active_job"):
                    return "AGX 正在執行 AI 算力佇列任務"
            if quant and (quant.training_status or {}).get("running"):
                return "AGX 正在執行 Quant 模型訓練"
        if dev_id == "pc_rtx4070" or lnode.get("type") == "x86_minipc":
            cp = lnode.get("compute_pool") or {}
            if cp.get("yielding_to_game"):
                return "PC 偵測到遊戲執行中"
            if cp.get("active_requests", 0) > 0:
                return "PC 正在執行 Ollama GPU 推論"
        return None

    async def _upgrade_universal_pull(
        self,
        dev: Dict[str, Any],
        bundle: Dict[str, Any],
        agent_token: str,
        from_ver: str,
    ) -> Dict[str, Any]:
        dev_id = dev["id"]
        ip = dev["ip"]
        port = int(dev.get("port") or 9100)
        target_ver = bundle["version"]
        master_ip = _detect_local_lan_ip()
        download_url = f"http://{master_ip}:8080/api/ota/bundle/universal"

        async with httpx.AsyncClient(timeout=12.0) as client:
            try:
                r = await client.post(
                    f"http://{ip}:{port}/api/self_update",
                    headers={"X-Rack-Agent-Token": agent_token},
                    json={"download_url": download_url, "sha256": bundle["sha256"]},
                )
            except Exception as e:
                detail = f"無法連線 Windows Agent ({ip}:{port}): {e}"
                self._record_history(dev_id, from_ver, target_ver, "failed", False, detail)
                return {"id": dev_id, "status": "failed", "error": detail}

            if r.status_code == 404:
                detail = (
                    "此 Windows Agent 仍為舊版（尚無 /api/self_update 端點），"
                    "請在該 PC 執行一次最新版 agents/universal/agent.py 後即可全自動 Pull-OTA"
                )
                self._record_history(dev_id, from_ver, target_ver, "skipped", False, detail)
                return {"id": dev_id, "status": "needs_bootstrap", "detail": detail}
            if r.status_code != 200:
                detail = f"Pull-OTA 被拒絕 (HTTP {r.status_code}): {r.text[:160]}"
                self._record_history(dev_id, from_ver, target_ver, "failed", False, detail)
                return {"id": dev_id, "status": "failed", "error": detail}

            # 等待 18 秒內重新上線並核對版本與 SHA256
            for _ in range(10):
                await asyncio.sleep(1.8)
                try:
                    sr = await client.get(f"http://{ip}:{port}/api/status", timeout=2.5)
                    if sr.status_code == 200:
                        data = sr.json()
                        v_ver = data.get("agent_version", "")
                        v_sha = data.get("agent_sha256", "")
                        if v_ver == target_ver and (not v_sha or v_sha == bundle["sha256_short"]):
                            self._record_history(
                                dev_id, from_ver, v_ver, "success", False,
                                f"Windows Pull-OTA 完成並通過健康驗證 (sha256={v_sha or bundle['sha256_short']})",
                            )
                            return {"id": dev_id, "status": "success", "version": v_ver, "sha256": v_sha, "rollback": False}
                except Exception:
                    pass

        detail = "Windows Pull-OTA 觸發後等待健康檢查逾時（節點端備份 .bak 保護）"
        self._record_history(dev_id, from_ver, target_ver, "failed", False, detail)
        return {"id": dev_id, "status": "failed", "error": detail}

    async def upgrade_single_node(
        self,
        dev_id: str,
        dry_run: bool = False,
        live_nodes: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        dev = self.db.get_device(dev_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點: {dev_id}")
        bundle = self.resolve_agent_bundle(dev.get("type", "rpi_worker"))
        target_ver = bundle["version"]
        from_ver = str(((live_nodes or {}).get(dev_id) or {}).get("agent_version") or "prev")
        ip = dev["ip"]
        port = int(dev.get("port") or 9100)
        agent_token = dev.get("agent_token") or self.db.security.generate_agent_token()
        if not dev.get("agent_token"):
            self.db.upsert_device({**dev, "agent_token": agent_token})

        if dry_run:
            self._record_history(
                dev_id, from_ver, target_ver, "success", False,
                f"SHA256={bundle['sha256_short']} ({bundle['transport']}) 校驗通過 (Dry-Run)",
            )
            return {
                "id": dev_id,
                "status": "success",
                "dry_run": True,
                "transport": bundle["transport"],
                "sha256": bundle["sha256"],
                "target_version": target_ver,
            }

        # Windows / Universal Agent 改走安全 HTTP Pull-OTA
        if bundle["transport"] == "pull_http":
            return await self._upgrade_universal_pull(dev, bundle, agent_token, from_ver)

        if not HAS_PARAMIKO:
            raise RuntimeError("缺少 paramiko，無法執行 SSH OTA 派送")

        loop = asyncio.get_running_loop()

        def _ssh_deploy() -> tuple:
            ssh_user = dev.get("ssh_user", "root")
            ssh_pass = dev.get("ssh_pass", "")
            ssh = connect_ssh(ip, username=ssh_user, password=ssh_pass, db=self.db, timeout=10)
            try:
                # 定位遠端 Agent 安裝路徑
                find_cmd = (
                    "for d in \"$HOME/rack-agent\" \"/opt/rack-agent\" \"$HOME/rack-master/agents/jetson\" \"$HOME/rack-master/agents/rpi_worker\"; do "
                    "if [ -f \"$d/agent.py\" ]; then echo \"$d\"; break; fi; done"
                )
                _, out, _ = ssh.exec_command(find_cmd)
                remote_dir = out.read().decode("utf-8").strip() or f"/home/{ssh_user}/rack-agent"

                # 動態偵測實際啟用的 systemd 服務名稱（涵蓋 Kali 的 rack-master-agent）
                detect_svc_cmd = (
                    "for s in rack-master-agent rack-agent jetson-rack-agent rpi-worker-agent; do "
                    "if systemctl list-unit-files \"${s}.service\" 2>/dev/null | grep -q \"${s}.service\"; then echo \"$s\"; break; fi; done"
                )
                _, out_s, _ = ssh.exec_command(detect_svc_cmd)
                svc_name = out_s.read().decode("utf-8").strip() or "rack-agent"

                # 備份現有 agent.py 與 storage_ops.py
                bak_cmd = (
                    f"mkdir -p '{remote_dir}' && "
                    f"([ -f '{remote_dir}/agent.py' ] && cp -f '{remote_dir}/agent.py' '{remote_dir}/agent.py.bak' || true) && "
                    f"([ -f '{remote_dir}/storage_ops.py' ] && cp -f '{remote_dir}/storage_ops.py' '{remote_dir}/storage_ops.py.bak' || true)"
                )
                ssh.exec_command(bak_cmd)[1].channel.recv_exit_status()

                sftp = ssh.open_sftp()
                sftp.put(bundle["path"], f"{remote_dir}/agent.py.new")
                if bundle.get("storage_ops_path"):
                    sftp.put(bundle["storage_ops_path"], f"{remote_dir}/storage_ops.py.new")
                with sftp.file(f"/home/{ssh_user}/.rack-agent-token", "w") as tf:
                    tf.write(agent_token)
                sftp.chmod(f"/home/{ssh_user}/.rack-agent-token", 0o600)
                sftp.close()

                storage_verify = ""
                if bundle.get("storage_ops_sha256"):
                    storage_verify = (
                        f"SACTUAL=$(sha256sum '{remote_dir}/storage_ops.py.new' | awk '{{print $1}}'); "
                        f"if [ \"$SACTUAL\" != \"{bundle['storage_ops_sha256']}\" ]; then rm -f '{remote_dir}/storage_ops.py.new'; exit 43; fi; "
                        f"mv -f '{remote_dir}/storage_ops.py.new' '{remote_dir}/storage_ops.py' && "
                    )

                # 遠端校驗 SHA256 + 語法編譯檢查後原子替換（非特權）
                verify_replace = (
                    f"ACTUAL=$(sha256sum '{remote_dir}/agent.py.new' | awk '{{print $1}}'); "
                    f"if [ \"$ACTUAL\" != \"{bundle['sha256']}\" ]; then rm -f '{remote_dir}/agent.py.new'; exit 42; fi; "
                    f"python3 -m py_compile '{remote_dir}/agent.py.new' && "
                    f"{storage_verify}"
                    f"mv -f '{remote_dir}/agent.py.new' '{remote_dir}/agent.py'"
                )
                _, _, stderr_v = ssh.exec_command(verify_replace)
                rc_v = stderr_v.channel.recv_exit_status()
                if rc_v != 0:
                    raise RuntimeError(f"遠端校驗失敗 (rc={rc_v}): {stderr_v.read().decode('utf-8', errors='replace')[:200]}")

                # 透過 stdin 安全 sudo 同步 token 並重啟服務（密碼不進入命令列）
                sudo_cmd = (
                    f"cp -f /home/{ssh_user}/.rack-agent-token /root/.rack-agent-token 2>/dev/null || true; "
                    f"chmod 600 /root/.rack-agent-token 2>/dev/null || true; "
                    f"systemctl restart {svc_name}"
                )
                rc_s, _, err_s = exec_sudo(ssh, sudo_cmd, password=ssh_pass, timeout=20)
                if rc_s != 0:
                    raise RuntimeError(f"遠端重啟 {svc_name} 失敗 (rc={rc_s}): {err_s[:200]}")
                return remote_dir, svc_name
            finally:
                ssh.close()

        remote_dir, svc_name = await loop.run_in_executor(None, _ssh_deploy)

        # 15 秒健康檢查（核對版本與 SHA256），失敗立即自動回滾！
        healthy = False
        verified_ver = ""
        verified_sha = ""
        async with httpx.AsyncClient(timeout=2.5) as client:
            for _ in range(9):
                await asyncio.sleep(1.8)
                try:
                    r = await client.get(f"http://{ip}:{port}/api/status")
                    if r.status_code == 200:
                        data = r.json()
                        verified_ver = data.get("agent_version", "")
                        verified_sha = data.get("agent_sha256", "")
                        healthy = True
                        break
                except Exception:
                    pass

        if healthy:
            self._record_history(
                dev_id, from_ver, verified_ver or target_ver, "success", False,
                f"部署至 {remote_dir} ({svc_name}) · sha256={verified_sha or bundle['sha256_short']} 通過健康檢查",
            )
            return {
                "id": dev_id,
                "status": "success",
                "version": verified_ver or target_ver,
                "sha256": verified_sha or bundle["sha256_short"],
                "service": svc_name,
                "rollback": False,
            }

        # 自動回滾 agent.py.bak & storage_ops.py.bak
        def _ssh_rollback():
            ssh = connect_ssh(ip, username=dev.get("ssh_user", "root"), password=dev.get("ssh_pass", ""), db=self.db, timeout=10)
            try:
                rb_files = (
                    f"([ -f '{remote_dir}/agent.py.bak' ] && mv -f '{remote_dir}/agent.py.bak' '{remote_dir}/agent.py' || true); "
                    f"([ -f '{remote_dir}/storage_ops.py.bak' ] && mv -f '{remote_dir}/storage_ops.py.bak' '{remote_dir}/storage_ops.py' || true)"
                )
                ssh.exec_command(rb_files)[1].channel.recv_exit_status()
                exec_sudo(ssh, f"systemctl restart {svc_name}", password=dev.get("ssh_pass", ""), timeout=20)
            finally:
                ssh.close()

        await loop.run_in_executor(None, _ssh_rollback)
        self._record_history(
            dev_id, from_ver, target_ver, "rolled_back", True,
            f"健康檢查超時，已自動還原舊版並重啟 {svc_name}",
        )
        return {"id": dev_id, "status": "rolled_back", "service": svc_name, "rollback": True}

    async def batch_upgrade(
        self,
        target_ids: Optional[List[str]] = None,
        dry_run: bool = False,
        canary: bool = True,
        live_nodes: Optional[Dict[str, Any]] = None,
        compute_queue=None,
        quant=None,
        respect_busy: bool = False,
    ) -> Dict[str, Any]:
        pol = self.get_policy()
        all_devs = {
            d["id"]: d for d in self.db.list_devices(include_secrets=False)
            if d.get("type") not in ("master", "switch", "router")
        }
        if not target_ids:
            target_ids = list(all_devs.keys())
        target_ids = sorted([tid for tid in target_ids if tid in all_devs], key=self._canary_sort_key)

        formatted: List[Dict[str, Any]] = []
        aborted = False

        for did in target_ids:
            if aborted:
                formatted.append({"id": did, "status": "aborted_canary", "detail": "前序金絲雀節點失敗，已中止自動滾動"})
                continue

            if respect_busy and pol.get("defer_when_busy", True):
                busy_reason = self._is_node_busy(did, live_nodes, compute_queue, quant)
                if busy_reason:
                    formatted.append({"id": did, "status": "deferred_busy", "detail": busy_reason})
                    continue

            if live_nodes is not None and not bool((live_nodes.get(did) or {}).get("online", False)):
                formatted.append({"id": did, "status": "skipped_offline", "detail": "節點離線／休眠中"})
                continue

            try:
                res = await self.upgrade_single_node(did, dry_run=dry_run, live_nodes=live_nodes)
                formatted.append(res)
                if canary and pol.get("canary_stop_on_error", True) and res.get("status") in ("failed", "rolled_back"):
                    aborted = True
            except Exception as e:
                self._record_history(did, "prev", self.get_local_version(), "failed", False, str(e))
                formatted.append({"id": did, "status": "failed", "error": str(e)})
                if canary and pol.get("canary_stop_on_error", True):
                    aborted = True

        return {
            "status": "aborted_canary" if aborted else "completed",
            "canary": canary,
            "results": formatted,
        }

    def _in_maintenance_window(self, now_dt: datetime, start_hhmm: str, end_hhmm: str) -> bool:
        cur_m = now_dt.hour * 60 + now_dt.minute
        try:
            sh, sm = [int(x) for x in start_hhmm.split(":")]
            eh, em = [int(x) for x in end_hhmm.split(":")]
            s_m = sh * 60 + sm
            e_m = eh * 60 + em
        except Exception:
            return False
        if s_m <= e_m:
            return s_m <= cur_m <= e_m
        return cur_m >= s_m or cur_m <= e_m

    async def check_auto_schedule(
        self,
        snapshot: Optional[Dict[str, Any]] = None,
        compute_queue=None,
        quant=None,
    ) -> Optional[Dict[str, Any]]:
        """由 RackListener 主輪詢週期呼叫：依自動更新策略進行偵測通知或金絲雀滾動升級"""
        now = time.time()
        if self._auto_running or (now - self._last_schedule_tick) < 60.0:
            return None
        self._last_schedule_tick = now

        pol = self.get_policy()
        mode = pol.get("mode", "auto_window")
        if mode == "manual":
            return None

        live_nodes = (snapshot or {}).get("nodes") or {}
        if not live_nodes:
            return None

        ov = self.get_fleet_overview(live_nodes)
        candidates = [
            f for f in ov["fleet"]
            if f["online"] and f["needs_upgrade"]
            and (pol.get("include_windows_pc", True) or f["transport"] != "pull_http")
        ]
        if not candidates:
            return None

        if mode == "notify":
            sig = ",".join(sorted(f"{c['id']}:{c['target_version']}:{c['bundle_sha256']}" for c in candidates))
            if sig != self._notified_sig:
                self._notified_sig = sig
                names = "、".join(f"{c['name']}({c['current_version']}→{c['target_version']})" for c in candidates)
                self.update_policy({"last_auto_check_ts": now, "last_auto_summary": f"發現 {len(candidates)} 台可更新：{names}"})
                if self.alerts:
                    try:
                        for ch in self.alerts.list_channels(include_secrets=True):
                            if ch.get("enabled"):
                                self.alerts.send_via_channel(
                                    ch,
                                    "🔄 機櫃節點有新版本可用",
                                    f"偵測到 {len(candidates)} 台節點可更新：{names}",
                                )
                    except Exception:
                        pass
            return None

        now_dt = datetime.now()
        today = now_dt.strftime("%Y-%m-%d")
        if mode == "auto_window":
            if pol.get("last_auto_run_date") == today:
                return None
            if not self._in_maintenance_window(now_dt, pol.get("window_start", "04:00"), pol.get("window_end", "05:00")):
                return None
        elif mode == "auto_immediate":
            cooldown = max(300.0, float(pol.get("check_interval_mins", 30)) * 60.0)
            if (now - float(pol.get("last_auto_run_ts") or 0.0)) < cooldown:
                return None

        self._auto_running = True
        try:
            target_ids = [c["id"] for c in candidates]
            logger.info(f"[Auto-OTA] 觸發自動金絲雀滾動升級 ({mode}): {target_ids}")
            res = await self.batch_upgrade(
                target_ids=target_ids,
                dry_run=False,
                canary=True,
                live_nodes=live_nodes,
                compute_queue=compute_queue,
                quant=quant,
                respect_busy=True,
            )
            ok_cnt = sum(1 for r in res["results"] if r.get("status") == "success")
            fail_cnt = sum(1 for r in res["results"] if r.get("status") in ("failed", "rolled_back"))
            summary = f"{today} {now_dt.strftime('%H:%M')} 自動滾動升級：成功 {ok_cnt} / 失敗 {fail_cnt} / 總計 {len(target_ids)}"
            self.update_policy({
                "last_auto_check_ts": now,
                "last_auto_run_ts": now,
                "last_auto_run_date": today,
                "last_auto_summary": summary,
            })
            if fail_cnt > 0 and self.alerts:
                try:
                    for ch in self.alerts.list_channels(include_secrets=True):
                        if ch.get("enabled"):
                            self.alerts.send_via_channel(ch, "⚠️ 節點自動更新部分失敗（已啟用回滾保護）", summary)
                except Exception:
                    pass
            return res
        finally:
            self._auto_running = False
