# ==============================================================================
#  Rack Master v7.9 - 即時 AI 模型雷達與跨節點算力中心 (ModelHubService)
#    1. 即時抓取 Ollama 官方最新 / 熱門 / 搜尋模型庫與精確標籤容量 (免 API Key)
#    2. 即時抓取 HuggingFace 最新趨勢文生圖模型 (Diffusers / SDXL / FLUX)
#    3. 硬體顯存適配度智慧評估 (Jetson AGX Xavier 16GB vs RTX 4070 12GB)
#    4. 跨節點一鍵拉取 (AGX Xavier / RTX 4070 / 雙機同步) + 串流進度條 + 取消 + 刪除
#    5. 每日自動背景掃描新發佈模型與更新提醒
# ==============================================================================

import re
import html
import json
import time
import asyncio
import logging
from typing import Dict, Any, List, Optional, Tuple

import httpx

logger = logging.getLogger("RackMaster.ModelHub")

SAFE_MODEL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,96}$")
SAFE_BASE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,64}$")

CURATED_OLLAMA_FALLBACK: List[Dict[str, Any]] = [
    {
        "name": "qwen3",
        "description": "Alibaba Qwen3 新世代中英雙語與思考鏈主力模型（支援思考模式切換與工具呼叫）",
        "capabilities": ["thinking", "tools"],
        "sizes": ["0.6b", "1.7b", "4b", "8b", "14b", "32b"],
        "updated": "recent",
        "recommended_tag": "qwen3:8b",
        "est_gb": 5.2,
    },
    {
        "name": "qwen2.5-coder",
        "description": "專為程式開發、除錯與重構最佳化之輕量高速程式碼模型",
        "capabilities": ["tools", "code"],
        "sizes": ["1.5b", "3b", "7b", "14b", "32b"],
        "updated": "recent",
        "recommended_tag": "qwen2.5-coder:7b",
        "est_gb": 4.7,
    },
    {
        "name": "deepseek-r1",
        "description": "DeepSeek 開源深度推理思維鏈模型，適合邏輯分析與量化策略研究",
        "capabilities": ["thinking"],
        "sizes": ["1.5b", "7b", "8b", "14b", "32b"],
        "updated": "recent",
        "recommended_tag": "deepseek-r1:8b",
        "est_gb": 4.9,
    },
    {
        "name": "gemma3",
        "description": "Google Gemma 3 多語言＋視覺多模態輕量高效模型",
        "capabilities": ["vision"],
        "sizes": ["1b", "4b", "12b", "27b"],
        "updated": "recent",
        "recommended_tag": "gemma3:4b",
        "est_gb": 3.3,
    },
    {
        "name": "llama3.2",
        "description": "Meta 輕量邊緣裝置對話與指令遵循模型（極速低延遲）",
        "capabilities": ["tools"],
        "sizes": ["1b", "3b"],
        "updated": "recent",
        "recommended_tag": "llama3.2:3b",
        "est_gb": 2.0,
    },
    {
        "name": "nomic-embed-text",
        "description": "高精準度離線 RAG 向量嵌入模型，專供 Open WebUI 知識庫檢索",
        "capabilities": ["embedding"],
        "sizes": ["latest"],
        "updated": "recent",
        "recommended_tag": "nomic-embed-text",
        "est_gb": 0.3,
    },
]

CURATED_HF_T2I_FALLBACK: List[Dict[str, Any]] = [
    {"id": "black-forest-labs/FLUX.1-schnell", "likes": 7000, "downloads": 500000, "arch": "FLUX", "fit_4070": "partial", "fit_agx": "too_large", "note": "4步極速生圖，建議 RTX 4070 搭配 NF4 量化"},
    {"id": "SG161222/RealVisXL_V5.0_Lightning", "likes": 1200, "downloads": 200000, "arch": "SDXL", "fit_4070": "optimal", "fit_agx": "too_large", "note": "寫實人像旗艦 SDXL Lightning（RTX 4070 已內建支援）"},
    {"id": "Lykon/dreamshaper-xl-v2-turbo", "likes": 1500, "downloads": 180000, "arch": "SDXL", "fit_4070": "optimal", "fit_agx": "too_large", "note": "動漫／插畫全能 Turbo SDXL（RTX 4070 已內建支援）"},
    {"id": "SG161222/Realistic_Vision_V5.1_noVAE", "likes": 2100, "downloads": 300000, "arch": "SD 1.5", "fit_4070": "optimal", "fit_agx": "optimal", "note": "寫實輕量 FP16（AGX Xavier 2GB 安全模式可直跑）"},
    {"id": "Lykon/DreamShaper", "likes": 1900, "downloads": 250000, "arch": "SD 1.5", "fit_4070": "optimal", "fit_agx": "optimal", "note": "二次元與插畫輕量 FP16（AGX Xavier 2GB 安全模式可直跑）"},
]


def parse_size_to_gb(size_text: str) -> Optional[float]:
    if not size_text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(TB|GB|MB|KB)\b", str(size_text), re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).upper()
    if unit == "TB":
        return round(val * 1024.0, 2)
    if unit == "GB":
        return round(val, 2)
    if unit == "MB":
        return round(val / 1024.0, 3)
    if unit == "KB":
        return round(val / (1024.0 * 1024.0), 4)
    return None


def estimate_gb_from_param_label(label: str) -> Optional[float]:
    if not label:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*([bm])\b", label.lower())
    if not m:
        return None
    v = float(m.group(1))
    if m.group(2) == "m":
        return round(max(0.1, v * 0.0007), 2)
    # Q4_K_M 典型約 0.62 GB / 1B 參數
    return round(v * 0.62 + 0.35, 2)


def evaluate_hardware_fit(size_gb: Optional[float]) -> Dict[str, Any]:
    """針對機櫃兩大算力節點 (Jetson AGX Xavier 16GB 統一記憶體 & RTX 4070 12GB VRAM) 計算相容等級"""
    if size_gb is None:
        return {
            "tier": "unknown",
            "label": "展開標籤查看容量",
            "agx_ok": True,
            "rtx4070_ok": True,
            "recommended_target": "jetson_agx",
        }
    if size_gb <= 6.5:
        return {
            "tier": "dual_fast",
            "label": "雙機流暢 (AGX + 4070)",
            "agx_ok": True,
            "rtx4070_ok": True,
            "recommended_target": "both",
        }
    if size_gb <= 10.5:
        return {
            "tier": "rtx4070_main",
            "label": "RTX 4070 滿血主力",
            "agx_ok": True,
            "rtx4070_ok": True,
            "recommended_target": "pc",
        }
    if size_gb <= 15.0:
        return {
            "tier": "hybrid_slow",
            "label": "混算可跑 (較慢)",
            "agx_ok": False,
            "rtx4070_ok": True,
            "recommended_target": "pc",
        }
    return {
        "tier": "too_large",
        "label": "超出機櫃顯存上限",
        "agx_ok": False,
        "rtx4070_ok": False,
        "recommended_target": "none",
    }


def validate_model_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean or not SAFE_MODEL_RE.match(clean) or ".." in clean or "://" in clean or "//" in clean:
        raise ValueError("模型名稱格式不合法（僅允許英數字與 . _ : / -）")
    return clean


def parse_ollama_search_html(raw_html: str) -> List[Dict[str, Any]]:
    """純標準庫解析 ollama.com/search HTML 清單，擷取模型名、簡介、能力標籤與更新時間"""
    results: List[Dict[str, Any]] = []
    seen = set()
    # 每個模型卡片位於 <li ...><a href="/library/<name>" ...>...</a></li>
    blocks = re.findall(r'<li[^>]*>\s*<a\s+href="/library/([a-zA-Z0-9._-]+)"[^>]*>(.*?)</a>\s*</li>', raw_html, re.S)
    for name, body in blocks:
        if not SAFE_BASE_RE.match(name) or name in seen:
            continue
        seen.add(name)

        # 描述文字
        desc_m = re.search(r'<p[^>]*line-clamp-2[^>]*>(.*?)</p>', body, re.S)
        desc = html.unescape(re.sub(r"<[^>]+>", "", desc_m.group(1))).strip() if desc_m else ""
        desc = re.sub(r"\s+", " ", desc)[:220]

        # 能力標籤 (vision / tools / thinking / embedding / cloud)
        caps_raw = re.findall(r'<span[^>]*bg-indigo-50[^>]*>([^<]+)</span>', body)
        caps = [c.strip().lower() for c in caps_raw if c.strip()]
        if "coder" in name.lower() or "code" in name.lower():
            if "code" not in caps:
                caps.append("code")

        # 參數量標籤 (如 4b, 8b, 14b, 32b, 270m)
        sizes_raw = re.findall(r'<span[^>]*>(?:e)?(\d+(?:\.\d+)?[bm])</span>', body, re.I)
        sizes = list(dict.fromkeys([s.lower() for s in sizes_raw]))

        # 更新時間
        upd_m = re.search(r'title="Updated ([^"]+)"[^>]*>([^<]+)<', body)
        updated_full = upd_m.group(1).strip() if upd_m else ""
        updated_short = upd_m.group(2).strip() if upd_m else ""

        # 推估最小/建議大小（若未列參數量，則標 None 待展開標籤）
        est_gb = None
        best_tag = name
        if sizes:
            # 優先挑最接近 4b-8b 的標籤作為預設建議
            scored: List[Tuple[float, str, float]] = []
            for sz in sizes:
                g = estimate_gb_from_param_label(sz)
                if g is not None:
                    scored.append((abs(g - 5.0), sz, g))
            if scored:
                scored.sort(key=lambda x: x[0])
                best_tag = f"{name}:{scored[0][1]}"
                est_gb = scored[0][2]

        results.append({
            "name": name,
            "description": desc,
            "capabilities": caps,
            "sizes": sizes,
            "updated": updated_short,
            "updated_full": updated_full,
            "recommended_tag": best_tag,
            "est_gb": est_gb,
            "fit": evaluate_hardware_fit(est_gb),
            "source_url": f"https://ollama.com/library/{name}",
        })
    return results


def parse_ollama_tags_html(base_name: str, raw_html: str) -> List[Dict[str, Any]]:
    """解析 ollama.com/library/<model>/tags，回傳精確標籤、GB 容量、Context 與硬體適配度"""
    tags: List[Dict[str, Any]] = []
    seen = set()
    # 桌面列格式：value="<base>:<tag>" 後緊跟 size、context、modality 與 digest
    pat = re.compile(
        r'value="(' + re.escape(base_name) + r':[^"]+)"(.*?)(?=value="' + re.escape(base_name) + r':|</section>|</body>|\Z)',
        re.S,
    )
    for m in pat.finditer(raw_html):
        full_tag = m.group(1).strip()
        if full_tag in seen or not SAFE_MODEL_RE.match(full_tag):
            continue
        seen.add(full_tag)
        tail = m.group(2)[:1800]

        size_m = re.search(r'>\s*(\d+(?:\.\d+)?\s*(?:TB|GB|MB|KB))\s*<', tail, re.I)
        size_label = size_m.group(1).replace(" ", "") if size_m else ""
        size_gb = parse_size_to_gb(size_label)

        ctx_m = re.search(r'>\s*(\d+(?:\.\d+)?[KM])\s*<', tail)
        context_len = ctx_m.group(1) if ctx_m else ""

        mod_m = re.search(r'<div[^>]*col-span-2[^>]*>\s*([^<]{2,40}?)\s*</div>', tail)
        modality = re.sub(r"\s+", " ", mod_m.group(1)).strip() if mod_m else "Text"

        dig_m = re.search(r'font-mono[^>]*>([0-9a-f]{8,16})<', tail)
        digest = dig_m.group(1) if dig_m else ""

        upd_m = re.search(r'·&nbsp;([^<]+)<', tail)
        updated = upd_m.group(1).strip() if upd_m else ""

        is_latest = "latest" in full_tag.lower() or (">latest<" in raw_html[max(0, m.start() - 350):m.start() + 50])
        is_cloud = "-cloud" in full_tag.lower() or size_label == ""

        if size_gb is None and not is_cloud:
            size_gb = estimate_gb_from_param_label(full_tag.split(":", 1)[-1])

        tags.append({
            "tag": full_tag,
            "short_tag": full_tag.split(":", 1)[-1],
            "size_label": size_label or ("Cloud" if is_cloud else "--"),
            "size_gb": size_gb,
            "context": context_len,
            "modality": modality,
            "digest": digest,
            "updated": updated,
            "is_latest": is_latest,
            "is_cloud": is_cloud,
            "fit": evaluate_hardware_fit(None if is_cloud else size_gb),
        })
    return tags[:40]


class ModelHubService:
    """即時 AI 模型探索、跨節點串流拉取與每日自動新模型掃描服務"""

    def __init__(self, db, listener, cache_ttl_secs: float = 900.0):
        self.db = db
        self.listener = listener
        self.cache_ttl_secs = cache_ttl_secs
        self._discover_cache: Dict[str, Tuple[float, List[Dict[str, Any]], bool]] = {}
        self._tags_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self._hf_cache: Dict[str, Tuple[float, List[Dict[str, Any]], bool]] = {}

        # AGX Xavier 串流下載任務狀態與取消事件
        self._pull_jobs: Dict[str, Dict[str, Any]] = {}
        self._pull_tasks: Dict[str, asyncio.Task] = {}
        self._pull_cancel_flags: Dict[str, bool] = {}

        # 每日背景自動掃描任務
        self._scanner_task: Optional[asyncio.Task] = None

    def _get_xavier_ollama_url(self) -> str:
        _, url = self.listener.compute_pool._get_xavier_base()
        return url.rstrip("/")

    def _get_installed_model_map(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, List[str]]:
        """回傳 {model_name_or_base: ['jetson_agx', 'pc_id', ...]} 方便前端直接標記「已安裝」"""
        ov = self.listener.compute_pool.get_pool_overview(snapshot=snapshot)
        installed: Dict[str, List[str]] = {}

        def _add(mname: str, nid: str):
            if not mname:
                return
            for key in (mname, mname.split(":")[0]):
                arr = installed.setdefault(key, [])
                if nid not in arr:
                    arr.append(nid)

        for m in (ov.get("base_node") or {}).get("models") or []:
            _add(m.get("name", ""), "jetson_agx")
        for pc in ov.get("elastic_pc_nodes") or []:
            for m in pc.get("models") or []:
                _add(m.get("name", ""), pc.get("id", "pc"))
        return installed

    # ------------------------------------------------------------------
    # 1. 即時抓取 Ollama 官方最新 / 熱門 / 搜尋模型
    # ------------------------------------------------------------------
    async def discover_ollama_models(
        self,
        sort: str = "newest",
        query: str = "",
        capability: str = "",
        force_refresh: bool = False,
        snapshot: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        sort_clean = sort if sort in ("newest", "popular", "curated") else "newest"
        q_clean = re.sub(r"[^a-zA-Z0-9._\-\s]", "", (query or "").strip())[:48]
        cap_clean = capability if capability in ("", "vision", "tools", "thinking", "embedding", "code") else ""

        if sort_clean == "curated" and not q_clean:
            models = [
                {
                    **item,
                    "fit": evaluate_hardware_fit(item.get("est_gb")),
                    "source_url": f"https://ollama.com/library/{item['name']}",
                }
                for item in CURATED_OLLAMA_FALLBACK
            ]
            from_live = False
        else:
            cache_key = f"{sort_clean}:{q_clean.lower()}"
            now = time.time()
            cached = self._discover_cache.get(cache_key)
            if not force_refresh and cached and (now - cached[0]) < self.cache_ttl_secs:
                models, from_live = [dict(x) for x in cached[1]], cached[2]
            else:
                params: Dict[str, str] = {"o": "newest" if sort_clean == "newest" else "popular"}
                if q_clean:
                    params["q"] = q_clean
                models = []
                from_live = False
                try:
                    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                        r = await client.get(
                            "https://ollama.com/search",
                            params=params,
                            headers={"User-Agent": "RackMaster/7.9"},
                        )
                        if r.status_code == 200:
                            models = parse_ollama_search_html(r.text)
                            from_live = True
                except Exception as e:
                    logger.warning(f"抓取 Ollama 官方模型庫失敗 ({cache_key}): {e}")

                if not models and not q_clean:
                    models = [
                        {
                            **item,
                            "fit": evaluate_hardware_fit(item.get("est_gb")),
                            "source_url": f"https://ollama.com/library/{item['name']}",
                        }
                        for item in CURATED_OLLAMA_FALLBACK
                    ]
                self._discover_cache[cache_key] = (now, models, from_live)

        if cap_clean:
            models = [
                m for m in models
                if cap_clean in (m.get("capabilities") or [])
                or (cap_clean == "code" and ("coder" in m["name"].lower() or "code" in (m.get("description") or "").lower()))
            ]

        installed_map = self._get_installed_model_map(snapshot=snapshot)
        enriched = []
        for m in models[:30]:
            item = dict(m)
            item["installed_on"] = installed_map.get(m["name"], [])
            enriched.append(item)

        scan_meta = self.get_daily_scan_status()
        return {
            "ok": True,
            "sort": sort_clean,
            "query": q_clean,
            "capability": cap_clean,
            "from_live": from_live,
            "fetched_at": time.time(),
            "models": enriched,
            "daily_scan": scan_meta,
        }

    async def get_ollama_model_tags(self, base_name: str, force_refresh: bool = False) -> Dict[str, Any]:
        clean = (base_name or "").strip().split(":")[0]
        if not clean or not SAFE_BASE_RE.match(clean):
            raise ValueError("無效的模型家族名稱")

        now = time.time()
        cached = self._tags_cache.get(clean)
        if not force_refresh and cached and (now - cached[0]) < self.cache_ttl_secs:
            tags = cached[1]
        else:
            tags = []
            try:
                async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                    r = await client.get(
                        f"https://ollama.com/library/{clean}/tags",
                        headers={"User-Agent": "RackMaster/7.9"},
                    )
                    if r.status_code == 200:
                        tags = parse_ollama_tags_html(clean, r.text)
            except Exception as e:
                logger.warning(f"抓取模型標籤 {clean} 失敗: {e}")

            if not tags:
                tags = [{
                    "tag": f"{clean}:latest",
                    "short_tag": "latest",
                    "size_label": "--",
                    "size_gb": None,
                    "context": "",
                    "modality": "Text",
                    "digest": "",
                    "updated": "",
                    "is_latest": True,
                    "is_cloud": False,
                    "fit": evaluate_hardware_fit(None),
                }]
            self._tags_cache[clean] = (now, tags)

        return {"ok": True, "model": clean, "tags": tags}

    # ------------------------------------------------------------------
    # 2. HuggingFace 最新趨勢文生圖模型雷達 (Text-to-Image / Diffusers)
    # ------------------------------------------------------------------
    async def discover_hf_image_models(self, query: str = "", force_refresh: bool = False) -> Dict[str, Any]:
        q_clean = re.sub(r"[^a-zA-Z0-9._\-\s/]", "", (query or "").strip())[:48]
        cache_key = q_clean.lower()
        now = time.time()
        cached = self._hf_cache.get(cache_key)
        if not force_refresh and cached and (now - cached[0]) < self.cache_ttl_secs:
            items, from_live = cached[1], cached[2]
        else:
            items = []
            from_live = False
            params: Dict[str, Any] = {
                "pipeline_tag": "text-to-image",
                "sort": "trendingScore" if not q_clean else "likes",
                "direction": "-1",
                "limit": 18,
            }
            if q_clean:
                params["search"] = q_clean
            try:
                async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                    r = await client.get(
                        "https://huggingface.co/api/models",
                        params=params,
                        headers={"User-Agent": "RackMaster/7.9"},
                    )
                    if r.status_code == 200:
                        raw = r.json()
                        for row in raw:
                            mid = str(row.get("id") or "").strip()
                            if not mid:
                                continue
                            tags_l = [str(t).lower() for t in (row.get("tags") or [])]
                            lid = mid.lower()
                            if "flux" in lid or "flux" in tags_l:
                                arch, fit_4070, fit_agx = "FLUX", "partial", "too_large"
                                note = "FLUX 架構：建議 RTX 4070 12GB 量化執行；AGX 2GB 模式不建議"
                            elif "xl" in lid or "sdxl" in tags_l:
                                arch, fit_4070, fit_agx = "SDXL", "optimal", "too_large"
                                note = "SDXL 高畫質架構：RTX 4070 12GB 滿速支援"
                            elif "sd15" in lid or "stable-diffusion-v1" in tags_l or "realistic_vision" in lid or "dreamshaper" in lid:
                                arch, fit_4070, fit_agx = "SD 1.5", "optimal", "optimal"
                                note = "輕量 SD 1.5：RTX 4070 與 AGX Xavier 2GB 安全模式皆可流暢生圖"
                            else:
                                arch, fit_4070, fit_agx = "Diffusers", "partial", "too_large"
                                note = "最新社群文生圖架構，建議先於 RTX 4070 節點測試顯存佔用"
                            items.append({
                                "id": mid,
                                "likes": int(row.get("likes") or 0),
                                "downloads": int(row.get("downloads") or 0),
                                "arch": arch,
                                "diffusers_ready": ("diffusers" in tags_l),
                                "fit_4070": fit_4070,
                                "fit_agx": fit_agx,
                                "note": note,
                                "url": f"https://huggingface.co/{mid}",
                            })
                        from_live = True
            except Exception as e:
                logger.warning(f"抓取 HuggingFace 生圖模型失敗: {e}")

            if not items and not q_clean:
                items = [{**x, "diffusers_ready": True, "url": f"https://huggingface.co/{x['id']}"} for x in CURATED_HF_T2I_FALLBACK]
            self._hf_cache[cache_key] = (now, items, from_live)

        return {"ok": True, "from_live": from_live, "query": q_clean, "models": items}

    # ------------------------------------------------------------------
    # 3. 跨節點串流拉取 (AGX Xavier / RTX 4070 PC / 雙機同步) + 即時進度條 + 刪除
    # ------------------------------------------------------------------
    async def _stream_xavier_pull(self, model_name: str):
        url = f"{self._get_xavier_ollama_url()}/api/pull"
        t0 = time.time()
        self._pull_cancel_flags["jetson_agx"] = False
        self._pull_jobs["jetson_agx"] = {
            "node_id": "jetson_agx",
            "node_name": "Jetson AGX Xavier",
            "active": True,
            "model": model_name,
            "status": "connecting",
            "percent": 0,
            "completed_bytes": 0,
            "total_bytes": 0,
            "speed_mbps": 0.0,
            "eta_secs": None,
            "error": "",
            "started_at": t0,
            "updated_at": t0,
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0)) as client:
                async with client.stream("POST", url, json={"name": model_name, "stream": True}) as resp:
                    if resp.status_code != 200:
                        txt = (await resp.aread()).decode(errors="replace")[:200]
                        raise RuntimeError(f"Ollama 回應錯誤 ({resp.status_code}): {txt}")
                    async for line in resp.aiter_lines():
                        if self._pull_cancel_flags.get("jetson_agx"):
                            self._pull_jobs["jetson_agx"].update({
                                "active": False, "status": "cancelled", "error": "已由使用者取消下載", "updated_at": time.time(),
                            })
                            return
                        if not line or not line.strip():
                            continue
                        try:
                            pkt = json.loads(line)
                        except Exception:
                            continue
                        if pkt.get("error"):
                            raise RuntimeError(str(pkt["error"]))
                        st = str(pkt.get("status") or "downloading")
                        comp = int(pkt.get("completed") or 0)
                        tot = int(pkt.get("total") or 0)
                        now = time.time()
                        elapsed = max(0.2, now - t0)
                        pct = int(round((comp / tot) * 100)) if tot > 0 else (100 if st == "success" else self._pull_jobs["jetson_agx"]["percent"])
                        speed = round((comp / (1024 * 1024)) / elapsed, 2) if comp > 0 else 0.0
                        eta = int((tot - comp) / max(1, comp / elapsed)) if (tot > comp > 0) else None
                        self._pull_jobs["jetson_agx"].update({
                            "status": st,
                            "percent": min(100, max(0, pct)),
                            "completed_bytes": comp,
                            "total_bytes": tot,
                            "speed_mbps": speed,
                            "eta_secs": eta,
                            "updated_at": now,
                        })
            self._pull_jobs["jetson_agx"].update({"active": False, "status": "success", "percent": 100, "eta_secs": 0, "updated_at": time.time()})
            # 清掉快取以便立刻看見剛裝好的模型
            self.listener.compute_pool._last_tags_cache.clear()
        except asyncio.CancelledError:
            self._pull_jobs["jetson_agx"].update({"active": False, "status": "cancelled", "updated_at": time.time()})
        except Exception as e:
            logger.error(f"AGX Xavier 拉取模型 {model_name} 失敗: {e}")
            self._pull_jobs["jetson_agx"].update({
                "active": False, "status": "error", "error": str(e)[:240], "updated_at": time.time(),
            })

    async def start_pull(
        self,
        model_name: str,
        target: str = "jetson_agx",
        actor: str = "admin",
        ip: str = "",
        snapshot: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        clean = validate_model_name(model_name)
        tgt = (target or "jetson_agx").strip()
        started: List[Dict[str, Any]] = []
        warnings: List[str] = []

        want_agx = tgt in ("jetson_agx", "both", "all")
        want_pc = tgt in ("pc", "both", "all") or (tgt not in ("jetson_agx", "both", "all", "pc"))

        if want_agx:
            cur_task = self._pull_tasks.get("jetson_agx")
            if cur_task and not cur_task.done():
                raise ValueError("AGX Xavier 目前已有模型正在下載中，請等待完成或先取消")
            task = asyncio.create_task(self._stream_xavier_pull(clean))
            self._pull_tasks["jetson_agx"] = task
            started.append({"node_id": "jetson_agx", "node_name": "Jetson AGX Xavier", "model": clean})

        if want_pc:
            ov = self.listener.compute_pool.get_pool_overview(snapshot=snapshot)
            pcs = ov.get("elastic_pc_nodes") or []
            targets: List[Dict[str, Any]] = []
            if tgt in ("both", "all"):
                targets = [p for p in pcs if p.get("online")]
            elif tgt == "pc":
                cand = next((p for p in pcs if p.get("online")), pcs[0] if pcs else None)
                if cand:
                    targets = [cand]
            else:
                cand = next((p for p in pcs if p["id"] == tgt), None)
                if cand:
                    targets = [cand]

            online_targets = [p for p in targets if p.get("online")]
            if online_targets:
                for pc_node in online_targets:
                    try:
                        await self.listener.compute_pool.proxy_agent_action(
                            pc_node["id"], "/api/compute/models/pull", {"model": clean}
                        )
                        started.append({"node_id": pc_node["id"], "node_name": pc_node["name"], "model": clean})
                    except Exception as e:
                        warnings.append(f"{pc_node['name']} 拉取啟動失敗：{e}")
            else:
                if tgt not in ("both", "all"):
                    label = targets[0]["name"] if targets else tgt
                    raise ValueError(f"算力節點 ({label}) 目前離線或尚未就緒，請確認連線後再試")
                warnings.append("目前沒有在線的彈性電腦算力節點，已先為常駐 AGX Xavier 啟動下載")

        self.listener.audit_2fa.record(
            actor=actor,
            action="ai_model_hub_pull",
            target=f"{tgt}:{clean}",
            status="success",
            detail=f"started={len(started)}",
            ip=ip,
        )
        return {
            "ok": True,
            "model": clean,
            "target": tgt,
            "started": started,
            "warnings": warnings,
            "message": f"已啟動背景拉取模型 {clean}（{', '.join(x['node_name'] for x in started)}）",
        }

    def cancel_pull(self, node_id: str = "jetson_agx") -> Dict[str, Any]:
        nid = node_id or "jetson_agx"
        self._pull_cancel_flags[nid] = True
        task = self._pull_tasks.get(nid)
        if task and not task.done():
            task.cancel()
        if nid in self._pull_jobs:
            self._pull_jobs[nid]["active"] = False
            self._pull_jobs[nid]["status"] = "cancelled"
        return {"ok": True, "node_id": nid}

    def get_pull_status(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        jobs: List[Dict[str, Any]] = []
        agx_job = self._pull_jobs.get("jetson_agx")
        if agx_job:
            jobs.append(dict(agx_job))
        ov = self.listener.compute_pool.get_pool_overview(snapshot=snapshot)
        for pc in ov.get("elastic_pc_nodes") or []:
            pj = pc.get("pull_job") or {}
            if pj.get("active") or (pj.get("model") and pj.get("status") not in ("idle", "")):
                jobs.append({
                    "node_id": pc["id"],
                    "node_name": pc["name"],
                    "active": bool(pj.get("active")),
                    "model": pj.get("model", ""),
                    "status": pj.get("status", "idle"),
                    "percent": int(pj.get("percent") or 0),
                    "error": pj.get("error", ""),
                })
        return {"ok": True, "jobs": jobs}

    async def delete_model(self, model_name: str, target: str = "jetson_agx", actor: str = "admin", ip: str = "") -> Dict[str, Any]:
        clean = validate_model_name(model_name)
        if target == "jetson_agx":
            url = f"{self._get_xavier_ollama_url()}/api/delete"
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.request("DELETE", url, json={"name": clean})
                if r.status_code not in (200, 204):
                    raise RuntimeError(f"刪除模型失敗 ({r.status_code}): {r.text[:160]}")
            self.listener.compute_pool._last_tags_cache.clear()
        else:
            await self.listener.compute_pool.proxy_agent_action(target, "/api/compute/models/delete", {"model": clean})

        self.listener.audit_2fa.record(
            actor=actor, action="ai_model_hub_delete", target=f"{target}:{clean}", status="success", detail="", ip=ip
        )
        return {"ok": True, "model": clean, "target": target, "message": f"已自 {target} 移除模型 {clean}"}

    # ------------------------------------------------------------------
    # 4. 每日自動背景掃描新模型 (Daily Auto-Scan)
    # ------------------------------------------------------------------
    def get_daily_scan_status(self) -> Dict[str, Any]:
        raw_new = self.db.get_meta("model_hub_new_releases", "[]")
        try:
            new_list = json.loads(raw_new) if raw_new else []
        except Exception:
            new_list = []
        return {
            "enabled": self.db.get_meta("model_hub_daily_scan", "true") != "false",
            "last_scan_at": float(self.db.get_meta("model_hub_last_scan_at", "0") or 0),
            "new_releases": new_list,
            "new_count": len(new_list),
        }

    def acknowledge_new_releases(self) -> Dict[str, Any]:
        self.db.set_meta("model_hub_new_releases", "[]")
        return {"ok": True, "daily_scan": self.get_daily_scan_status()}

    async def run_daily_scan_once(self) -> Dict[str, Any]:
        res = await self.discover_ollama_models(sort="newest", force_refresh=True)
        await self.discover_hf_image_models(force_refresh=True)
        latest_names = [m["name"] for m in res.get("models") or [] if m.get("name")][:20]
        prev_raw = self.db.get_meta("model_hub_known_newest", "")
        prev_set = set(json.loads(prev_raw)) if prev_raw else set()

        new_items: List[str] = []
        if prev_set and latest_names:
            new_items = [n for n in latest_names if n not in prev_set][:10]
        if latest_names:
            merged = list(dict.fromkeys(latest_names + list(prev_set)))[:80]
            self.db.set_meta("model_hub_known_newest", json.dumps(merged, ensure_ascii=False))
        if new_items:
            self.db.set_meta("model_hub_new_releases", json.dumps(new_items, ensure_ascii=False))
        self.db.set_meta("model_hub_last_scan_at", str(time.time()))
        logger.info(f"每日模型雷達掃描完成：抓到 {len(latest_names)} 筆最新模型，新發佈 {len(new_items)} 筆")
        return self.get_daily_scan_status()

    async def _daily_scan_loop(self):
        # 啟動 30 秒後先執行首輪暖機掃描，之後每 24 小時自動執行一次
        try:
            await asyncio.sleep(30)
            while True:
                if self.db.get_meta("model_hub_daily_scan", "true") != "false":
                    try:
                        await self.run_daily_scan_once()
                    except Exception as e:
                        logger.warning(f"每日自動模型掃描異常: {e}")
                await asyncio.sleep(86400)
        except asyncio.CancelledError:
            pass

    def start_daily_scanner(self):
        if self._scanner_task is None or self._scanner_task.done():
            self._scanner_task = asyncio.create_task(self._daily_scan_loop())

    def stop_daily_scanner(self):
        if self._scanner_task and not self._scanner_task.done():
            self._scanner_task.cancel()
        for t in self._pull_tasks.values():
            if t and not t.done():
                t.cancel()
