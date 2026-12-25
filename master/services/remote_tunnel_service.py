# ==============================================================================
#  Rack Master - 內建外網節點反向加密通道 (WSS Reverse Tunnel + TCP Multiplexer)
#  免第三方 VPN、免管理員權限、透過 HTTPS/WSS 443 埠穿透校園/企業 NAT，
#  將遠端電腦的 Agent (:9100)、Ollama 算力池 (:11434) 與自訂服務無縫併入主控機櫃。
# ==============================================================================

import io
import os
import re
import json
import time
import hmac
import base64
import hashlib
import secrets
import zipfile
import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("RackMaster.RemoteTunnel")

META_KEY = "rack_remote_tunnels_v1"
AGENT_PORT_MIN = 19100
AGENT_PORT_MAX = 19199
OLLAMA_PORT_MIN = 19400
OLLAMA_PORT_MAX = 19499
EXTRA_PORT_MIN = 19500
EXTRA_PORT_MAX = 19699
MAX_STREAMS_PER_NODE = 64
MAX_FRAME_BYTES = 131072
NODE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,48}$")


def _sha256_hex(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _to_ws_url(public_url: str) -> str:
    u = (public_url or "").strip().rstrip("/")
    if not u:
        return ""
    if u.startswith("https://"):
        base = "wss://" + u[len("https://"):]
    elif u.startswith("http://"):
        base = "ws://" + u[len("http://"):]
    elif u.startswith(("wss://", "ws://")):
        base = u
    else:
        base = "wss://" + u
    if not base.endswith("/api/tunnel/ws"):
        base = base + "/api/tunnel/ws"
    return base


class _TunnelSession:
    """單一遠端節點的 WSS 反向多工連線與本機迴路代理管理器"""

    def __init__(self, node_id: str, websocket: Any, forward_map: Dict[int, int]):
        self.node_id = node_id
        self.ws = websocket
        # local_port -> remote_port
        self.forward_map = dict(forward_map)
        self.send_lock = asyncio.Lock()
        self.streams: Dict[int, asyncio.StreamWriter] = {}
        self.stream_ready: Dict[int, asyncio.Event] = {}
        self.stream_ok: Dict[int, bool] = {}
        self.servers: List[asyncio.AbstractServer] = []
        self._next_sid = 1
        self.closed = False
        self.connected_at = time.time()
        self.last_pong_at = time.time()
        self.bytes_rx = 0
        self.bytes_tx = 0

    async def send_msg(self, obj: Dict[str, Any]) -> None:
        if self.closed:
            return
        raw = json.dumps(obj, separators=(",", ":"))
        async with self.send_lock:
            if not self.closed:
                await self.ws.send_text(raw)

    async def start_proxies(self) -> List[int]:
        bound: List[int] = []
        for local_port, remote_port in self.forward_map.items():
            async def _on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, rport=remote_port):
                await self._handle_local_tcp(reader, writer, rport)

            srv = await asyncio.start_server(_on_client, host="127.0.0.1", port=int(local_port))
            self.servers.append(srv)
            bound.append(int(local_port))
        return bound

    async def _handle_local_tcp(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        remote_port: int,
    ) -> None:
        if len(self.streams) >= MAX_STREAMS_PER_NODE:
            try:
                writer.close()
            except Exception:
                pass
            return
        sid = self._next_sid
        self._next_sid += 1
        ev = asyncio.Event()
        self.streams[sid] = writer
        self.stream_ready[sid] = ev
        self.stream_ok[sid] = False
        try:
            await self.send_msg({"t": "open", "sid": sid, "port": int(remote_port)})
            try:
                await asyncio.wait_for(ev.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                return
            if not self.stream_ok.get(sid):
                return
            while not self.closed:
                chunk = await reader.read(32768)
                if not chunk:
                    break
                self.bytes_tx += len(chunk)
                await self.send_msg({
                    "t": "data",
                    "sid": sid,
                    "b": base64.b64encode(chunk).decode("ascii"),
                })
        except Exception:
            pass
        finally:
            self.streams.pop(sid, None)
            self.stream_ready.pop(sid, None)
            self.stream_ok.pop(sid, None)
            try:
                writer.close()
            except Exception:
                pass
            if not self.closed:
                try:
                    await self.send_msg({"t": "close", "sid": sid})
                except Exception:
                    pass

    async def dispatch_incoming(self, msg: Dict[str, Any]) -> None:
        t = msg.get("t")
        if t == "pong":
            self.last_pong_at = time.time()
            return
        if t == "ping":
            await self.send_msg({"t": "pong"})
            return
        sid = msg.get("sid")
        if sid is None:
            return
        sid = int(sid)
        if t == "opened":
            self.stream_ok[sid] = True
            ev = self.stream_ready.get(sid)
            if ev:
                ev.set()
        elif t == "data":
            w = self.streams.get(sid)
            b64 = msg.get("b") or ""
            if w is not None and b64:
                try:
                    raw = base64.b64decode(b64)
                    self.bytes_rx += len(raw)
                    w.write(raw)
                    await w.drain()
                except Exception:
                    self._close_stream(sid)
        elif t == "close":
            ev = self.stream_ready.get(sid)
            if ev and not ev.is_set():
                self.stream_ok[sid] = False
                ev.set()
            self._close_stream(sid)

    def _close_stream(self, sid: int) -> None:
        w = self.streams.pop(sid, None)
        if w is not None:
            try:
                w.close()
            except Exception:
                pass

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for ev in list(self.stream_ready.values()):
            ev.set()
        for sid in list(self.streams.keys()):
            self._close_stream(sid)
        for srv in self.servers:
            try:
                srv.close()
                await srv.wait_closed()
            except Exception:
                pass
        self.servers.clear()


class RemoteTunnelService:
    """管理外網反向加密通道節點、憑證簽發、WSS 多工代理與一鍵客戶端下載封包"""

    def __init__(self, db, registry, repo_root: Optional[str] = None):
        self.db = db
        self.registry = registry
        self.repo_root = repo_root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self._sessions: Dict[str, _TunnelSession] = {}

    def _load_nodes(self) -> Dict[str, Dict[str, Any]]:
        raw = self.db.get_meta(META_KEY)
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_nodes(self, nodes: Dict[str, Dict[str, Any]]) -> None:
        self.db.set_meta(META_KEY, json.dumps(nodes, ensure_ascii=False))

    def _alloc_port(self, nodes: Dict[str, Dict[str, Any]], key: str, low: int, high: int) -> int:
        used = set()
        for n in nodes.values():
            if n.get(key):
                used.add(int(n[key]))
            for ep in (n.get("extra_ports") or []):
                if ep.get("local_port"):
                    used.add(int(ep["local_port"]))
        for p in range(low, high + 1):
            if p not in used:
                return p
        raise RuntimeError(f"可用通道埠位已滿 ({low}-{high})")

    def _sanitize_extra_ports(self, nodes: Dict[str, Dict[str, Any]], raw_ports: Any) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not isinstance(raw_ports, list):
            return out
        used_extra = set()
        for n in nodes.values():
            for ep in (n.get("extra_ports") or []):
                if ep.get("local_port"):
                    used_extra.add(int(ep["local_port"]))
        for item in raw_ports[:8]:
            if not isinstance(item, dict):
                continue
            try:
                rport = int(item.get("remote_port") or 0)
            except Exception:
                continue
            if rport < 1 or rport > 65535 or rport in (9100, 11434):
                continue
            name = str(item.get("name") or f"Port {rport}").strip()[:32]
            lport = None
            for cand in range(EXTRA_PORT_MIN, EXTRA_PORT_MAX + 1):
                if cand not in used_extra:
                    lport = cand
                    used_extra.add(cand)
                    break
            if lport is None:
                break
            out.append({"name": name, "remote_port": rport, "local_port": lport})
        return out

    def list_nodes(self) -> List[Dict[str, Any]]:
        nodes = self._load_nodes()
        out = []
        for nid, cfg in nodes.items():
            sess = self._sessions.get(nid)
            connected = bool(sess and not sess.closed)
            out.append({
                "node_id": nid,
                "name": cfg.get("name") or nid,
                "public_url": cfg.get("public_url") or "",
                "agent_proxy_port": int(cfg.get("agent_proxy_port") or 0),
                "ollama_proxy_port": int(cfg.get("ollama_proxy_port") or 0),
                "extra_ports": cfg.get("extra_ports") or [],
                "auto_join_compute": bool(cfg.get("auto_join_compute", True)),
                "has_cf_access": bool(cfg.get("cf_client_id") and cfg.get("cf_client_secret_enc")),
                "cf_client_id": cfg.get("cf_client_id") or "",
                "enabled": bool(cfg.get("enabled", True)),
                "connected": connected,
                "remote_ip": cfg.get("remote_ip") or "",
                "hostname": cfg.get("hostname") or "",
                "created_at": cfg.get("created_at") or 0,
                "last_seen_at": cfg.get("last_seen_at") or 0,
                "bytes_rx": sess.bytes_rx if connected else 0,
                "bytes_tx": sess.bytes_tx if connected else 0,
                "active_streams": len(sess.streams) if connected else 0,
            })
        out.sort(key=lambda x: x.get("created_at", 0), reverse=True)
        return out

    def create_node(self, payload: Dict[str, Any], default_public_url: str = "") -> Dict[str, Any]:
        nodes = self._load_nodes()
        name = str(payload.get("name") or "").strip()[:40]
        if not name:
            raise ValueError("請輸入遠端節點名稱（例如：學校電腦）")

        raw_id = str(payload.get("node_id") or "").strip()
        if raw_id:
            if not NODE_ID_RE.match(raw_id):
                raise ValueError("節點 ID 僅限英數字、底線與連字號（3-48 字元）")
            node_id = raw_id
        else:
            node_id = f"remote_{secrets.token_hex(4)}"

        if node_id in nodes:
            raise ValueError(f"遠端節點 ID {node_id} 已存在")

        public_url = str(payload.get("public_url") or default_public_url or "").strip().rstrip("/")
        if not public_url:
            raise ValueError("請填寫主控台外網網址（例如 https://your-domain.example）")

        agent_proxy_port = self._alloc_port(nodes, "agent_proxy_port", AGENT_PORT_MIN, AGENT_PORT_MAX)
        ollama_proxy_port = self._alloc_port(nodes, "ollama_proxy_port", OLLAMA_PORT_MIN, OLLAMA_PORT_MAX)
        extra_ports = self._sanitize_extra_ports(nodes, payload.get("extra_ports"))

        token = secrets.token_urlsafe(32)
        cf_id = str(payload.get("cf_client_id") or "").strip()[:128]
        cf_sec = str(payload.get("cf_client_secret") or "").strip()[:256]

        rec = {
            "node_id": node_id,
            "name": name,
            "public_url": public_url,
            "agent_proxy_port": agent_proxy_port,
            "ollama_proxy_port": ollama_proxy_port,
            "extra_ports": extra_ports,
            "auto_join_compute": bool(payload.get("auto_join_compute", True)),
            "token_hash": _sha256_hex(token),
            "token_enc": self.db.security.encrypt_secret(token),
            "cf_client_id": cf_id,
            "cf_client_secret_enc": self.db.security.encrypt_secret(cf_sec) if cf_sec else "",
            "enabled": True,
            "created_at": int(time.time()),
            "last_seen_at": 0,
            "remote_ip": "",
            "hostname": "",
        }
        nodes[node_id] = rec
        self._save_nodes(nodes)
        return self._public_view(rec)

    def _public_view(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        nid = cfg["node_id"]
        sess = self._sessions.get(nid)
        connected = bool(sess and not sess.closed)
        return {
            "node_id": nid,
            "name": cfg.get("name") or nid,
            "public_url": cfg.get("public_url") or "",
            "agent_proxy_port": int(cfg.get("agent_proxy_port") or 0),
            "ollama_proxy_port": int(cfg.get("ollama_proxy_port") or 0),
            "extra_ports": cfg.get("extra_ports") or [],
            "auto_join_compute": bool(cfg.get("auto_join_compute", True)),
            "has_cf_access": bool(cfg.get("cf_client_id") and cfg.get("cf_client_secret_enc")),
            "cf_client_id": cfg.get("cf_client_id") or "",
            "enabled": bool(cfg.get("enabled", True)),
            "connected": connected,
            "created_at": cfg.get("created_at") or 0,
            "last_seen_at": cfg.get("last_seen_at") or 0,
        }

    def rotate_token(self, node_id: str) -> Dict[str, Any]:
        nodes = self._load_nodes()
        if node_id not in nodes:
            raise KeyError(f"找不到遠端通道節點 {node_id}")
        token = secrets.token_urlsafe(32)
        nodes[node_id]["token_hash"] = _sha256_hex(token)
        nodes[node_id]["token_enc"] = self.db.security.encrypt_secret(token)
        self._save_nodes(nodes)
        return self._public_view(nodes[node_id])

    async def delete_node(self, node_id: str) -> bool:
        nodes = self._load_nodes()
        if node_id not in nodes:
            return False
        sess = self._sessions.pop(node_id, None)
        if sess is not None:
            await sess.close()
        del nodes[node_id]
        self._save_nodes(nodes)
        try:
            self.db.delete_device(node_id)
        except Exception:
            pass
        return True

    def verify_tunnel_auth(self, node_id: str, token: str) -> Optional[Dict[str, Any]]:
        if not node_id or not token:
            return None
        nodes = self._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg or not cfg.get("enabled", True):
            return None
        expected_hash = str(cfg.get("token_hash") or "")
        if not expected_hash:
            return None
        if not hmac.compare_digest(_sha256_hex(token), expected_hash):
            return None
        return cfg

    def build_client_package_zip(self, node_id: str, fallback_public_url: str = "") -> Tuple[bytes, str]:
        nodes = self._load_nodes()
        cfg = nodes.get(node_id)
        if not cfg:
            raise KeyError(f"找不到遠端通道節點 {node_id}")

        token = self.db.security.decrypt_secret(cfg.get("token_enc") or "")
        if not token:
            raise RuntimeError("通道金鑰遺失，請先重設金鑰再下載")

        cf_secret = ""
        if cfg.get("cf_client_secret_enc"):
            cf_secret = self.db.security.decrypt_secret(cfg["cf_client_secret_enc"])

        agent_path = os.path.join(self.repo_root, "agents", "universal", "agent.py")
        if not os.path.isfile(agent_path):
            raise FileNotFoundError("找不到 agents/universal/agent.py")
        with open(agent_path, "rb") as f:
            agent_bytes = f.read()

        pub_url = cfg.get("public_url") or fallback_public_url
        ws_url = _to_ws_url(pub_url)
        extra_ports = cfg.get("extra_ports") or []
        allowed_ports = [9100, 11434] + [int(ep["remote_port"]) for ep in extra_ports if ep.get("remote_port")]

        tunnel_cfg = {
            "node_id": node_id,
            "node_name": cfg.get("name") or node_id,
            "master_ws_url": ws_url,
            "tunnel_token": token,
            "agent_port": 9100,
            "ollama_port": 11434,
            "auto_join_compute": bool(cfg.get("auto_join_compute", True)),
            "allowed_forward_ports": sorted(set(allowed_ports)),
            "cf_access_client_id": cfg.get("cf_client_id") or "",
            "cf_access_client_secret": cf_secret,
        }

        bat_script = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "title Rack Master Remote Node - " + str(cfg.get("name") or node_id) + "\r\n"
            "echo ============================================================\r\n"
            "echo   Rack Master 遠端節點加密通道啟動器 (免 VPN / 免管理員權限)\r\n"
            "echo   節點名稱: " + str(cfg.get("name") or node_id) + " (" + node_id + ")\r\n"
            "echo   連線目標: " + ws_url + "\r\n"
            "echo ============================================================\r\n"
            "where python >nul 2>nul\r\n"
            "if errorlevel 1 (\r\n"
            "  echo [錯誤] 找不到 Python，請先安裝 Python 3.9+ 並勾選 Add Python to PATH。\r\n"
            "  pause\r\n"
            "  exit /b 1\r\n"
            ")\r\n"
            "python -c \"import psutil\" >nul 2>nul\r\n"
            "if errorlevel 1 (\r\n"
            "  echo [1/2] 安裝輕量依賴套件 psutil...\r\n"
            "  python -m pip install -q psutil\r\n"
            ")\r\n"
            "set OLLAMA_HOST=127.0.0.1:11434\r\n"
            "echo [2/2] 啟動本機 Agent 並建立加密反向通道...\r\n"
            "python \"%~dp0agent.py\" --tunnel-config \"%~dp0tunnel_config.json\"\r\n"
            "pause\r\n"
        )

        ps1_autostart = (
            "$ErrorActionPreference = 'Stop'\r\n"
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\r\n"
            "$dir = Split-Path -Parent $MyInvocation.MyCommand.Definition\r\n"
            "$py = (Get-Command python -ErrorAction Stop).Source\r\n"
            "$pyw = Join-Path (Split-Path $py) 'pythonw.exe'\r\n"
            "if (-not (Test-Path $pyw)) { $pyw = $py }\r\n"
            "$agent = Join-Path $dir 'agent.py'\r\n"
            "$cfg = Join-Path $dir 'tunnel_config.json'\r\n"
            "$argsStr = \"`\"$agent`\" --tunnel-config `\"$cfg`\"\"\r\n"
            "Write-Host '[1/4] 檢查並安裝輕量依賴套件 psutil...' -ForegroundColor Cyan\r\n"
            "& $py -m pip install -q psutil\r\n"
            "Write-Host '[2/4] 清理舊背景進程...' -ForegroundColor Cyan\r\n"
            "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*agent.py*tunnel_config.json*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\r\n"
            "Write-Host '[3/4] 註冊雙重開機自動隱藏啟動 (Registry Run + Startup 捷徑)...' -ForegroundColor Cyan\r\n"
            "$reg = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'\r\n"
            "Set-ItemProperty -Path $reg -Name 'RackMasterRemoteNode' -Value \"`\"$pyw`\" $argsStr\"\r\n"
            "$appReg = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\StartupApproved\\Run'\r\n"
            "if (Test-Path $appReg) { Set-ItemProperty -Path $appReg -Name 'RackMasterRemoteNode' -Value ([byte[]](2,0,0,0,0,0,0,0,0,0,0,0)) }\r\n"
            "$startupDir = [Environment]::GetFolderPath('Startup')\r\n"
            "$lnkPath = Join-Path $startupDir 'RackMasterRemoteNode.lnk'\r\n"
            "$ws = New-Object -ComObject WScript.Shell\r\n"
            "$sc = $ws.CreateShortcut($lnkPath)\r\n"
            "$sc.TargetPath = $pyw\r\n"
            "$sc.Arguments = $argsStr\r\n"
            "$sc.WorkingDirectory = $dir\r\n"
            "$sc.WindowStyle = 7\r\n"
            "$sc.Save()\r\n"
            "Write-Host '[4/4] 立即啟動背景加密通道並驗證本機服務...' -ForegroundColor Cyan\r\n"
            "Start-Process -FilePath $pyw -ArgumentList $argsStr -WorkingDirectory $dir -WindowStyle Hidden\r\n"
            "Start-Sleep -Seconds 3\r\n"
            "try {\r\n"
            "  $v = Invoke-RestMethod -Uri 'http://127.0.0.1:9100/api/version' -TimeoutSec 5\r\n"
            "  Write-Host \"[成功] 背景常駐已上線！(Agent v$($v.agent_version), id=$($v.id))\" -ForegroundColor Green\r\n"
            "  Write-Host \"  - 已寫入登錄檔開機自啟 (HKCU\\...\\Run)\" -ForegroundColor Green\r\n"
            "  Write-Host \"  - 已建立啟動資料夾捷徑 ($lnkPath)\" -ForegroundColor Green\r\n"
            "} catch {\r\n"
            "  Write-Host '[警告] 已註冊開機自啟，但本機 9100 尚未回應，請確認 Python 路徑與防毒軟體。' -ForegroundColor Yellow\r\n"
            "}\r\n"
        )

        bat_autostart = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "title Rack Master 安裝開機背景自動啟動\r\n"
            "powershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0背景常駐開機自啟.ps1\"\r\n"
            "echo.\r\n"
            "pause\r\n"
        )

        bat_uninstall = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "title Rack Master 移除開機背景自啟\r\n"
            "powershell -NoProfile -ExecutionPolicy Bypass -Command \""
            "Remove-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' -Name 'RackMasterRemoteNode' -ErrorAction SilentlyContinue; "
            "Remove-Item (Join-Path ([Environment]::GetFolderPath('Startup')) 'RackMasterRemoteNode.lnk') -Force -ErrorAction SilentlyContinue; "
            "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*agent.py*tunnel_config.json*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
            "Write-Host '[完成] 已停止背景通道並移除所有開機自啟項目。' -ForegroundColor Green\"\r\n"
            "pause\r\n"
        )

        sh_script = (
            "#!/usr/bin/env bash\n"
            "set -e\n"
            "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
            "python3 -c 'import psutil' 2>/dev/null || python3 -m pip install -q psutil || true\n"
            "export OLLAMA_HOST=127.0.0.1:11434\n"
            "exec python3 \"$DIR/agent.py\" --tunnel-config \"$DIR/tunnel_config.json\"\n"
        )

        readme = (
            "Rack Master 遠端節點加密通道客戶端\n"
            "====================================\n\n"
            f"節點名稱：{cfg.get('name') or node_id}\n"
            f"節點 ID ：{node_id}\n"
            f"通道目標：{ws_url}\n"
            f"算力池自動併入：{'開啟' if cfg.get('auto_join_compute', True) else '關閉'}\n\n"
            "Windows 使用方式（免系統管理員權限）：\n"
            "1. 將此壓縮檔解壓縮到固定資料夾（例如 C:\\RackNode）。\n"
            "2. 直接點兩下「安裝開機背景自啟.bat」（會自動繞過 PowerShell 限制、註冊雙重開機自啟並立刻在背景上線，看到 [成功] 即可關窗）。\n"
            "3. 若只想臨時前景測試，可點兩下「啟動遠端節點.bat」。\n"
            "4. 若未來不想再開機自啟，點兩下「移除開機自啟.bat」即可清除。\n\n"
            "Linux / macOS 使用方式：\n"
            "  chmod +x start-remote.sh && ./start-remote.sh\n\n"
            "安全提示：tunnel_config.json 內含此節點專屬加密金鑰，請勿外流。\n"
            "若遺失或不再使用，請回主控台「系統設定 -> 節點與 OTA」點擊「重設金鑰」或「刪除」即可立即撤銷。\n"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("agent.py", agent_bytes)
            zf.writestr("tunnel_config.json", json.dumps(tunnel_cfg, ensure_ascii=False, indent=2))
            zf.writestr("requirements.txt", "psutil>=5.9.0\n")
            zf.writestr("安裝開機背景自啟.bat", bat_autostart.encode("utf-8"))
            zf.writestr("移除開機自啟.bat", bat_uninstall.encode("utf-8"))
            zf.writestr("啟動遠端節點.bat", bat_script.encode("utf-8"))
            zf.writestr("背景常駐開機自啟.ps1", ps1_autostart.encode("utf-8-sig"))
            zf.writestr("start-remote.sh", sh_script.encode("utf-8"))
            zf.writestr("README.txt", readme.encode("utf-8"))

        safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", node_id).strip("-") or "remote"
        return buf.getvalue(), f"rack-remote-node-{safe_slug}.zip"

    async def handle_tunnel_ws(
        self,
        websocket: Any,
        client_ip: str = "",
        on_auth_fail=None,
        on_auth_ok=None,
    ) -> None:
        await websocket.accept()
        node_id = ""
        sess: Optional[_TunnelSession] = None
        ping_task: Optional[asyncio.Task] = None
        try:
            raw_hello = await asyncio.wait_for(websocket.receive_text(), timeout=15.0)
            if len(raw_hello) > 8192:
                await websocket.close(code=1009)
                return
            hello = json.loads(raw_hello)
            if not isinstance(hello, dict) or hello.get("t") != "auth":
                if on_auth_fail:
                    on_auth_fail(client_ip, "")
                await websocket.send_text(json.dumps({"t": "auth_err", "detail": "Invalid handshake"}))
                await websocket.close(code=1008)
                return

            node_id = str(hello.get("node_id") or "").strip()
            token = str(hello.get("token") or "").strip()
            cfg = self.verify_tunnel_auth(node_id, token)
            if not cfg:
                if on_auth_fail:
                    on_auth_fail(client_ip, node_id)
                await websocket.send_text(json.dumps({"t": "auth_err", "detail": "Invalid node_id or token"}))
                await websocket.close(code=1008)
                return
            if on_auth_ok:
                on_auth_ok(client_ip)

            # 若該節點已有舊連線，平滑關閉舊通道
            old = self._sessions.pop(node_id, None)
            if old is not None:
                await old.close()

            agent_proxy_port = int(cfg["agent_proxy_port"])
            ollama_proxy_port = int(cfg["ollama_proxy_port"])
            forward_map: Dict[int, int] = {
                agent_proxy_port: 9100,
                ollama_proxy_port: 11434,
            }
            for ep in (cfg.get("extra_ports") or []):
                if ep.get("local_port") and ep.get("remote_port"):
                    forward_map[int(ep["local_port"])] = int(ep["remote_port"])

            sess = _TunnelSession(node_id, websocket, forward_map)
            await sess.start_proxies()
            self._sessions[node_id] = sess

            hostname = str(hello.get("hostname") or "").strip()[:64]
            nodes = self._load_nodes()
            if node_id in nodes:
                nodes[node_id]["last_seen_at"] = int(time.time())
                nodes[node_id]["remote_ip"] = client_ip
                if hostname:
                    nodes[node_id]["hostname"] = hostname
                self._save_nodes(nodes)

            # 註冊至主控設備表與動態註冊表，讓 Collector、算力池、電源控制全部無縫接管
            dev_info = {
                "id": node_id,
                "name": cfg.get("name") or node_id,
                "type": "pc_compute",
                "category": "算力",
                "ip": "127.0.0.1",
                "port": agent_proxy_port,
                "ollama_port": ollama_proxy_port,
                "ephemeral": True,
                "agent_token": token,
                "extra_config": {
                    "tunnel_mode": "wss_reverse",
                    "tunnel_node_id": node_id,
                    "ollama_proxy_port": ollama_proxy_port,
                    "extra_ports": cfg.get("extra_ports") or [],
                    "remote_ip": client_ip,
                },
            }
            try:
                self.db.upsert_device(dev_info)
            except Exception as e:
                logger.warning(f"寫入反向通道設備至 DB 失敗 ({node_id}): {e}")
            await self.registry.register(dev_info, trusted=True)

            await sess.send_msg({
                "t": "auth_ok",
                "node_id": node_id,
                "agent_proxy_port": agent_proxy_port,
                "ollama_proxy_port": ollama_proxy_port,
            })
            logger.info(
                f"[外網反向通道] 節點上線: {cfg.get('name')} ({node_id}) from {client_ip} "
                f"-> Agent 127.0.0.1:{agent_proxy_port}, Ollama 127.0.0.1:{ollama_proxy_port}"
            )

            async def _keepalive():
                while not sess.closed:
                    await asyncio.sleep(20.0)
                    if sess.closed:
                        break
                    await sess.send_msg({"t": "ping"})

            ping_task = asyncio.create_task(_keepalive())

            while True:
                raw_msg = await websocket.receive_text()
                if len(raw_msg) > MAX_FRAME_BYTES:
                    logger.warning("[外網反向通道] 節點 %s 傳送超過上限幀 (%d bytes)，強制斷線", node_id, len(raw_msg))
                    await websocket.close(code=1009)
                    break
                try:
                    pkt = json.loads(raw_msg)
                except Exception:
                    continue
                if isinstance(pkt, dict):
                    await sess.dispatch_incoming(pkt)
        except Exception as e:
            logger.info(f"[外網反向通道] 節點斷線 ({node_id or 'unknown'}): {type(e).__name__}")
        finally:
            if ping_task is not None:
                ping_task.cancel()
            if sess is not None:
                await sess.close()
                if self._sessions.get(node_id) is sess:
                    self._sessions.pop(node_id, None)
            if node_id:
                nodes = self._load_nodes()
                if node_id in nodes:
                    nodes[node_id]["last_seen_at"] = int(time.time())
                    self._save_nodes(nodes)

    async def stop_all(self) -> None:
        for nid, sess in list(self._sessions.items()):
            await sess.close()
        self._sessions.clear()
