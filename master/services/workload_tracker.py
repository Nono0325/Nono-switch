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
        self.nas_portal = None
        self.ai_watchdog = None
        self.failover_sync = None
        self.compute_pool = None
        self.probe_ttl_secs = probe_ttl_secs

        self._ai_cache: Dict[str, Any] = {}
        self._ai_cache_ts: float = 0.0
        self._probe_task: Optional[asyncio.Task] = None
        self._master_stats_cache: Dict[str, Any] = {}
        self._master_stats_ts: float = 0.0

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

    def _mem_pct(self, node: Dict[str, Any]) -> float:
        mem = node.get("memory")
        if isinstance(mem, dict) and mem.get("percent") is not None:
            try:
                return float(mem.get("percent") or 0.0)
            except Exception:
                pass
        try:
            return float(node.get("mem_percent") or 0.0)
        except Exception:
            return 0.0

    def _uptime_info(self, service_id: str) -> Optional[Dict[str, Any]]:
        try:
            res = getattr(self.uptime, "_last_results", None) or {}
            return res.get(service_id)
        except Exception:
            return None

    def _managed_svc_up(self, node: Dict[str, Any], svc_key: str, fallback: bool = True) -> bool:
        ms = node.get("managed_services")
        if isinstance(ms, dict) and svc_key in ms:
            val = ms[svc_key]
            if isinstance(val, dict):
                return bool(val.get("active", val.get("up", fallback)))
            return bool(val)
        return fallback

    def _get_cached_master_stats(self) -> Dict[str, Any]:
        """10 秒 TTL 快取慢速 SQLite 統計查詢（避免每 2 秒全表掃描 200 篇新聞或重算規則數）"""
        now = time.time()
        if self._master_stats_cache and (now - self._master_stats_ts) < 10.0:
            return self._master_stats_cache
        stats: Dict[str, Any] = {
            "dev_jobs": self._safe_dev_studio_jobs(),
            "fw_rules_n": 0,
            "news_count": 0,
            "watchdog_open": 0,
        }
        if self.firewall:
            try:
                stats["fw_rules_n"] = len(self.firewall.list_rules())
            except Exception:
                pass
        if self.news:
            try:
                db = getattr(self.news, "db", None)
                if db is not None:
                    with db._lock, db._connect() as conn:
                        row = conn.execute("SELECT COUNT(*) FROM news_articles").fetchone()
                        stats["news_count"] = int(row[0]) if row else 0
                else:
                    stats["news_count"] = len(self.news.list_articles(limit=200))
            except Exception:
                pass
        if self.ai_watchdog:
            try:
                db = getattr(self.ai_watchdog, "db", None)
                if db is not None:
                    with db._lock, db._connect() as conn:
                        row = conn.execute("SELECT COUNT(*) FROM ai_watchdog_incidents WHERE status = 'open'").fetchone()
                        stats["watchdog_open"] = int(row[0]) if row else 0
                else:
                    stats["watchdog_open"] = len([i for i in self.ai_watchdog.list_incidents(limit=20) if i.get("status") == "open"])
            except Exception:
                pass
        self._master_stats_cache = stats
        self._master_stats_ts = now
        return stats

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

        # 1. OKX 實盤／模擬量化引擎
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
                sync_err = getattr(self.quant, "okx_sync_error", None)
                oa = getattr(self.quant, "okx_account_cache", None)
                if ks or br:
                    status = "alert"
                    detail = "急停/熔斷保護已觸發"
                elif sync_err and sync_err.get("is_ip_whitelist"):
                    status = "alert"
                    detail = f"{mode} · ⚠️ IP 白名單阻擋 ({sync_err.get('detected_ip') or '50110'})"
                elif mode == "LIVE" and isinstance(oa, dict):
                    status = "running"
                    tot = float(oa.get("total_eq_usd") or 0.0)
                    verd = oa.get("verdict") or "持平"
                    fills = int(oa.get("fills_24h_count") or 0)
                    detail = f"LIVE · 真實資產 ${tot:,.2f} USD ({verd}) · 24h {fills} 筆成交"
                else:
                    status = "running"
                    detail = f"{mode} · 淨值 {pf['equity_usdt']:,.1f} U · 考核 Day {days:.1f}/14 ({closed} 筆)"
                projects.append({
                    "id": "quant_engine",
                    "name": "OKX 實盤量化引擎" if mode == "LIVE" else "OKX 量化模擬引擎",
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
        mstats = self._get_cached_master_stats()
        if self.firewall:
            try:
                blocked_n = len(getattr(self.firewall, "_blocked_cache", {}) or {})
                rules_n = int(mstats.get("fw_rules_n", 0))
                projects.append({
                    "id": "firewall_waf",
                    "name": "雙層智慧防火牆",
                    "category": "Security",
                    "status": "running",
                    "progress_pct": 100,
                    "detail": f"WAF 防爆破防護中 · 封鎖 {blocked_n} IP · {rules_n} 條規則",
                    "target_tab": "netsec",
                    "active_work": False,
                })
            except Exception:
                pass

        # 4. Nono Cloud NAS 私有雲入口 (:8090)
        nas_u = self._uptime_info("nas_portal")
        nas_ok = True if nas_u is None else bool(nas_u.get("up"))
        nas_lat = f" · {int(nas_u.get('latency_ms', 0))}ms" if nas_u and nas_ok else ""
        projects.append({
            "id": "master_cloud_nas",
            "name": "Nono Cloud NAS 私有雲",
            "category": "Storage",
            "status": "running" if nas_ok else "alert",
            "progress_pct": 100 if nas_ok else 0,
            "detail": f"獨立 NAS 入口運行中 (:8090){nas_lat} · OTP 驗證 & QR 分享" if nas_ok else "NAS 入口 (:8090) 探測異常",
            "target_tab": "nas",
            "active_work": False,
        })

        # 5. 每日國際新聞情報 & 講義秒查
        if self.news:
            try:
                art_count = int(mstats.get("news_count", 0))
                b_time = self.news.cfg.get("daily_briefing_time", "08:00")
                projects.append({
                    "id": "global_news",
                    "name": "國際新聞 & GitHub 情報中樞",
                    "category": "Workspace",
                    "status": "running",
                    "progress_pct": 100 if art_count > 0 else 20,
                    "detail": f"已快取 {art_count} 則頭條 · 每日 {b_time} 晨報 · 含課程講義秒查",
                    "target_tab": "news",
                    "active_work": False,
                })
            except Exception:
                pass

        # 6. 2.8 吋實體觸控螢幕 (rack-tft.service)
        projects.append({
            "id": "master_tft_ui",
            "name": "2.8 吋實體觸控螢幕",
            "category": "Infrastructure",
            "status": "running",
            "progress_pct": 100,
            "detail": "ILI9341 SPI0 + XPT2046 觸控儀表板 & 異常一鍵 AI 修復",
            "target_tab": "tft",
            "active_work": False,
        })

        # 7. AI 維運看門狗 & Kali 熱備同步
        open_inc = int(mstats.get("watchdog_open", 0))
        fo_note = "Kali SQLite 熱備就緒"
        try:
            if self.failover_sync:
                fs = self.failover_sync.get_status()
                if fs.get("last_status") == "ok":
                    fo_note = f"熱備同步正常 ({fs.get('last_size_kb', 0) / 1024:.1f} MB)"
        except Exception:
            pass
        projects.append({
            "id": "master_watchdog_failover",
            "name": "AI 維運看門狗 & 熱備同步",
            "category": "Security",
            "status": "alert" if open_inc > 0 else "running",
            "progress_pct": 100,
            "detail": f"待處理告警 {open_inc} 筆 · {fo_note}" if open_inc > 0 else f"全機櫃自動巡檢中 · {fo_note}",
            "target_tab": "energy",
            "active_work": open_inc > 0,
        })

        return projects

    def _build_xavier_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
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

        # 2. Ollama 本地大模型引擎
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

        # 3. 本地 HD 文生圖 AI 引擎 (rack-sd-worker.service :7860)
        sd_up = online and self._managed_svc_up(node, "rack-sd-worker", True)
        projects.append({
            "id": "xavier_sd_worker",
            "name": "本地 HD 文生圖 AI 引擎",
            "category": "AI Compute",
            "status": "running" if sd_up else ("sleep" if not online else "idle"),
            "progress_pct": 100 if sd_up else 0,
            "detail": "Volta CUDA 2GB 安全模式待命 (:7860)" if sd_up else "文生圖引擎未運行 (:7860)",
            "target_tab": "ai",
            "active_work": False,
        })

        # 4. PCIe 雙 1TB NVMe NAS 儲存陣列
        disks = ((node.get("storage") or {}).get("disks")) or []
        nvme_disks = [d for d in disks if "nvme" in str(d.get("device", "")).lower() or "ssd" in str(d.get("type", "")).lower()]
        if nvme_disks:
            tot_gb = sum(float(d.get("total_gb") or 0) for d in nvme_disks)
            used_gb = sum(float(d.get("used_gb") or 0) for d in nvme_disks)
            pct = int((used_gb / max(1.0, tot_gb)) * 100)
            nas_detail = f"{len(nvme_disks)} 顆 NVMe 掛載中 · 已用 {used_gb:.0f}/{tot_gb:.0f} GB ({pct}%)"
        else:
            pct = 100 if online else 0
            nas_detail = "/mnt/Xavier & /mnt/nas_ssd1t 雙 1TB NVMe 掛載就緒" if online else "節點離線"
        projects.append({
            "id": "xavier_nvme_nas",
            "name": "PCIe 雙 1TB NVMe NAS 陣列",
            "category": "Storage",
            "status": "running" if online else "offline",
            "progress_pct": max(5, min(100, pct)) if online else 0,
            "detail": nas_detail,
            "target_tab": "nas",
            "active_work": False,
        })

        # 5. Quant 自我學習訓練器 & Restic 時光機備份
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

        restic_up = online and self._managed_svc_up(node, "rack-restic-backup", True)
        projects.append({
            "id": "xavier_restic_backup",
            "name": "Restic 自動時光機快照",
            "category": "Storage",
            "status": "running" if restic_up else ("sleep" if not online else "idle"),
            "progress_pct": 100 if restic_up else 0,
            "detail": "排程加密去重快照守護中 (rack-restic-backup.timer)" if restic_up else "備份排程未啟用",
            "target_tab": "nas",
            "active_work": False,
        })

        return projects

    def _build_nano_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        projects: List[Dict[str, Any]] = []
        oc = (self._ai_cache or {}).get("openclaw") or {}
        oc_u = self._uptime_info("openclaw")
        online = bool(node.get("online"))
        oc_on = bool(oc.get("online")) or (bool(oc_u.get("up")) if oc_u else False)
        pair_up = online and self._managed_svc_up(node, "openclaw-auto-pair", True)
        pair_tag = " · 自動配對守護就緒" if pair_up else ""

        projects.append({
            "id": "nano_openclaw",
            "name": "OpenClaw 智慧代理中樞",
            "category": "Workspace",
            "status": "running" if oc_on else ("sleep" if not online else "idle"),
            "progress_pct": 100 if oc_on else 0,
            "detail": f"運行中 (:18789){pair_tag}" if oc_on else "未連線或休眠 (:18789)",
            "target_tab": "openclaw",
            "active_work": oc_on,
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
        """彙整 Kali Pi 4 (8GB) 上所有實際運行的服務（結合 Docker Fleet + Uptime + Agent systemd 狀態）"""
        online = bool(node.get("online"))
        wu = (self._ai_cache or {}).get("open_webui") or {}

        running_containers = set()
        try:
            fleet = getattr(self.docker_fleet, "_cache", None) or {}
            for c in (fleet.get("containers") or []):
                if c.get("device_id") == "kali_pi4_8g" and c.get("state") == "running":
                    running_containers.add(str(c.get("name") or "").lower())
        except Exception:
            pass

        def _svc_up(container_name: str, uptime_id: Optional[str] = None, fallback_online: bool = True) -> bool:
            if not online:
                return False
            if running_containers:
                return container_name in running_containers
            if uptime_id:
                u = self._uptime_info(uptime_id)
                if u is not None:
                    return bool(u.get("up"))
            return fallback_online

        wu_up = bool(wu.get("online")) or _svc_up("open-webui", "open_webui", online)
        ag_up = _svc_up("adguardhome", "adguard_dns", online)
        ku_up = _svc_up("uptime-kuma", "uptime_kuma", online)
        me_up = _svc_up("memos", "memos_notes", online)
        n8_up = _svc_up("n8n", "n8n_auto", online)
        rd_up = _svc_up("rustdesk-hbbs", None, online)
        hp_up = online and self._managed_svc_up(node, "rack-canary-honeypot", True)
        cf_up = online and self._managed_svc_up(node, "cloudflared", True)

        return [
            {
                "id": "kali_openwebui",
                "name": "Open WebUI AI 對話台",
                "category": "Workspace",
                "status": "running" if wu_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if wu_up else 0,
                "detail": "運行中 (:3000) · 8GB RAM 高速承載" if wu_up else "未連線 (:3000)",
                "target_tab": "openwebui",
                "active_work": wu_up,
            },
            {
                "id": "kali_adguard",
                "name": "AdGuard Home 去廣告 DNS",
                "category": "Security",
                "status": "running" if ag_up else ("offline" if not online else "alert"),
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
                "detail": "Uptime Kuma 服務監控中 (:3001)" if ku_up else "未運行 (:3001)",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_memos",
                "name": "Memos 私有雲端筆記",
                "category": "Workspace",
                "status": "running" if me_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if me_up else 0,
                "detail": "Memos 雲端筆記運行中 (:5230)" if me_up else "未運行 (:5230)",
                "target_tab": "docker",
                "active_work": False,
            },
            {
                "id": "kali_n8n",
                "name": "n8n 自動化流程引擎",
                "category": "Workspace",
                "status": "running" if n8_up else ("offline" if not online else "idle"),
                "progress_pct": 100 if n8_up else 0,
                "detail": "n8n 排程工作流就緒 (:5678)" if n8_up else "未運行 (:5678)",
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
                "id": "kali_honeypot",
                "name": "Canary 區網誘捕蜜罐",
                "category": "Security",
                "status": "running" if hp_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if hp_up else 0,
                "detail": "蜜罐監聽中 (:2222 / :2323 / :8088)" if hp_up else "蜜罐守護未啟動",
                "target_tab": "netsec",
                "active_work": False,
            },
            {
                "id": "kali_ha_tunnel_failover",
                "name": "Cloudflare 雙活備援 & 中控熱備",
                "category": "Infrastructure",
                "status": "running" if cf_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if cf_up else 0,
                "detail": "Tunnel HA Replica 運行中 · /opt/rack-failover 待命接管" if cf_up else "Cloudflared 備援通道離線",
                "target_tab": "settings",
                "active_work": False,
            },
        ]

    def _build_ha_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        ha_u = self._uptime_info("home_assistant")
        mt_u = self._uptime_info("matter_hub")

        running_ha = set()
        try:
            fleet = getattr(self.docker_fleet, "_cache", None) or {}
            for c in (fleet.get("containers") or []):
                if c.get("device_id") == "rpi_4g_ha" and c.get("state") == "running":
                    running_ha.add(str(c.get("name") or "").lower())
        except Exception:
            pass

        ha_up = online and (
            ("homeassistant" in running_ha) if running_ha else (bool(ha_u.get("up")) if ha_u is not None else True)
        )
        mt_up = online and (
            (bool(mt_u.get("up")) if mt_u is not None else ("matter-hub" in running_ha if running_ha else True))
        )
        cf_up = online and self._managed_svc_up(node, "cloudflared", True)

        mt_lat = f" · {int(mt_u.get('latency_ms', 0))}ms" if mt_u and mt_up else ""
        return [
            {
                "id": "ha_core",
                "name": "Home Assistant 智慧家庭中樞",
                "category": "Infrastructure",
                "status": "running" if ha_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if ha_up else 0,
                "detail": "智慧開關與機櫃雙向聯動就緒 (:8123)" if ha_up else "Home Assistant (:8123) 無法連線",
                "target_tab": "ha",
                "active_work": False,
            },
            {
                "id": "google_home_matter",
                "name": "Google Home Matter 橋接器",
                "category": "Infrastructure",
                "status": "running" if mt_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if mt_up else 0,
                "detail": f"區網 IPv6 Matter Bridge 在線 (:8482 / :5540){mt_lat}" if mt_up else "Matter Bridge (:8482) 探測異常",
                "target_tab": "ha",
                "active_work": False,
            },
            {
                "id": "ha_cloudflared_primary",
                "name": "Cloudflare Tunnel 主通道",
                "category": "Security",
                "status": "running" if cf_up else ("offline" if not online else "alert"),
                "progress_pct": 100 if cf_up else 0,
                "detail": "零信任加密外網主通道運行中 (cloudflared)" if cf_up else "Cloudflared 主通道未運行",
                "target_tab": "netsec",
                "active_work": False,
            },
        ]

    def _build_pc_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        cpu = float(node.get("cpu_percent") or 0.0)
        mem = self._mem_pct(node)
        gpu = node.get("gpu") or {}
        cp = node.get("compute_pool") or {}
        vram_u = gpu.get("vram_used_mb")
        vram_t = gpu.get("vram_total_mb")
        gpu_temp = gpu.get("temp_c")
        gpu_tag = ""
        if vram_t:
            gpu_tag = f" · VRAM {int(vram_u or 0)}/{int(vram_t)}MB"
            if gpu_temp:
                gpu_tag += f" {gpu_temp}°C"

        pool_enabled = bool(cp.get("enabled") or cp.get("ollama_online"))
        yielding = bool(cp.get("yielding_to_game"))
        if not online:
            pool_status, pool_pct, pool_detail = "sleep", 0, "工作站休眠中（支援 WoL 一鍵喚醒算力）"
        elif yielding:
            pool_status, pool_pct, pool_detail = "idle", 50, f"偵測遊戲執行中，已自動讓出 GPU{gpu_tag}"
        elif pool_enabled:
            models = cp.get("models") or []
            m_tag = f" ({', '.join(models[:2])})" if models else ""
            pool_status, pool_pct, pool_detail = "running", 100, f"Ollama 彈性算力池在線 (:11434){m_tag}{gpu_tag}"
        else:
            pool_status, pool_pct, pool_detail = "idle", 30, f"工作站在線 · Ollama 算力池待命中 (:11434){gpu_tag}"

        return [
            {
                "id": f"pc_compute_{node.get('id')}",
                "name": "RTX 4070 Ollama 彈性算力池",
                "category": "AI Compute",
                "status": pool_status,
                "progress_pct": pool_pct,
                "detail": pool_detail,
                "target_tab": "ai",
                "active_work": pool_status == "running",
            },
            {
                "id": f"agent_{node.get('id')}",
                "name": "Universal Agent 工作站遙測",
                "category": "Infrastructure",
                "status": "running" if online else "sleep",
                "progress_pct": 100 if online else 0,
                "detail": f"CPU {cpu:.0f}% · RAM {mem:.0f}%{gpu_tag} · 支援 Pull-OTA" if online else "工作站休眠 / 離線",
                "target_tab": "overview",
                "active_work": False,
            },
        ]

    def _build_network_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        ntype = str(node.get("type") or "").lower()
        cpu = float(node.get("cpu_percent") or 0.0)
        if ntype == "router":
            clients = node.get("clients") or {}
            cnt = clients.get("total_count") if isinstance(clients, dict) else None
            c_tag = f" · 連線 {cnt} 台裝置" if cnt is not None else ""
            return [{
                "id": f"router_{node.get('id')}",
                "name": "ASUS 核心路由器 & DHCP/DNS",
                "category": "Network",
                "status": "running" if online else "offline",
                "progress_pct": 100 if online else 0,
                "detail": f"CPU {cpu:.0f}%{c_tag} · DHCP / DNS 正常運作中" if online else "路由器未回應",
                "target_tab": "netsec",
                "active_work": False,
            }]
        ports = node.get("ports") or []
        up_ports = sum(1 for p in ports if str(p.get("status") or p.get("link") or "").lower() in ("up", "connected", "active", "1")) if isinstance(ports, list) else 0
        p_tag = f"{up_ports}/{len(ports)} 埠連線中" if ports else "區網骨幹在線"
        return [{
            "id": f"switch_{node.get('id')}",
            "name": "機櫃 L2 核心網路交換器",
            "category": "Network",
            "status": "running" if online else "offline",
            "progress_pct": 100 if online else 0,
            "detail": f"{p_tag} · 機櫃內網高速交換" if online else "交換器未回應",
            "target_tab": "netsec",
            "active_work": False,
        }]

    def _build_generic_projects(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        online = bool(node.get("online"))
        cpu = float(node.get("cpu_percent") or 0.0)
        mem = self._mem_pct(node)
        ntype = str(node.get("type") or "").lower()
        name = str(node.get("name") or "").lower()

        if ntype in ("router", "switch"):
            return self._build_network_projects(node)
        if ntype == "x86_minipc" or "windows" in name or "rtx" in name or "pc" in name:
            return self._build_pc_projects(node)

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
        dev_jobs = self._get_cached_master_stats().get("dev_jobs") or []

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
                items = self._build_xavier_projects(node)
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
