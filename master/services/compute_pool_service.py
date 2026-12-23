# ==============================================================================
#  Rack Master v5.1 - 彈性算力池與智慧 AI 調度服務 (ElasticComputePoolService)
#  核心職責：
#    1. 統一管理常駐算力底座 (Jetson AGX Xavier) 與彈性電腦算力節點 (RTX 4070 PC)
#    2. 提供電腦節點一鍵「併入運算節點 / 遊戲釋放」、Ollama 模型下載／移除與 WoL 喚醒
#    3. 依優先權與可用性自動將 AI 請求導向最高速在線節點 (PC RTX 4070 -> Xavier 無縫回退)
#    4. 整合 /api/tags 與 /api/ps 讓 Open WebUI / OpenClaw 自動感知電腦上下線
# ==============================================================================

import json
import os
import socket
import time
import logging
import urllib.request
from typing import Dict, Any, List, Optional, Tuple

import httpx
from core.net_env import detect_local_ip

logger = logging.getLogger("RackMaster.ComputePool")

RECOMMENDED_PC_MODELS = [
    {"name": "qwen2.5:14b", "size_label": "9.0 GB", "vram_gb": 10, "desc": "繁中旗艦對話、深度分析與晨報主力"},
    {"name": "qwen2.5-coder:14b", "size_label": "9.0 GB", "vram_gb": 10, "desc": "Dev Studio 程式開發、除錯與重構"},
    {"name": "deepseek-r1:14b", "size_label": "9.0 GB", "vram_gb": 10, "desc": "深度思維鏈推理與量化策略分析"},
    {"name": "qwen2.5:7b", "size_label": "4.7 GB", "vram_gb": 6, "desc": "極速回應（與 Xavier 同名無縫熱切換）"},
    {"name": "gemma3:12b", "size_label": "8.1 GB", "vram_gb": 9, "desc": "高品質多語言理解與潤稿"},
    {"name": "nomic-embed-text", "size_label": "274 MB", "vram_gb": 1, "desc": "Open WebUI 文件知識庫 RAG 向量檢索"},
]


class ElasticComputePoolService:
    """彈性電腦算力池管理與智慧 Ollama 路由調度器"""

    def __init__(self, db, listener):
        self.db = db
        self.listener = listener
        self._last_tags_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}

    def get_routing_mode(self) -> str:
        val = (self.db.get_meta("pool_routing_mode") or "dueling_ddqn").strip()
        return val if val in ("dueling_ddqn", "static_priority") else "dueling_ddqn"

    def set_routing_mode(self, mode: str) -> str:
        clean = (mode or "").strip()
        if clean not in ("dueling_ddqn", "static_priority"):
            raise ValueError("routing_mode 必須為 dueling_ddqn 或 static_priority")
        self.db.set_meta("pool_routing_mode", clean)
        return clean

    def _get_xavier_base(self) -> Tuple[str, str]:
        from core.net_env import detect_local_ip
        devs = self.db.list_devices(include_secrets=False)
        for d in devs:
            if d.get("id") == "jetson_agx" or "xavier" in (d.get("name") or "").lower():
                port = int(d.get("ollama_port") or 11435)
                if port == 11434 and d.get("id") == "jetson_agx":
                    port = 11435
                return d.get("id", "jetson_agx"), f"http://{d.get('ip') or detect_local_ip()}:{port}"
        fallback_ollama = os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        return "jetson_agx", fallback_ollama

    def _probe_ollama_tags(self, base_url: str, ttl: float = 4.0) -> Tuple[bool, List[Dict[str, Any]]]:
        now = time.time()
        cached = self._last_tags_cache.get(base_url)
        if cached and (now - cached[0]) < ttl:
            return True, cached[1]
        try:
            req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", headers={"User-Agent": "RackMaster/5.1"})
            with urllib.request.urlopen(req, timeout=1.8) as r:
                models = json.loads(r.read().decode("utf-8")).get("models") or []
                self._last_tags_cache[base_url] = (now, models)
                return True, models
        except Exception:
            self._last_tags_cache.pop(base_url, None)
            return False, []

    def _agent_headers(self, dev: Dict[str, Any]) -> Dict[str, str]:
        tok = dev.get("agent_token") or ""
        return {"X-Rack-Agent-Token": tok, "Content-Type": "application/json"} if tok else {"Content-Type": "application/json"}

    def get_pool_overview(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        snap = snapshot or {}
        live_nodes = snap.get("nodes") or {}
        devs = self.db.list_devices(include_secrets=False)

        pc_nodes = []
        active_backends = []

        for d in devs:
            did = d["id"]
            ln = live_nodes.get(did) or {}
            is_pc = bool(d.get("ephemeral") or d.get("type") in ("x86_minipc", "pc_compute") or ln.get("ephemeral_hint") or ln.get("compute_pool"))
            if not is_pc:
                continue
            online = bool(ln.get("online", False))
            cp = ln.get("compute_pool") or {}
            gpu = cp.get("gpu") or ln.get("gpu")
            if str(d.get("ip") or "") == "127.0.0.1" and d.get("ollama_port"):
                ollama_port = int(d["ollama_port"])
            else:
                ollama_port = int(cp.get("ollama_port") or d.get("ollama_port") or 11434)
            ollama_url = f"http://{d['ip']}:{ollama_port}"
            pool_active = bool(online and cp.get("compute_pool_active"))

            node_entry = {
                "id": did,
                "name": d.get("name", did),
                "ip": d.get("ip", ""),
                "port": int(d.get("port", 9100)),
                "mac": ln.get("mac") or d.get("mac") or "",
                "ephemeral": bool(d.get("ephemeral", True)),
                "online": online,
                "status_label": (
                    "⚡ 已併入算力池" if pool_active else (
                        "🎮 本機遊戲禮讓中" if (online and cp.get("yielding")) else (
                            "🖥️ 在線（本機獨佔）" if online else "💤 待命／關機中（不告警）"
                        )
                    )
                ),
                "ollama_url": ollama_url,
                "ollama_installed": bool(cp.get("ollama_installed", False)),
                "ollama_running": bool(cp.get("ollama_running", False)),
                "compute_pool_enabled": bool(cp.get("compute_pool_enabled", d.get("compute_pool_enabled", False))),
                "compute_pool_active": pool_active,
                "auto_join_on_boot": bool(cp.get("auto_join_on_boot", True)),
                "auto_yield_for_games": bool(cp.get("auto_yield_for_games", True)),
                "yielding": bool(cp.get("yielding", False)),
                "gpu": gpu,
                "models": cp.get("models") or [],
                "running_models": cp.get("running_models") or [],
                "pull_job": cp.get("pull_job") or {"active": False, "model": "", "status": "idle", "percent": 0},
                "install_job": cp.get("install_job") or {"active": False, "status": "idle"},
            }
            pc_nodes.append(node_entry)
            if pool_active:
                active_backends.append({
                    "id": did,
                    "name": node_entry["name"],
                    "role": "elastic_pc",
                    "priority": 100,
                    "ollama_url": ollama_url,
                    "models": [m.get("name") for m in node_entry["models"] if m.get("name")],
                    "gpu_name": (gpu or {}).get("name", "NVIDIA GPU"),
                })

        # 常駐底座：Jetson AGX Xavier (24/7 Fallback)
        x_id, x_url = self._get_xavier_base()
        x_online, x_raw_models = self._probe_ollama_tags(x_url)
        x_models = [
            {"name": m.get("name", ""), "size_gb": round(float(m.get("size") or 0) / (1024**3), 2)}
            for m in x_raw_models
        ]
        if x_online:
            active_backends.append({
                "id": x_id,
                "name": "Jetson AGX Xavier (常駐底座)",
                "role": "base_cluster",
                "priority": 50,
                "ollama_url": x_url,
                "models": [m["name"] for m in x_models if m["name"]],
                "gpu_name": "Jetson Xavier 512-core Volta",
            })

        active_backends.sort(key=lambda b: b["priority"], reverse=True)
        primary = active_backends[0] if active_backends else None

        return {
            "primary_backend": primary,
            "active_backends": active_backends,
            "elastic_pc_nodes": pc_nodes,
            "base_node": {
                "id": x_id,
                "name": "Jetson AGX Xavier",
                "ollama_url": x_url,
                "online": x_online,
                "models": x_models,
            },
            "recommended_models": RECOMMENDED_PC_MODELS,
            "pool_proxy_url": f"http://{detect_local_ip()}:8080/api/ollama-pool",
            "routing_mode": self.get_routing_mode(),
            "ab_summary": self.db.get_scheduler_ab_summary(),
        }

    def select_backend_smart(
        self,
        requested_model: Optional[str] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        est_input_tokens: int = 160,
        deadline_secs: float = 15.0,
    ) -> Dict[str, Any]:
        """
        v6.1 智慧路由引擎：同時計算 Static Priority 與 Dueling DDQN 決策（另一方作為 A/B Shadow 對照），
        依目前設定之 routing_mode (dueling_ddqn | static_priority) 決定實際執行節點。
        """
        ov = self.get_pool_overview(snapshot=snapshot)
        backends = ov["active_backends"]
        mode = self.get_routing_mode()
        if not backends:
            return {"selected": None, "shadow": None, "routing_mode": mode, "agreed": True, "decision_id": None, "predicted_t_secs": 0.0, "candidates": []}

        static_choice = self.select_backend(requested_model=requested_model, snapshot=snapshot)
        ddqn_choice = static_choice
        decision_id = None
        predicted_t = 0.0
        eff_model = requested_model or ""

        if getattr(self.listener, "cap_registry", None) and getattr(self.listener, "drl_scheduler", None):
            try:
                self.listener.cap_registry.sync_from_snapshot(snapshot or {}, ov)
                caps = [c for c in self.listener.cap_registry.list_capabilities() if c.get("privacy_zone") == "lan_trusted" and c.get("online") and c.get("ollama_url")]
                if requested_model and caps:
                    req_m = requested_model.strip()
                    exact_caps = [
                        c for c in caps
                        if req_m in (c.get("models_hot", []) + c.get("models_cold", []))
                        or f"{req_m}:latest" in (c.get("models_hot", []) + c.get("models_cold", []))
                    ]
                    if exact_caps:
                        caps = exact_caps
                if caps:
                    dec = self.listener.drl_scheduler.select_node(
                        capabilities=caps,
                        requested_model=requested_model or "qwen2.5:14b",
                        est_input_tokens=est_input_tokens,
                        deadline_secs=deadline_secs,
                        privacy_level="medium",
                        allow_cloud=False,
                    )
                    decision_id = dec.get("decision_id")
                    predicted_t = float(dec.get("predicted_T_secs") or 0.0)
                    eff_model = dec.get("effective_model") or eff_model
                    sel_id = dec.get("selected_node_id")
                    matched = next((b for b in backends if b["id"] == sel_id), None)
                    if matched:
                        ddqn_choice = matched
            except Exception as e:
                logger.debug("DDQN smart routing fallback to static: %s", e)

        if mode == "dueling_ddqn":
            selected, shadow = ddqn_choice, static_choice
        else:
            selected, shadow = static_choice, ddqn_choice

        # 若指定模型，只將實際擁有該模型的節點列為候選（避免 A 節點 500 卻誤切到沒裝該模型的 B 節點回傳 404 model not found）
        eligible = backends
        if requested_model:
            req_m = requested_model.strip()
            has_model = [
                b for b in backends
                if req_m in (b.get("models") or []) or f"{req_m}:latest" in (b.get("models") or [])
            ]
            if has_model:
                eligible = has_model
                if selected and not any(b["ollama_url"] == selected["ollama_url"] for b in eligible):
                    selected = eligible[0]

        ordered = []
        if selected:
            ordered.append(selected)
        for b in eligible:
            if not any(c["ollama_url"] == b["ollama_url"] for c in ordered):
                ordered.append(b)

        return {
            "selected": selected,
            "shadow": shadow,
            "routing_mode": mode,
            "agreed": bool(selected and shadow and selected["id"] == shadow["id"]),
            "decision_id": decision_id,
            "predicted_t_secs": predicted_t,
            "effective_model": eff_model,
            "candidates": ordered,
        }

    def select_backend(self, requested_model: Optional[str] = None, snapshot: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """智慧選擇最佳算力後端：優先選已併入且擁有該模型的 RTX 4070 電腦，否則無縫回退至 Xavier"""
        ov = self.get_pool_overview(snapshot=snapshot)
        backends = ov["active_backends"]
        if not backends:
            return None
        if requested_model:
            req = requested_model.strip()
            # 1. 精準匹配 (優先高算力 priority=100 電腦)
            for b in backends:
                if req in b["models"] or f"{req}:latest" in b["models"]:
                    return b
            # 2. 前綴匹配
            for b in backends:
                if any(m.split(":")[0] == req.split(":")[0] for m in b["models"]):
                    return b
        return backends[0]

    def get_merged_ollama_tags(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """合併所有在線算力節點的 /api/tags 模型清單（高優先級電腦模型置頂）"""
        ov = self.get_pool_overview(snapshot=snapshot)
        seen = set()
        merged = []
        for b in ov["active_backends"]:
            ok, models = self._probe_ollama_tags(b["ollama_url"], ttl=3.0)
            if not ok:
                continue
            for m in models:
                name = m.get("name") or m.get("model")
                if name and name not in seen:
                    seen.add(name)
                    item = dict(m)
                    item["_pool_node"] = b["id"]
                    merged.append(item)
        return {"models": merged}

    async def get_merged_ollama_ps(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ov = self.get_pool_overview(snapshot=snapshot)
        running = []
        async with httpx.AsyncClient(timeout=2.0) as client:
            for b in ov["active_backends"]:
                try:
                    r = await client.get(f"{b['ollama_url'].rstrip('/')}/api/ps")
                    if r.status_code == 200:
                        for m in r.json().get("models") or []:
                            item = dict(m)
                            item["_pool_node"] = b["id"]
                            running.append(item)
                except Exception:
                    continue
        return {"models": running}

    async def proxy_agent_action(self, device_id: str, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        dev = self.db.get_device(device_id, include_secrets=True)
        if not dev:
            raise KeyError(f"找不到節點: {device_id}")
        url = f"http://{dev['ip']}:{int(dev.get('port', 9100))}{path}"
        headers = self._agent_headers(dev)
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(url, json=payload, headers=headers)
            if r.status_code >= 400:
                raise RuntimeError(f"節點回應 {r.status_code}: {r.text[:200]}")
            res = r.json()
        if path == "/api/compute/toggle":
            self.db.upsert_device({**dev, "compute_pool_enabled": bool(payload.get("enabled", False))})
            self._last_tags_cache.clear()
        return res

    def send_wol(self, device_id: str) -> Dict[str, Any]:
        dev = self.db.get_device(device_id, include_secrets=False)
        if not dev:
            raise KeyError(f"找不到節點: {device_id}")
        mac_str = (dev.get("mac") or "").replace(":", "").replace("-", "").strip()
        if len(mac_str) != 12:
            raise ValueError(f"節點 {device_id} 尚未記錄有效 MAC 位址，無法發送 Wake-on-LAN")
        magic = b"\xff" * 6 + bytes.fromhex(mac_str) * 16
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(magic, ("255.255.255.255", 9))
        logger.info("Sent Wake-on-LAN magic packet to %s (%s)", device_id, dev.get("mac"))
        return {"ok": True, "device_id": device_id, "mac": dev.get("mac")}
