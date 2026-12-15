# ==============================================================================
#  Rack Master v3.0 - 全機櫃專案與進度追蹤聚合器 (ClusterWorkloadTracker)
#  核心職責：
#    1. 彙整機櫃內每一台主機目前運行的專案、即時狀態與進度百分比
#    2. 整合 Quant / Dev Studio / Firewall / News / AI Marketplace / HA / ComputeQueue
#    3. 透過 15 秒背景 TTL 快取探測外部 AI 服務 (Ollama / OpenClaw / Open WebUI)，
#       零阻塞 2 秒 WebSocket 即時監控主迴圈
# ==============================================================================

import time
import asyncio
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("RackMaster.WorkloadTracker")


class ClusterWorkloadTracker:
    """即時彙整機櫃所有節點運行中的專案與進度條，提供「機架總覽」頁面展示"""

    def __init__(
        self,
        ai_marketplace=None,
        quant=None,
        dev_studio=None,
        firewall=None,
        news=None,
        ha=None,
        compute_queue=None,
        uptime=None,
        docker_fleet=None,
        probe_ttl_secs: float = 15.0,
    ):
        self.ai_marketplace = ai_marketplace
        self.quant = quant
        self.dev_studio = dev_studio
        self.firewall = firewall
        self.news = news
        self.ha = ha
        self.compute_queue = compute_queue
        self.uptime = uptime
        self.docker_fleet = docker_fleet
        self.probe_ttl_secs = probe_ttl_secs

        self._ai_cache: Dict[str, Any] = {}
        self._ai_cache_ts: float = 0.0
        self._probe_task: Optional[asyncio.Task] = None

    def _trigger_ai_probe_if_stale(self, nodes: Dict[str, Any]):
        """非阻塞觸發背景 AI 服務探測 (每 15 秒最多一次)，永不卡頓主輪詢迴圈"""
        if not self.ai_marketplace:
            return
        now = time.time()
        if (now - self._ai_cache_ts) < self.probe_ttl_secs:
            return
        if self._probe_task and not self._probe_task.done():
            return

        async def _run_probe():
            try:
                loop = asyncio.get_running_loop()
                data = await loop.run_in_executor(
                    None, self.ai_marketplace.get_live_status, dict(nodes or {}), True
                )
                self._ai_cache = data or {}
                self._ai_cache_ts = time.time()
            except Exception as e:
                logger.debug(f"[WorkloadTracker] AI 服務背景探測略過: {e}")

        try:
            self._probe_task = asyncio.create_task(_run_probe())
        except RuntimeError:
            # 測試環境若無執行中 event loop 則略過背景排程
            pass

    def _safe_dev_studio_jobs(self) -> List[Dict[str, Any]]:
        if not self.dev_studio:
            return []
        try:
            return self.dev_studio.list_jobs(limit=5)
        except Exception:
            return []

    def _dev_job_progress(self, job: Dict[str, Any]) -> int:
        status = job.get("status", "")
        it = int(job.get("iteration") or 1)
        mx = max(1, int(job.get("max_iterations") or 3))
        if status in ("passed", "pushed"):
            return 100
        if status == "failed":
            return 100
        if status == "testing":
            return min(92, int(((it - 0.15) / mx) * 100))
        if status == "fixing":
            return min(85, int(((it - 0.4) / mx) * 100))
        if status == "generating":
            return max(15, min(65, int(((it - 0.6) / mx) * 100)))
        return 10

    def _build_master_projects(self, dev_jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        projects: List[Dict[str, Any]] = []

        # 1. OKX 量化模擬引擎
        if self.quant:
            try:
                pf = self.quant._get_portfolio_state("champion")
                demo = self.quant._get_demo_stats()
                mode = (self.quant.public_cfg.get("execution_mode") or "paper").upper()
                days = float(demo.get("demo_running_days", 0.0))
                closed = int(demo.get("closed_trades", 0))
                day_pct = min(100, int((days / 14.0) * 100))
                ks = bool(self.quant.firewall.kill_switch_active)
                br = bool(self.quant.firewall.daily_breaker_tripped or self.quant.firewall.drawdown_breaker_tripped)
                status = "alert" if (ks or br) else "running"
                detail = (
                    "急停/熔斷保護已觸發"
                    if (ks or br)
                    else f"{mode} · 淨值 {pf['equity_usdt']:,.1f} U · 考核 Day {days:.1f}/14 ({closed} 筆)"
                )
                projects.append({
                    "id": "quant_engine",
                    "name": "OKX 量化模擬引擎",
                    "category": "Finance",
                    "status": status,
                    "progress_pct": max(5, day_pct),
                    "detail": detail,
                    "target_tab": "quant",
                    "active_work": not (ks or br),
                })
            except Exception:
                pass

        # 2. AI 開發工廠編排與隔離沙盒
        if self.dev_studio:
            active_dev = next((j for j in dev_jobs if j.get("status") in ("generating", "fixing", "testing")), None)
            if active_dev:
                pct = self._dev_job_progress(active_dev)
                projects.append({
                    "id": f"dev_{active_dev['job_id']}",
                    "name": f"AI 開發工廠 · {active_dev.get('project_slug', 'project')}",
                    "category": "Workspace",
                    "status": "busy",
                    "progress_pct": pct,
                    "detail": f"第 {active_dev.get('iteration', 1)}/{active_dev.get('max_iterations', 3)} 輪 · {active_dev.get('status')}",
                    "target_tab": "devstudio",
                    "active_work": True,
                })
            else:
                latest = dev_jobs[0] if dev_jobs else None
                if latest:
                    st_label = "已推送 GitHub" if latest.get("status") == "pushed" else ("驗證通過" if latest.get("status") == "passed" else latest.get("status"))
                    projects.append({
                        "id": "dev_studio_idle",
                        "name": "AI 開發工廠沙盒",
                        "category": "Workspace",
                        "status": "running",
                        "progress_pct": 100 if latest.get("status") in ("passed", "pushed") else 50,
                        "detail": f"最近：{latest.get('project_slug')} ({st_label})",
                        "target_tab": "devstudio",
                        "active_work": False,
                    })
                else:
                    projects.append({
                        "id": "dev_studio_idle",
                        "name": "AI 開發工廠沙盒",
                        "category": "Workspace",
                        "status": "idle",
                        "progress_pct": 100,
                        "detail": "AST 安全閘門與隔離沙盒待命中",
                        "target_tab": "devstudio",
                        "active_work": False,
                    })

        # 3. 雙層智慧防火牆
        if self.firewall:
            try:
                blocked_n = len(getattr(self.firewall, "_blocked_cache", {}) or {})
                rules_n = len(self.firewall.list_rules())
                projects.append({
                    "id": "firewall_waf",
                    "name": "雙層智慧防火牆",
                    "category": "Security",
                    "status": "running",
                    "progress_pct": 100,
                    "detail": f"WAF 防爆破防護中 · 封鎖 {blocked_n} IP · {rules_n} 條規則",
                    "target_tab": "firewall",
                    "active_work": False,
                })
            except Exception:
                pass

        # 4. 每日國際新聞情報
        if self.news:
            try:
                art_count = len(self.news.list_articles(limit=200))
                b_time = self.news.cfg.get("daily_briefing_time", "08:00")
                projects.append({
                    "id": "global_news",
                    "name": "國際新聞情報聚合",
                    "category": "Workspace",
                    "status": "running",
                    "progress_pct": 100 if art_count > 0 else 20,
                    "detail": f"已快取 {art_count} 則頭條 · 每日 {b_time} 晨報",
                    "target_tab": "news",
                    "active_work": False,
                })
            except Exception:
                pass

        return projects

    def _build_xavier_projects(self, online: bool) -> List[Dict[str, Any]]:
        projects: List[Dict[str, Any]] = []
        cq = self.compute_queue.get_status() if self.compute_queue else {}
        active_job = cq.get("active_job")
        queued_cnt = int(cq.get("queued_count") or 0)

        # 1. 算力佇列執行中任務 (最優先置頂顯示!)
        if active_job:
            q_hint = f"（排隊 +{queued_cnt}）" if queued_cnt > 0 else ""
            projects.append({
                "id": active_job["job_id"],
                "name": active_job["title"],
                "category": "AI Compute",
                "status": "busy",
                "progress_pct": int(active_job.get("progress_pct", 10)),
                "detail": f"{active_job.get('stage', '執行中')} {q_hint}".strip(),
                "target_tab": active_job.get("target_tab", "devstudio"),
                "active_work": True,
            })

        # 2. Quant 自我學習訓練器
        if self.quant:
            ts = self.quant.training_status or {}
            if ts.get("running"):
                projects.append({
                    "id": "quant_trainer_active",
                    "name": "Quant Walk-Forward 自我學習",
                    "category": "Finance",
                    "status": "busy",
                    "progress_pct": 55,
                    "detail": ts.get("message", "訓練進行中..."),
                    "target_tab": "quant",
                    "active_work": True,
                })
            else:
                last_m = ts.get("last_model_id") or ""
                wk_time = self.quant.public_cfg.get("weekly_train_time", "03:00")
                detail = f"最新：{last_m}" if last_m else f"每週自動喚醒排程 ({wk_time})"
                projects.append({
                    "id": "quant_trainer_sched",
                    "name": "Quant GBDT 模型訓練器",
                    "category": "Finance",
                    "status": "running" if online else "sleep",
                    "progress_pct": 100 if last_m else 0,
                    "detail": detail,
                    "target_tab": "quant",
                    "active_work": False,
                })

        # 3. Ollama 本地大模型引擎
        ollama = (self._ai_cache or {}).get("ollama") or {}
        ollama_on = bool(ollama.get("online"))
        models = [m.get("name") for m in (ollama.get("models") or []) if m.get("name")]
        running_objs = [m for m in (ollama.get("running") or []) if m.get("name")]
        running_m = [m.get("name") for m in running_objs]
        vram_bytes = sum(int(m.get("size_vram") or 0) for m in running_objs)
        if ollama_on:
            if running_m:
                vram_tag = f" · GPU VRAM {vram_bytes / (1024 ** 3):.1f}G" if vram_bytes > 0 else " · CPU"
                m_desc = f"常駐 {', '.join(running_m)}{vram_tag}"
            else:
                m_desc = f"就緒 {len(models)} 模型 ({', '.join(models[:2])})"
            projects.append({
                "id": "xavier_ollama",
                "name": "Ollama 本地推論引擎",
                "category": "AI Compute",
                "status": "running",
                "progress_pct": 100,
                "detail": m_desc + (f" · 排隊 {queued_cnt}" if queued_cnt > 0 and not active_job else ""),
                "target_tab": "ai",
                "active_work": bool(running_m),
            })
        else:
            projects.append({
                "id": "xavier_ollama",
                "name": "Ollama 本地推論引擎",
                "category": "AI Compute",
                "status": "sleep" if not online else "idle",
                "progress_pct": 0,
                "detail": "節點休眠或待命中 (:11435)",
                "target_tab": "ai",
                "active_work": False,
            })

        return projects

    def _build_nano_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        projects: List[Dict[str, Any]] = []
        oc = (self._ai_cache or {}).get("openclaw") or {}
        online = bool(node.get("online"))

        projects.append({
            "id": "nano_openclaw",
            "name": "OpenClaw 智慧代理中樞",
            "category": "Workspace",
            "status": "running" if oc.get("online") else ("sleep" if not online else "idle"),
            "progress_pct": 100 if oc.get("online") else 0,
            "detail": "運行中 (:18789) · 已卸載 Open WebUI 釋放記憶體" if oc.get("online") else "未連線或休眠 (:18789)",
            "target_tab": "openclaw",
            "active_work": bool(oc.get("online")),
        })

        containers = node.get("docker") or node.get("containers") or []
        if isinstance(containers, list) and containers:
            up_cnt = sum(1 for c in containers if "up" in str(c.get("status", "")).lower() or c.get("state") == "running")
            projects.append({
                "id": "nano_docker",
                "name": "Docker 邊緣容器群",
                "category": "Infrastructure",
                "status": "running",
                "progress_pct": int((up_cnt / max(1, len(containers))) * 100),
                "detail": f"{up_cnt}/{len(containers)} 容器運行中",
                "target_tab": "docker",
                "active_work": False,
            })
        return projects

    def _build_kali_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        """彙整 Kali Pi 4 (8GB) 上所有實際運行的服務（Open WebUI / AdGuard / Kuma / Memos / n8n / RustDesk / 蜜罐 / HA Tunnel）"""
        online = bool(node.get("online"))
        wu = (self._ai_cache or {}).get("open_webui") or {}

        # 從既有 Docker 快取讀取即時容器狀態（零額外網路開銷）
        running_containers = set()
        try:
            fleet = getattr(self.docker_fleet, "_cache", None) or {}
            for c in (fleet.get("containers") or []):
                if c.get("device_id") == "kali_pi4_8g" and c.get("state") == "running":
                    running_containers.add(str(c.get("name") or "").lower())
        except Exception:
            pass

        def _svc_up(container_name: str, fallback_online: bool = True) -> bool:
            if not online:
                return False
            if running_containers:
                return container_name in running_containers
            return fallback_online

        wu_up = bool(wu.get("online")) or _svc_up("open-webui", online)
        ag_up = _svc_up("adguardhome", online)
        ku_up = _svc_up("uptime-kuma", online)
        me_up = _svc_up("memos", online)
        n8_up = _svc_up("n8n", online)
        rd_up = _svc_up("rustdesk-hbbs", online)

        return [
            {
                "id": "kali_openwebui",
                "name": "Open WebUI AI 對話台",
                "category": "Workspace",
                "status": "running" if wu_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if wu_up else 0,
                "detail": "運行中 (:3000) · 8GB RAM 高速承載" if wu_up else "未連線 (:3000)",
                "target_tab": "openwebui",
                "active_work": wu_up,
            },
            {
                "id": "kali_adguard",
                "name": "AdGuard Home 去廣告 DNS",
                "category": "Security",
                "status": "running" if ag_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if ag_up else 0,
                "detail": "全屋 DNS 廣告攔截防護中 (:53 / :3080)" if ag_up else "未運行 (:3080)",
                "target_tab": "netsec",
                "active_work": False,
            },
            {
                "id": "kali_uptime_kuma",
                "name": "Uptime Kuma 狀態看板",
                "category": "Infrastructure",
                "status": "running" if ku_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if ku_up else 0,
                "detail": "status.nono.me.uk 服務監控中 (:3001)" if ku_up else "未運行 (:3001)",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_memos",
                "name": "Memos 私有雲端筆記",
                "category": "Workspace",
                "status": "running" if me_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if me_up else 0,
                "detail": "notes.nono.me.uk 運行中 (:5230)" if me_up else "未運行 (:5230)",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_n8n",
                "name": "n8n 自動化流程引擎",
                "category": "Workspace",
                "status": "running" if n8_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if n8_up else 0,
                "detail": "n8n.nono.me.uk 排程工作流就緒 (:5678)" if n8_up else "未運行 (:5678)",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_rustdesk",
                "name": "RustDesk 私有遠端中繼",
                "category": "Infrastructure",
                "status": "running" if rd_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if rd_up else 0,
                "detail": "加密中繼 hbbs/hbbr 待命中 (:21115-21119)" if rd_up else "未運行",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_honeypot_ha",
                "name": "Canary 誘捕蜜罐 & HA Tunnel",
                "category": "Security",
                "status": "running" if online else "offline",
                "progress_pct": 100 if online else 0,
                "detail": "蜜罐監聽 (:2222/2323/8088) · Cloudflare 雙活備援 + 中控熱備" if online else "節點離線",
                "target_tab": "netsec",
                "active_work": False,
            },
        ]

    def _build_ha_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        return [
            {
                "id": "ha_core",
                "name": "Home Assistant 智慧家庭中樞",
                "category": "Infrastructure",
                "status": "running" if online else "offline",
                "progress_pct": 100 if online else 0,
                "detail": "智慧開關與機櫃雙向聯動就緒 (:8123)" if online else "節點離線",
                "target_tab": "ha",
                "active_work": False,
            },
            {
                "id": "google_home_matter",
                "name": "Google Home Matter 橋接器",
                "category": "Infrastructure",
                "status": "running" if online else "offline",
                "progress_pct": 100 if online else 0,
                "detail": "區網 Matter Bridge 直連 Google Nest Mini (:8482)" if online else "節點離線",
                "target_tab": "ha",
                "active_work": False,
            },
        ]

    def _build_generic_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        cpu = float(node.get("cpu_percent") or 0.0)
        mem = float(node.get("mem_percent") or 0.0)
        ntype = str(node.get("type") or "").lower()
        name = str(node.get("name") or "").lower()

        if ntype == "x86_minipc" or "windows" in name or "pc" in name:
            return [{
                "id": f"agent_{node.get('id')}",
                "name": "Universal Agent 工作站遙測",
                "category": "Infrastructure",
                "status": "running" if online else "sleep",
                "progress_pct": 100 if online else 0,
                "detail": f"CPU {cpu:.0f}% · RAM {mem:.0f}% · 背景常駐" if online else "工作站休眠 / 離線",
                "target_tab": "overview",
                "active_work": False,
            }]

        return [{
            "id": f"node_rt_{node.get('id')}",
            "name": "節點核心遙測代理",
            "category": "Infrastructure",
            "status": "running" if online else "offline",
            "progress_pct": 100 if online else 0,
            "detail": f"CPU {cpu:.0f}% · RAM {mem:.0f}%" if online else "節點未連線",
            "target_tab": "overview",
            "active_work": False,
        }]

    def build_summary(self, nodes: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """產出按節點歸屬的專案與進度清單 + 頂部跨機活躍工作總覽"""
        nodes = nodes or {}
        self._trigger_ai_probe_if_stale(nodes)
        dev_jobs = self._safe_dev_studio_jobs()

        by_node: Dict[str, List[Dict[str, Any]]] = {}
        active_tasks: List[Dict[str, Any]] = []
        total_projects = 0
        running_projects = 0

        for nid, node in nodes.items():
            nid_l = str(nid).lower()
            name_l = str(node.get("name") or "").lower()
            ntype = str(node.get("type") or "").lower()
            online = bool(node.get("online"))

            if ntype == "master" or nid_l == "master_pi":
                items = self._build_master_projects(dev_jobs)
            elif "xavier" in nid_l or "xavier" in name_l or nid_l == "jetson_agx":
                items = self._build_xavier_projects(online)
            elif "nano" in nid_l or "nano" in name_l or nid_l == "jetson_nano":
                items = self._build_nano_projects(node)
            elif "kali" in nid_l or "kali" in name_l:
                items = self._build_kali_projects(node)
            elif "ha" in nid_l or "home assistant" in name_l:
                items = self._build_ha_projects(node)
            else:
                items = self._build_generic_projects(node)

            by_node[nid] = items
            total_projects += len(items)
            for p in items:
                if p.get("status") in ("running", "busy"):
                    running_projects += 1
                if p.get("status") in ("busy", "alert") or p.get("id") == "quant_engine":
                    active_tasks.append({
                        **p,
                        "node_id": nid,
                        "node_name": node.get("name") or nid,
                    })

        # 排序：busy / alert 任務置頂，其次 quant_engine
        prio = {"busy": 0, "alert": 1, "running": 2, "idle": 3, "sleep": 4, "offline": 5}
        active_tasks.sort(key=lambda x: prio.get(x.get("status", "idle"), 9))

        cq_status = self.compute_queue.get_status() if self.compute_queue else {"busy": False, "queued_count": 0}
        return {
            "updated_at": time.time(),
            "total_projects": total_projects,
            "running_projects": running_projects,
            "active_tasks": active_tasks[:8],
            "by_node": by_node,
            "compute_queue": cq_status,
        }
