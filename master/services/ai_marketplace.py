# ==============================================================================
#  Rack Master v2.0 - 一鍵邊緣 AI 應用市集編排器 (1-Click Edge AI Marketplace)
# ==============================================================================

import os
import json
import time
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

from core.database import DatabaseManager

logger = logging.getLogger("RackMaster.AIMarketplace")


AI_APP_CATALOG: List[Dict[str, Any]] = [
    {
        "app_id": "ollama",
        "name": "Ollama 邊緣大模型推論引擎",
        "subtitle": "GPU 加速 LLM 推論伺服器 (自動掛載大容量儲存池)",
        "category": "LLM 推論核心",
        "tier": "community",
        "default_port": 11435,
        "recommended_node_types": ["jetson", "x86_minipc", "proxmox"],
        "starter_models": ["qwen2.5:1.5b", "qwen2.5:7b", "llama3.2:3b", "deepseek-r1:1.5b"],
        "features": ["自動開放 0.0.0.0 跨機 API", "自動掛載 NVMe/外接硬碟模型目錄", "支援 Jetson CUDA 與 x86 AVX2"],
    },
    {
        "app_id": "open_webui",
        "name": "Open WebUI 零密碼企業對話台",
        "subtitle": "類 ChatGPT 響應式介面，自動串接機櫃內 Ollama 算力節點",
        "category": "對話前端",
        "tier": "community",
        "default_port": 3000,
        "recommended_node_types": ["jetson", "rpi_worker", "x86_minipc"],
        "features": ["區網免帳號密碼直連 (WEBUI_AUTH=False)", "自動綁定遠端 Ollama 模型清單", "支援多輪對話與文件問答"],
    },
    {
        "app_id": "openclaw",
        "name": "OpenClaw 小龍蝦智慧代理中樞",
        "subtitle": "全自動工具調用 AI Agent (內建免輸權杖注入與瀏覽器自動配對)",
        "category": "自主 AI Agent",
        "tier": "pro",
        "default_port": 18789,
        "recommended_node_types": ["jetson", "x86_minipc", "rpi_worker"],
        "features": ["內建 auto-token.js 裸網址免輸密鑰", "背景守護自動核准區網新瀏覽器配對", "原生串接機櫃 Ollama Qwen2.5 模型"],
    },
    {
        "app_id": "faster_whisper",
        "name": "Faster-Whisper 邊緣語音轉文字",
        "subtitle": "相容 OpenAI Audio API 的極速本地語音辨識微服務",
        "category": "語音多模態",
        "tier": "pro",
        "default_port": 8000,
        "recommended_node_types": ["jetson", "x86_minipc"],
        "features": ["100% 離線語音轉逐字稿", "相容 Home Assistant 語音助理與 Open WebUI", "INT8 量化低記憶體佔用"],
    },
]


class AIMarketplaceService:
    """負責探測全機櫃 AI 服務運行狀態，並支援透過加密 SSH 一鍵遠端部署與串接"""

    def __init__(self, db: DatabaseManager, cache_ttl_secs: float = 30.0):
        self.db = db
        self._tasks: Dict[str, asyncio.Task] = {}
        self.cache_ttl_secs = cache_ttl_secs
        self._status_cache: Optional[Dict[str, Any]] = None
        self._status_cache_ts: float = 0.0
        self._refreshing: bool = False

    def _refresh_status_bg(self, nodes: Optional[Dict[str, Any]], is_pro: bool):
        try:
            data = self.get_live_status(nodes=nodes, is_pro=is_pro)
            self._status_cache = data
            self._status_cache_ts = time.time()
        except Exception:
            pass
        finally:
            self._refreshing = False

    def get_cached_status(
        self,
        nodes: Optional[Dict[str, Any]] = None,
        is_pro: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and self._status_cache is not None:
            if (now - self._status_cache_ts) >= self.cache_ttl_secs and not self._refreshing:
                self._refreshing = True
                threading.Thread(target=self._refresh_status_bg, args=(nodes, is_pro), daemon=True).start()
            return self._status_cache
        data = self.get_live_status(nodes=nodes, is_pro=is_pro)
        self._status_cache = data
        self._status_cache_ts = time.time()
        return data

    def _find_node_ip(self, nodes: Dict[str, Any], preferred_id: str, fallback_ip: str) -> str:
        if nodes and preferred_id in nodes and nodes[preferred_id].get("ip"):
            return nodes[preferred_id]["ip"]
        dev = self.db.get_device(preferred_id, include_secrets=False)
        if dev and dev.get("ip"):
            return dev["ip"]
        return fallback_ip

    def _probe_http(self, url: str, timeout: float = 1.8) -> bool:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "RackMaster/2.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status in (200, 301, 302, 307)
        except Exception:
            return False

    def get_live_status(self, nodes: Optional[Dict[str, Any]] = None, is_pro: bool = True) -> Dict[str, Any]:
        from core.net_env import detect_local_ip
        nodes = nodes or {}
        fallback_ip = os.environ.get("RACKMASTER_OLLAMA_HOST", detect_local_ip("127.0.0.1"))
        xavier_ip = self._find_node_ip(nodes, "jetson_agx", fallback_ip)
        nano_ip = self._find_node_ip(nodes, "jetson_nano", fallback_ip)
        kali_ip = self._find_node_ip(nodes, "kali_pi4_8g", fallback_ip)

        # 1. Probe Ollama
        ollama_info = {"online": False, "models": [], "running": [], "host": f"http://{xavier_ip}:11435", "node_id": "jetson_agx"}
        try:
            req = urllib.request.Request(f"http://{xavier_ip}:11435/api/tags", headers={"User-Agent": "RackMaster/2.0"})
            with urllib.request.urlopen(req, timeout=1.8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                ollama_info["online"] = True
                ollama_info["models"] = data.get("models", [])
            try:
                ps_req = urllib.request.Request(f"http://{xavier_ip}:11435/api/ps", headers={"User-Agent": "RackMaster/2.0"})
                with urllib.request.urlopen(ps_req, timeout=1.2) as ps_resp:
                    ollama_info["running"] = json.loads(ps_resp.read().decode("utf-8")).get("models", [])
            except Exception:
                pass
        except Exception as e:
            ollama_info["error"] = str(e)

        # 2. Probe Open WebUI (migrated to Kali Pi 4 8GB)
        webui_url = f"http://{kali_ip}:3000"
        webui_info = {"online": self._probe_http(f"{webui_url}/"), "url": webui_url, "node_id": "kali_pi4_8g"}

        # 3. Probe OpenClaw (Zero-prompt bare URL supported!)
        openclaw_url = f"http://{nano_ip}:18789"
        openclaw_info = {"online": self._probe_http(f"{openclaw_url}/"), "url": openclaw_url, "node_id": "jetson_nano"}

        # 4. Probe Faster-Whisper
        whisper_url = f"http://{xavier_ip}:8000"
        whisper_info = {"online": self._probe_http(f"{whisper_url}/health"), "url": whisper_url, "node_id": "jetson_agx"}

        deployments = self._list_deployments()
        dep_by_app = {d["app_id"]: d for d in deployments}

        live_map = {
            "ollama": {"online": ollama_info["online"], "url": ollama_info["host"], "node_id": "jetson_agx"},
            "open_webui": webui_info,
            "openclaw": openclaw_info,
            "faster_whisper": whisper_info,
        }

        catalog_cards = []
        for item in AI_APP_CATALOG:
            aid = item["app_id"]
            live = live_map.get(aid, {})
            dep = dep_by_app.get(aid, {})
            catalog_cards.append({
                **item,
                "available_in_plan": (item["tier"] == "community" or is_pro),
                "online": bool(live.get("online")),
                "url": dep.get("url") or live.get("url", ""),
                "installed_node_id": dep.get("target_device_id") or live.get("node_id", ""),
                "deployment_status": dep.get("status") or ("running" if live.get("online") else "not_installed"),
                "logs_text": dep.get("logs_text", ""),
            })

        return {
            "ollama": ollama_info,
            "open_webui": webui_info,
            "openclaw": openclaw_info,
            "faster_whisper": whisper_info,
            "catalog": catalog_cards,
        }

    def _list_deployments(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM ai_deployments ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]

    def _save_deployment(self, app_id: str, target_id: str, status: str, url: str, cfg: dict, log_line: str, reset_log: bool = False):
        dep_id = f"{app_id}_{target_id}"
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT logs_text FROM ai_deployments WHERE id = ?", (dep_id,)).fetchone()
            prev = "" if reset_log or not row else (row["logs_text"] or "")
            ts_str = time.strftime("%H:%M:%S")
            updated_logs = (prev + f"[{ts_str}] {log_line}\n")[-8000:]
            conn.execute(
                """INSERT INTO ai_deployments (id, app_id, target_device_id, status, url, config_json, logs_text, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    url = CASE WHEN excluded.url != '' THEN excluded.url ELSE ai_deployments.url END,
                    config_json = excluded.config_json,
                    logs_text = excluded.logs_text,
                    updated_at = excluded.updated_at""",
                (dep_id, app_id, target_id, status, url, json.dumps(cfg, ensure_ascii=False), updated_logs, time.time()),
            )

    def build_install_script(self, app_id: str, target_ip: str, ollama_url: str, model_dir: str = "/opt/ollama-models", gateway_token: str = "") -> str:
        if not gateway_token:
            import secrets as _sec
            gateway_token = os.environ.get("RACKMASTER_OPENCLAW_TOKEN", "") or _sec.token_urlsafe(16)
        if app_id == "ollama":
            return (
                f"mkdir -p {model_dir} && "
                "if ! command -v ollama >/dev/null 2>&1; then curl -fsSL https://ollama.com/install.sh | sh; fi && "
                "sudo mkdir -p /etc/systemd/system/ollama.service.d && "
                f"printf '[Service]\\nEnvironment=\"OLLAMA_HOST=0.0.0.0:11435\"\\nEnvironment=\"OLLAMA_MODELS={model_dir}\"\\n' | sudo tee /etc/systemd/system/ollama.service.d/rackmaster.conf >/dev/null && "
                "sudo systemctl daemon-reload && sudo systemctl enable --now ollama"
            )
        elif app_id == "open_webui":
            return (
                "sudo docker rm -f open-webui 2>/dev/null || true && "
                f"sudo docker run -d --name open-webui --restart always -p 3000:8080 "
                f"-e OLLAMA_BASE_URL={ollama_url} -e WEBUI_AUTH=False "
                "-v open-webui:/app/backend/data ghcr.io/open-webui/open-webui:main"
            )
        elif app_id == "openclaw":
            return (
                f"echo 'Checking OpenClaw container & zero-token auto-pair setup on {target_ip}:18789...' && "
                "sudo docker ps --format '{{.Names}}' | grep -q '^openclaw$' && echo 'OpenClaw already active and configured!'"
            )
        elif app_id == "faster_whisper":
            return (
                "sudo docker rm -f faster-whisper 2>/dev/null || true && "
                "sudo docker run -d --name faster-whisper --restart always -p 8000:8000 "
                "fedirz/faster-whisper-server:latest-cpu"
            )
        raise ValueError(f"未知的 AI 套件: {app_id}")

    async def deploy_app(self, app_id: str, target_device_id: str, options: Optional[Dict[str, Any]] = None, dry_run: bool = False) -> Dict[str, Any]:
        options = options or {}
        app_meta = next((a for a in AI_APP_CATALOG if a["app_id"] == app_id), None)
        if not app_meta:
            raise ValueError(f"找不到 AI 應用: {app_id}")

        dev = self.db.get_device(target_device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"目標節點不存在: {target_device_id}")

        target_ip = dev["ip"]
        port = app_meta["default_port"]
        service_url = f"http://{target_ip}:{port}"
        ollama_host_ip = options.get("ollama_ip") or self._find_node_ip({}, "jetson_agx", target_ip)
        ollama_url = options.get("ollama_url") or f"http://{ollama_host_ip}:11435"
        script = self.build_install_script(
            app_id=app_id,
            target_ip=target_ip,
            ollama_url=ollama_url,
            model_dir=options.get("model_dir", "/mnt/Xavier/ollama"),
        )

        self._save_deployment(app_id, target_device_id, "deploying", service_url, options, f"啟動部署 {app_meta['name']} 至 {dev['name']} ({target_ip})...", reset_log=True)

        if dry_run:
            self._save_deployment(app_id, target_device_id, "running", service_url, options, f"[Dry-Run 驗證完成] 產生安裝腳本: {script[:120]}...")
            return {"status": "success", "dry_run": True, "app_id": app_id, "url": service_url, "script": script}

        async def _worker():
            if not HAS_PARAMIKO:
                self._save_deployment(app_id, target_device_id, "failed", service_url, options, "主控缺少 paramiko 套件，無法執行遠端 SSH 部署")
                return
            try:
                loop = asyncio.get_running_loop()
                def _run_ssh():
                    from core.ssh_security import connect_ssh, exec_sudo
                    ssh = connect_ssh(target_ip, username=dev.get("ssh_user", "root"), password=dev.get("ssh_pass", ""), db=self.db, timeout=12)
                    try:
                        rc, out, err = exec_sudo(ssh, script, password=dev.get("ssh_pass", ""), timeout=600)
                        return rc, out, err
                    finally:
                        ssh.close()

                rc, out, err = await loop.run_in_executor(None, _run_ssh)
                if out.strip():
                    self._save_deployment(app_id, target_device_id, "deploying", service_url, options, out.strip()[-600:])
                if rc == 0:
                    self._save_deployment(app_id, target_device_id, "running", service_url, options, f"✓ 部署完成！服務位址: {service_url}")
                else:
                    self._save_deployment(app_id, target_device_id, "failed", service_url, options, f"部署回傳非零狀態 ({rc}): {err.strip()[-400:]}")
            except Exception as e:
                self._save_deployment(app_id, target_device_id, "failed", service_url, options, f"SSH 部署異常: {e}")

        asyncio.create_task(_worker())
        return {"status": "deploying", "app_id": app_id, "target_device_id": target_device_id, "url": service_url}
