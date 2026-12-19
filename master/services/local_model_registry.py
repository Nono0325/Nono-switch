# ==============================================================================
#  Rack Master v9.1 - 全機櫃本地模型自動搜尋與統一路由引擎 (LocalModelRegistry)
#  核心職責：
#    1. 並行掃描全機櫃所有在線 Ollama 節點（RTX 4070 PC + Jetson AGX Xavier + 其他 GPU 節點）
#    2. 回傳每個模型的節點歸屬、參數量、大小 (GB)、能力標籤與 VRAM 熱載入狀態
#    3. 統一解析 'auto' / 'node_id::model' / 'model' 選擇，精準路由至實際擁有該模型的節點，
#       若彈性電腦關機則自動優雅回退至 AGX Xavier，徹底杜絕 model not found！
# ==============================================================================

import asyncio
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.LocalModels")


def strip_think_tags(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()


class LocalModelRegistry:
    """全機櫃跨節點本地 Ollama 模型自動探索、快取與智慧路由服務"""

    CACHE_TTL_SEC = 15.0

    def __init__(self, db: DatabaseManager, compute_pool=None, listener=None):
        self.db = db
        self.compute_pool = compute_pool
        self.listener = listener
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_ts: float = 0.0
        self._last_wol_ts: float = 0.0
        self._load_policy()

    def _load_policy(self):
        defaults = {
            "auto_wol_on_deep": True,
            "fast_model": "",
            "deep_model": "",
        }
        rec = self.db.get_service_config("local_model_policy", include_secrets=False) or {}
        stored = rec.get("config") if isinstance(rec.get("config"), dict) else rec
        merged = dict(defaults)
        if isinstance(stored, dict):
            for k in defaults:
                if k in stored:
                    merged[k] = stored[k]
        self.policy = merged

    def get_policy(self) -> Dict[str, Any]:
        return dict(self.policy)

    def update_policy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if "auto_wol_on_deep" in payload:
            self.policy["auto_wol_on_deep"] = bool(payload["auto_wol_on_deep"])
        if "fast_model" in payload and payload["fast_model"] is not None:
            self.policy["fast_model"] = str(payload["fast_model"]).strip()[:120]
        if "deep_model" in payload and payload["deep_model"] is not None:
            self.policy["deep_model"] = str(payload["deep_model"]).strip()[:120]
        self.db.set_service_config("local_model_policy", True, self.policy, {})
        return self.get_policy()

    def _maybe_wol_elastic_pc(self) -> bool:
        """深度模式若 RTX 4070 休眠中且策略允許，在背景發送 WoL 喚醒封包（5 分鐘冷卻防重複）"""
        if not self.policy.get("auto_wol_on_deep"):
            return False
        now = time.time()
        if (now - self._last_wol_ts) < 300.0:
            return False
        try:
            from services.ai_watchdog_service import send_wol_magic_packet
            for d in (self.db.list_devices(include_secrets=False) or []):
                if d.get("ephemeral") or d.get("type") in ("x86_minipc", "pc_compute"):
                    mac = (d.get("mac") or "").strip()
                    if mac and send_wol_magic_packet(mac):
                        self._last_wol_ts = now
                        logger.info(f"[LocalModels] 深度模式自動發送 WoL 喚醒彈性算力節點 {d.get('name')} ({mac})")
                        return True
        except Exception:
            pass
        return False

    def _collect_candidate_hosts(self) -> List[Dict[str, Any]]:
        """彙整全機櫃所有可能提供 Ollama API 的節點（依優先權排序）"""
        hosts: List[Dict[str, Any]] = []
        seen_urls = set()

        snap = getattr(self.listener, "_latest_snapshot", None) or {}
        live_nodes = snap.get("nodes") or {}
        devs = self.db.list_devices(include_secrets=False) or []

        for d in devs:
            did = str(d.get("id") or "")
            ip = str(d.get("ip") or "").strip()
            if not ip or did in ("asus_router", "cm754"):
                continue
            ln = live_nodes.get(did) or {}
            is_pc = bool(
                d.get("ephemeral")
                or d.get("type") in ("x86_minipc", "pc_compute")
                or ln.get("ephemeral_hint")
                or ln.get("compute_pool")
            )
            is_agx = did == "jetson_agx" or "xavier" in (d.get("name") or "").lower()
            if not is_pc and not is_agx:
                continue

            cp = ln.get("compute_pool") or {}
            if is_agx:
                port = int(d.get("ollama_port") or 11435)
                if port == 11434:
                    port = 11435
                role = "base_cluster"
                prio = 50
            else:
                port = int(cp.get("ollama_port") or d.get("ollama_port") or 11434)
                role = "elastic_pc"
                prio = 100

            url = f"http://{ip}:{port}"
            if url in seen_urls:
                continue
            seen_urls.add(url)
            hosts.append({
                "node_id": did,
                "node_name": d.get("name") or did,
                "ip": ip,
                "port": port,
                "ollama_url": url,
                "role": role,
                "priority": prio,
                "yielding": bool(cp.get("yielding", False)),
                "node_online_hint": bool(ln.get("online", True)) if ln else True,
            })

        # 若沒有註冊任何 Ollama 節點，使用本機預設 Ollama 位址作為保底候選
        if not hosts:
            fallback_url = os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
            hosts.append({
                "node_id": "local_ollama",
                "node_name": "Local Ollama",
                "ip": "127.0.0.1",
                "port": 11434,
                "ollama_url": fallback_url,
                "role": "base_cluster",
                "priority": 50,
                "yielding": False,
                "node_online_hint": True,
            })

        hosts.sort(key=lambda x: (-x["priority"], x["node_id"]))
        return hosts

    async def _probe_host(self, client: httpx.AsyncClient, host: Dict[str, Any]) -> Dict[str, Any]:
        base = host["ollama_url"].rstrip("/")
        online = False
        raw_models: List[Dict[str, Any]] = []
        loaded_names: List[str] = []

        try:
            r = await client.get(f"{base}/api/tags")
            if r.status_code == 200:
                online = True
                raw_models = r.json().get("models") or []
                try:
                    ps_r = await client.get(f"{base}/api/ps", timeout=1.5)
                    if ps_r.status_code == 200:
                        loaded_names = [
                            str(m.get("name") or "")
                            for m in (ps_r.json().get("models") or [])
                            if m.get("name")
                        ]
                except Exception:
                    pass
        except Exception:
            online = False

        return {
            **host,
            "online": online,
            "raw_models": raw_models,
            "loaded_models": loaded_names,
        }

    async def discover_models(self, force: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force and self._cache and (now - self._cache_ts) < self.CACHE_TTL_SEC:
            return self._cache

        hosts = self._collect_candidate_hosts()
        async with httpx.AsyncClient(timeout=2.5, headers={"User-Agent": "RackMaster-ModelDiscovery/9.1"}) as client:
            probed = await asyncio.gather(*(self._probe_host(client, h) for h in hosts))

        nodes_out: List[Dict[str, Any]] = []
        models_out: List[Dict[str, Any]] = []

        for p in probed:
            loaded_set = set(p["loaded_models"])
            node_models: List[str] = []
            for m in p["raw_models"]:
                mname = str(m.get("name") or "").strip()
                if not mname:
                    continue
                node_models.append(mname)
                size_bytes = int(m.get("size") or 0)
                size_gb = round(size_bytes / (1024 ** 3), 1) if size_bytes > 0 else 0.0
                details = m.get("details") or {}
                param_sz = str(details.get("parameter_size") or "")
                quant = str(details.get("quantization_level") or "")
                caps = list(m.get("capabilities") or [])
                is_loaded = mname in loaded_set
                val = f"{p['node_id']}::{mname}"
                size_str = f"{size_gb:.1f}GB" if size_gb > 0 else ""
                meta_parts = [x for x in (param_sz, size_str) if x]
                meta_txt = f" ({' · '.join(meta_parts)})" if meta_parts else ""
                models_out.append({
                    "value": val,
                    "name": mname,
                    "node_id": p["node_id"],
                    "node_name": p["node_name"],
                    "role": p["role"],
                    "priority": p["priority"],
                    "ollama_url": p["ollama_url"],
                    "size_gb": size_gb,
                    "parameter_size": param_sz,
                    "quantization": quant,
                    "capabilities": caps,
                    "loaded": is_loaded,
                    "yielding": p["yielding"],
                    "label": f"{mname}{meta_txt} · {p['node_name']}",
                })

            nodes_out.append({
                "node_id": p["node_id"],
                "node_name": p["node_name"],
                "ip": p["ip"],
                "port": p["port"],
                "ollama_url": p["ollama_url"],
                "role": p["role"],
                "priority": p["priority"],
                "online": p["online"],
                "yielding": p["yielding"],
                "model_count": len(node_models),
                "models": node_models,
                "loaded_models": p["loaded_models"],
            })

        # 排序：高優先權節點優先 -> 非嵌入模型優先 -> 熱載入優先 -> 模型名稱
        def _sort_key(item: Dict[str, Any]):
            low = item["name"].lower()
            is_embed = 1 if "embed" in low else 0
            return (is_embed, -item["priority"], 0 if item["loaded"] else 1, -item["size_gb"], low)

        models_out.sort(key=_sort_key)

        default_best = self._pick_best_entry(models_out, prefer_coding=False)
        res = {
            "updated_ts": now,
            "online_nodes": sum(1 for n in nodes_out if n["online"]),
            "total_nodes": len(nodes_out),
            "total_models": len(models_out),
            "default_best": default_best["value"] if default_best else "",
            "policy": self.get_policy(),
            "nodes": nodes_out,
            "models": models_out,
        }
        self._cache = res
        self._cache_ts = now
        return res

    @staticmethod
    def _pick_best_entry(models: List[Dict[str, Any]], prefer_coding: bool = False) -> Optional[Dict[str, Any]]:
        usable = [m for m in models if "embed" not in m["name"].lower() and not m.get("yielding")]
        if not usable:
            usable = [m for m in models if "embed" not in m["name"].lower()]
        if not usable:
            return models[0] if models else None

        prefs = (
            ("qwen2.5-coder", "qwen3", "deepseek-coder", "qwen2.5", "gemma3", "llama3")
            if prefer_coding
            else ("qwen2.5:14b", "qwen3", "qwen2.5", "gemma3", "deepseek", "llama3")
        )
        # 在高優先權節點上依序尋找最合適模型
        for prio_group in sorted({m["priority"] for m in usable}, reverse=True):
            sub = [m for m in usable if m["priority"] == prio_group]
            for kw in prefs:
                hit = next((m for m in sub if kw in m["name"].lower()), None)
                if hit:
                    return hit
            if sub:
                return sub[0]
        return usable[0]

    async def resolve_model(self, selection: str = "", prefer_coding: bool = False) -> Tuple[str, str, str]:
        """將使用者的模型選擇 ('auto' / 'node::model' / 'model' / 'xavier:model') 解析為 (ollama_url, model_name, node_name)"""
        data = await self.discover_models(force=False)
        models = data.get("models") or []

        raw = (selection or "").strip()
        if raw.lower().startswith("xavier:"):
            raw = f"jetson_agx::{raw.split(':', 1)[1]}"

        # S5: 智慧任務分流模式 (auto:fast 極速常駐 AGX / auto:deep 深度優先 RTX 4070 + 可選自動 WoL)
        if raw.lower() == "auto:fast":
            if self.policy.get("fast_model"):
                return await self.resolve_model(self.policy["fast_model"], prefer_coding=prefer_coding)
            usable = [m for m in models if "embed" not in m["name"].lower() and not m.get("yielding")]
            if usable:
                # 優先挑選體積最小、回應最快的常駐模型（如 gemma3:4b / qwen2.5:7b）
                fast_sorted = sorted(usable, key=lambda x: (0 if x["loaded"] else 1, x["size_gb"] or 99.0))
                pick = fast_sorted[0]
                return pick["ollama_url"], pick["name"], pick["node_name"]

        if raw.lower() == "auto:deep":
            if self.policy.get("deep_model"):
                return await self.resolve_model(self.policy["deep_model"], prefer_coding=prefer_coding)
            usable = [m for m in models if "embed" not in m["name"].lower() and not m.get("yielding")]
            pc_models = [m for m in usable if m.get("role") == "elastic_pc"]
            if pc_models:
                pick = sorted(pc_models, key=lambda x: (-x["size_gb"], x["name"]))[0]
                return pick["ollama_url"], pick["name"], pick["node_name"]
            # RTX 4070 目前未上線：背景發送 WoL 喚醒並無縫以 AGX 最大模型立即完成本次請求
            self._maybe_wol_elastic_pc()
            if usable:
                pick = sorted(usable, key=lambda x: (-x["size_gb"], x["name"]))[0]
                return pick["ollama_url"], pick["name"], pick["node_name"]

        if raw and raw.lower() not in ("auto", "auto:fast", "auto:deep"):
            if "::" in raw:
                target_node, target_model = raw.split("::", 1)
                exact = next(
                    (m for m in models if m["node_id"] == target_node and m["name"] == target_model),
                    None,
                )
                if exact:
                    return exact["ollama_url"], exact["name"], exact["node_name"]
                # 指定節點離線時，嘗試在其他在線節點找同名模型
                same_name = next((m for m in models if m["name"] == target_model), None)
                if same_name:
                    return same_name["ollama_url"], same_name["name"], same_name["node_name"]
            else:
                same_name = next((m for m in models if m["name"] == raw), None)
                if same_name:
                    return same_name["ollama_url"], same_name["name"], same_name["node_name"]

        best = self._pick_best_entry(models, prefer_coding=prefer_coding)
        if best:
            return best["ollama_url"], best["name"], best["node_name"]

        # 所有節點皆離線時的最後保底位址
        xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
        if xavier_dev.get("ip"):
            return f"http://{xavier_dev['ip']}:{int(xavier_dev.get('ollama_port') or 11435)}", (raw.split("::")[-1] or "qwen2.5:7b"), xavier_dev.get("name") or "Jetson AGX Xavier"
        return os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"), (raw.split("::")[-1] or "qwen2.5:7b"), "Local Ollama"

    async def generate_text(
        self,
        prompt: str,
        selection: str = "",
        prefer_coding: bool = False,
        num_predict: int = 600,
        num_ctx: int = 4096,
        temperature: float = 0.25,
        timeout: float = 110.0,
        convert_tw: bool = True,
    ) -> Dict[str, Any]:
        """統一呼叫全機櫃本地 Ollama 生成文字（支援 RTX 4070 / AGX 自動路由與 <think> 清理）"""
        ollama_url, model_name, node_name = await self.resolve_model(selection, prefer_coding=prefer_coding)
        payload: Dict[str, Any] = {
            "model": model_name,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {
                "temperature": temperature,
                "num_predict": num_predict,
                "num_ctx": num_ctx,
            },
        }
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"{ollama_url.rstrip('/')}/api/generate", json=payload)
            if r.status_code != 200:
                payload.pop("think", None)
                r = await client.post(f"{ollama_url.rstrip('/')}/api/generate", json=payload)
            r.raise_for_status()
            txt = strip_think_tags(str(r.json().get("response") or ""))
            if convert_tw:
                txt = to_traditional_tw(txt)
            return {
                "text": txt,
                "model": model_name,
                "node_name": node_name,
                "ollama_url": ollama_url,
            }
