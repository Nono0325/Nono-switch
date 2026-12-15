# ==============================================================================
#  Rack Master v3.2 - 輕量跨機 Docker 容器管理中心 (ClusterDockerService)
#  對標 Portainer / CasaOS：免開 SSH 即時檢視全機櫃容器狀態、日誌與一鍵啟停/重啟
# ==============================================================================

import re
import json
import time
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.DockerFleet")

CONTAINER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
ALLOWED_ACTIONS = {"start", "stop", "restart"}


def validate_container_name(name: str) -> str:
    clean = (name or "").strip()
    if not CONTAINER_NAME_RE.match(clean):
        raise ValueError(f"不合法的容器名稱：{name}")
    return clean


class ClusterDockerService:
    """透過 SQLite 加密 SSH 憑證跨機管理 Jetson Nano / Pi 4 HA 等節點的 Docker 容器"""

    def __init__(self, db: DatabaseManager, cache_ttl_secs: float = 30.0):
        self.db = db
        self.cache_ttl_secs = cache_ttl_secs
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_ts: float = 0.0
        self._refreshing: bool = False

    def _exec_docker(self, dev: Dict[str, Any], docker_args: str, timeout: int = 12) -> tuple:
        if not HAS_PARAMIKO:
            raise RuntimeError("主控端未安裝 paramiko")
        ip = dev.get("ip")
        user = dev.get("ssh_user") or "root"
        pw = dev.get("ssh_pass") or ""
        if not ip or not pw:
            raise ValueError(f"節點 {dev.get('id')} 未設定 SSH 憑證")

        from core.ssh_security import create_hardened_ssh_client
        ssh = create_hardened_ssh_client(db=self.db)
        try:
            ssh.connect(ip, username=user, password=pw, timeout=6)
            # 先嘗試直接執行 docker；若權限不足則透過 stdin 傳入 sudo 密碼執行
            cmd = f"docker {docker_args}"
            _, stdout, stderr = ssh.exec_command(cmd, timeout=timeout)
            rc = stdout.channel.recv_exit_status()
            out = stdout.read().decode("utf-8", errors="ignore")
            err = stderr.read().decode("utf-8", errors="ignore")
            if rc != 0 and ("permission denied" in err.lower() or "got permission denied" in err.lower()):
                stdin, stdout, stderr = ssh.exec_command(f"sudo -S -p '' docker {docker_args}", timeout=timeout)
                stdin.write(pw + "\n")
                stdin.flush()
                rc = stdout.channel.recv_exit_status()
                out = stdout.read().decode("utf-8", errors="ignore")
                err = stderr.read().decode("utf-8", errors="ignore")
            return rc, out, err
        finally:
            try:
                ssh.close()
            except Exception:
                pass

    def _probe_node(self, dev: Dict[str, Any]) -> Dict[str, Any]:
        nid = dev["id"]
        node_info = {
            "device_id": nid,
            "device_name": dev.get("name") or nid,
            "ip": dev.get("ip") or "",
            "docker_available": False,
            "containers": [],
            "error": "",
        }
        try:
            rc, out, err = self._exec_docker(dev, "ps -a --format '{{json .}}'", timeout=8)
            if rc != 0:
                node_info["error"] = (err or out).strip()[:120]
                return node_info
            node_info["docker_available"] = True
            stats_map: Dict[str, Dict[str, str]] = {}
            try:
                rc_s, out_s, _ = self._exec_docker(dev, "stats --no-stream --format '{{json .}}'", timeout=6)
                if rc_s == 0:
                    for sline in out_s.splitlines():
                        sline = sline.strip()
                        if not sline:
                            continue
                        try:
                            sobj = json.loads(sline)
                            sname = str(sobj.get("Name") or "")
                            if sname:
                                stats_map[sname] = {
                                    "cpu_pct": str(sobj.get("CPUPerc") or "0.0%"),
                                    "mem_usage": str(sobj.get("MemUsage") or "--"),
                                    "mem_pct": str(sobj.get("MemPerc") or "0.0%"),
                                    "net_io": str(sobj.get("NetIO") or "--"),
                                }
                        except Exception:
                            continue
            except Exception:
                pass

            containers = []
            for line in out.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    state = str(obj.get("State") or "").lower()
                    status_str = str(obj.get("Status") or "")
                    if not state:
                        state = "running" if status_str.lower().startswith("up") else "exited"
                    cname_item = str(obj.get("Names") or "")
                    st_m = stats_map.get(cname_item) or {}
                    containers.append({
                        "id": str(obj.get("ID") or "")[:12],
                        "name": cname_item,
                        "image": str(obj.get("Image") or ""),
                        "state": state,
                        "status": status_str,
                        "ports": str(obj.get("Ports") or ""),
                        "running_for": str(obj.get("RunningFor") or ""),
                        "cpu_pct": st_m.get("cpu_pct", "--"),
                        "mem_usage": st_m.get("mem_usage", "--"),
                        "mem_pct": st_m.get("mem_pct", "--"),
                        "net_io": st_m.get("net_io", "--"),
                        "device_id": nid,
                        "device_name": node_info["device_name"],
                        "ip": node_info["ip"],
                    })
                except Exception:
                    continue
            node_info["containers"] = containers
        except Exception as e:
            node_info["error"] = str(e)[:120]
        return node_info

    def _probe_fleet_now(self) -> Dict[str, Any]:
        try:
            devices = self.db.list_devices(include_secrets=True)
            candidates = [
                d for d in devices
                if d.get("type") not in ("switch", "router", "master", "x86_minipc")
                and d.get("ip") and d.get("ssh_pass")
            ]

            nodes_out: List[Dict[str, Any]] = []
            if candidates:
                with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as ex:
                    nodes_out = list(ex.map(self._probe_node, candidates))

            all_containers = []
            for n in nodes_out:
                all_containers.extend(n.get("containers") or [])

            running_cnt = sum(1 for c in all_containers if c.get("state") == "running")
            result = {
                "updated_at": time.time(),
                "total_containers": len(all_containers),
                "running_containers": running_cnt,
                "nodes": nodes_out,
                "containers": all_containers,
            }
            self._cache = result
            self._cache_ts = time.time()
            return result
        finally:
            self._refreshing = False

    def list_fleet(self, force_refresh: bool = False) -> Dict[str, Any]:
        """並行掃描機櫃中所有配置 SSH 的運算節點，具備 30 秒 SWR 背景快取（秒開零卡頓）"""
        now = time.time()
        if not force_refresh and self._cache is not None:
            if (now - self._cache_ts) >= self.cache_ttl_secs and not self._refreshing:
                self._refreshing = True
                threading.Thread(target=self._probe_fleet_now, daemon=True).start()
            return self._cache
        return self._probe_fleet_now()

    def container_action(self, device_id: str, container_name: str, action: str) -> Dict[str, Any]:
        """安全執行容器 start / stop / restart（嚴格白名單檢核防指令注入）"""
        act = (action or "").strip().lower()
        if act not in ALLOWED_ACTIONS:
            raise ValueError(f"不支援的容器操作：{action}（僅支援 start / stop / restart）")
        cname = validate_container_name(container_name)

        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點：{device_id}")

        rc, out, err = self._exec_docker(dev, f"{act} {cname}", timeout=30)
        self._cache = None  # 立即清除快取
        if rc != 0:
            raise RuntimeError(f"容器 {cname} 執行 {act} 失敗：{(err or out).strip()[:200]}")
        return {
            "status": "success",
            "device_id": device_id,
            "container": cname,
            "action": act,
            "message": f"已在 {dev.get('name') or device_id} 對容器 {cname} 執行 {act}",
        }

    def get_container_logs(self, device_id: str, container_name: str, tail: int = 80) -> Dict[str, Any]:
        """安全讀取容器最新 N 行日誌"""
        cname = validate_container_name(container_name)
        tail_n = max(10, min(300, int(tail)))
        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點：{device_id}")

        rc, out, err = self._exec_docker(dev, f"logs --tail {tail_n} {cname}", timeout=12)
        combined = (out + ("\n" + err if err else "")).strip()
        return {
            "device_id": device_id,
            "container": cname,
            "tail": tail_n,
            "logs": combined[-12000:],
        }

    def pull_container_image(self, device_id: str, container_name: str) -> Dict[str, Any]:
        """v4.3 拉取容器最新映像檔（安全檢查映像名稱防注入）"""
        cname = validate_container_name(container_name)
        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點：{device_id}")
        rc, img_out, err = self._exec_docker(dev, f"inspect --format '{{{{.Config.Image}}}}' {cname}", timeout=10)
        if rc != 0 or not img_out.strip():
            raise RuntimeError(f"無法查詢容器 {cname} 映像檔：{(err or img_out).strip()[:160]}")
        image = img_out.strip().splitlines()[0].strip()
        if not re.match(r"^[a-zA-Z0-9._/:@-]{2,180}$", image):
            raise ValueError(f"映像檔名稱不合法：{image}")
        rc2, out2, err2 = self._exec_docker(dev, f"pull {image}", timeout=120)
        if rc2 != 0:
            raise RuntimeError(f"拉取映像檔 {image} 失敗：{(err2 or out2).strip()[:200]}")
        return {
            "status": "pulled",
            "device_id": device_id,
            "container": cname,
            "image": image,
            "message": f"已完成拉取最新映像檔 {image}",
        }

    # ------------------------------------------------------------------
    #  S4: 跨機容器安全升級與自動回滾 (Safe Upgrade + Auto-Rollback)
    # ------------------------------------------------------------------
    def _build_docker_run_args(self, cname: str, img: str, insp: Dict[str, Any]) -> str:
        """從 docker inspect JSON 安全重組 docker run 參數（使用 shlex.quote 防注入）"""
        import shlex
        cfg = insp.get("Config") or {}
        hc = insp.get("HostConfig") or {}
        parts = ["run", "-d", "--name", shlex.quote(cname)]

        rp = (hc.get("RestartPolicy") or {}).get("Name") or "unless-stopped"
        if rp and rp != "no":
            parts.extend(["--restart", shlex.quote(rp)])

        net_mode = hc.get("NetworkMode") or ""
        if net_mode and net_mode not in ("default", "bridge"):
            parts.extend(["--network", shlex.quote(net_mode)])

        if hc.get("Privileged"):
            parts.append("--privileged")

        # Port bindings (non-host network)
        if net_mode != "host":
            for cport, bindings in (hc.get("PortBindings") or {}).items():
                for b in (bindings or []):
                    hp = b.get("HostPort") or ""
                    hip = b.get("HostIp") or ""
                    if hp:
                        spec = f"{hip}:{hp}:{cport}" if hip and hip != "0.0.0.0" else f"{hp}:{cport}"
                        parts.extend(["-p", shlex.quote(spec)])

        # Mounts (bind & volume)
        for m in (insp.get("Mounts") or []):
            mtype = m.get("Type")
            dst = m.get("Destination") or ""
            if not dst:
                continue
            ro = ":ro" if not m.get("RW", True) else ""
            if mtype == "bind" and m.get("Source"):
                parts.extend(["-v", shlex.quote(f"{m['Source']}:{dst}{ro}")])
            elif mtype == "volume" and m.get("Name"):
                parts.extend(["-v", shlex.quote(f"{m['Name']}:{dst}{ro}")])

        # Env vars (跳過純容器預設 PATH)
        for ev in (cfg.get("Env") or []):
            if ev.startswith("PATH="):
                continue
            parts.extend(["-e", shlex.quote(ev)])

        parts.append(shlex.quote(img))

        # 保留自訂 Cmd（如 rustdesk hbbs -k _）
        for arg in (cfg.get("Cmd") or []):
            parts.append(shlex.quote(str(arg)))
        return " ".join(parts)

    def safe_upgrade_container(self, device_id: str, container_name: str) -> Dict[str, Any]:
        """先打 rack-rollback 快照標籤 -> 拉取新版 -> 驗證健康；若啟動失敗自動回滾！"""
        cname = validate_container_name(container_name)
        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點：{device_id}")

        rc, raw_insp, err = self._exec_docker(dev, f"inspect {cname}", timeout=15)
        if rc != 0 or not raw_insp.strip():
            raise RuntimeError(f"無法讀取容器組態：{(err or raw_insp).strip()[:160]}")
        insp = json.loads(raw_insp)[0]
        image = str((insp.get("Config") or {}).get("Image") or "").strip()
        old_img_id = str(insp.get("Image") or "").strip()
        if not re.match(r"^[a-zA-Z0-9._/:@-]{2,180}$", image):
            raise ValueError(f"映像檔名稱不合法：{image}")

        # 1. 建立本地安全回滾標籤 rack-rollback:<cname>
        rollback_tag = f"rack-rollback:{cname.lower()}"
        self._exec_docker(dev, f"tag {old_img_id} {rollback_tag}", timeout=15)

        # 2. 拉取最新映像檔並比對 Digest / Image ID
        rc_p, out_p, err_p = self._exec_docker(dev, f"pull {image}", timeout=180)
        if rc_p != 0:
            raise RuntimeError(f"拉取新映像檔失敗：{(err_p or out_p).strip()[:200]}")

        rc_id, new_img_id, _ = self._exec_docker(dev, f"image inspect --format '{{{{.Id}}}}' {image}", timeout=10)
        new_img_id = new_img_id.strip()
        if new_img_id and new_img_id == old_img_id:
            return {
                "status": "up_to_date",
                "upgraded": False,
                "rolled_back": False,
                "rollback_tag": rollback_tag,
                "message": f"容器 {cname} ({image}) 已是最新版本，無需重建！",
            }

        # 3. 停用舊容器並更名為安全備份容器 -> 以新版映像重建
        bak_name = f"{cname}-rmbak"
        self._exec_docker(dev, f"rm -f {bak_name}", timeout=10)
        self._exec_docker(dev, f"stop {cname}", timeout=25)
        rc_rn, _, err_rn = self._exec_docker(dev, f"rename {cname} {bak_name}", timeout=10)
        if rc_rn != 0:
            self._exec_docker(dev, f"start {cname}", timeout=20)
            raise RuntimeError(f"備份舊容器失敗，已恢復原容器：{err_rn[:150]}")

        run_args = self._build_docker_run_args(cname, image, insp)
        rc_run, out_run, err_run = self._exec_docker(dev, run_args, timeout=45)

        # 4. 等待 6 秒驗證新容器是否穩定運行；失敗則自動秒級回滾！
        healthy = False
        if rc_run == 0:
            time.sleep(6.0)
            rc_st, st_out, _ = self._exec_docker(dev, f"inspect --format '{{{{.State.Running}}}}' {cname}", timeout=10)
            healthy = (rc_st == 0 and st_out.strip().lower() == "true")

        if not healthy:
            self._exec_docker(dev, f"rm -f {cname}", timeout=15)
            self._exec_docker(dev, f"rename {bak_name} {cname}", timeout=10)
            self._exec_docker(dev, f"start {cname}", timeout=25)
            self._cache = None
            return {
                "status": "rolled_back",
                "upgraded": False,
                "rolled_back": True,
                "rollback_tag": rollback_tag,
                "message": f"⚠️ 新版 {cname} 啟動異常，已自動秒級回滾至原版容器！({(err_run or out_run).strip()[:120]})",
            }

        self._exec_docker(dev, f"rm -f {bak_name}", timeout=15)
        self._cache = None
        return {
            "status": "upgraded",
            "upgraded": True,
            "rolled_back": False,
            "rollback_tag": rollback_tag,
            "message": f"✅ 容器 {cname} 已平滑升級至最新 {image} 並驗證運行正常（已保留回滾快照 {rollback_tag}）",
        }

    def rollback_container(self, device_id: str, container_name: str) -> Dict[str, Any]:
        """一鍵手動回滾容器至上次升級前保留的 rack-rollback:<name> 映像檔"""
        cname = validate_container_name(container_name)
        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點：{device_id}")

        rollback_tag = f"rack-rollback:{cname.lower()}"
        rc_chk, _, _ = self._exec_docker(dev, f"image inspect {rollback_tag}", timeout=10)
        if rc_chk != 0:
            raise RuntimeError(f"找不到 {cname} 的回滾映像快照 ({rollback_tag})，請先執行過一次安全升級")

        rc, raw_insp, err = self._exec_docker(dev, f"inspect {cname}", timeout=15)
        if rc != 0:
            raise RuntimeError(f"讀取容器組態失敗：{err[:140]}")
        insp = json.loads(raw_insp)[0]

        self._exec_docker(dev, f"stop {cname}", timeout=25)
        self._exec_docker(dev, f"rm -f {cname}", timeout=15)
        run_args = self._build_docker_run_args(cname, rollback_tag, insp)
        rc_run, out_run, err_run = self._exec_docker(dev, run_args, timeout=45)
        self._cache = None
        if rc_run != 0:
            raise RuntimeError(f"回滾啟動失敗：{(err_run or out_run).strip()[:180]}")
        return {
            "status": "rolled_back",
            "device_id": device_id,
            "container": cname,
            "message": f"↩️ 已將容器 {cname} 成功回滾至快照 {rollback_tag} 並啟動！",
        }
