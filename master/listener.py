# ==============================================================================
#  Rack Master v2.0 - 監聽與採集核心模組 (Listener, Vault, Pairing & Analytics)
# ==============================================================================

import os
import time
import json
import asyncio
import logging
import httpx
from typing import Dict, Any, Optional

from core.database import DatabaseManager
from core.licensing import LicenseManager
from core.migration import bootstrap_or_migrate, build_runtime_config
from services.gpio_controller import GPIOController
from services.discovery import DeviceRegistry, DiscoveryService
from services.collector import MetricsCollector
from services.pihole_service import PiHoleService
from services.tailscale_service import TailscaleService
from services.homeassistant_service import HomeAssistantService
from services.night_mode_service import NightModeService
from services.ai_marketplace import AIMarketplaceService
from services.energy_analytics import EnergyAnalyticsService
from services.alert_service import AlertService
from services.v80_infra_service import V80InfraService
from services.course_hub_service import CourseHubService
from services.v80_netsec_service import V80NetSecService
from services.ota_manager import OTAManager
from services.quant_engine import QuantTradingEngine
from services.dev_studio import DevStudioService
from services.creative_studio import CreativeStudioService
from services.firewall_service import FirewallService
from services.news_service import NewsService
from services.github_trending_service import GithubTrendingService
from services.local_model_registry import LocalModelRegistry
from services.ai_watchdog_service import AIWatchdogService
from services.failover_sync_service import FailoverSyncService
from services.plugin_manager import PluginManager
from services.plugin_apps_service import PluginAppsService
from services.cs_grad_service import CSGradAdmissionService
from services.v12_ops_service import V12OpsService
from services.femme_bot_service import FemmeBotService
from services.iphone_kiosk_service import IPhoneKioskService
from services.kiosk_music_service import KioskMusicService
from services.remote_tunnel_service import RemoteTunnelService
from services.cluster_batch_service import ClusterBatchService
from services.compute_queue import XavierComputeQueue
from services.workload_tracker import ClusterWorkloadTracker
from services.telemetry_history import TelemetryHistoryService
from services.uptime_service import UptimeMonitorService
from services.backup_service import DisasterBackupService
from services.docker_service import ClusterDockerService
from services.audit_2fa_service import AuditAnd2FAService
from services.lan_scanner_service import LanScannerService
from services.ups_service import UpsService
from services.nas_file_service import NasFileService
from services.nas_portal_service import NasPortalService
from services.compute_pool_service import ElasticComputePoolService
from services.model_hub_service import ModelHubService
from services.consent_ledger import ConsentLedger
from services.mdns_registry import CapabilityRegistry
from services.two_layer_ldp import TwoLayerLDPEngine
from services.soft_gate_router import SoftGateRouter
from services.drl_scheduler import DuelingDDQNScheduler
from services.semantic_sketch_pipeline import SemanticSketchPipeline

logger = logging.getLogger("RackMaster.Listener")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(BASE_DIR)
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")
DEFAULT_DATA_DIR = os.path.join(BASE_DIR, "data")


class RackListener:
    """機架集中監聽、SQLite 加密儲存、安全配對、省電精算、告警與 OTA 協調核心"""

    def __init__(
        self,
        config_path: str = CONFIG_PATH,
        data_dir: Optional[str] = None,
        strict_pairing: bool = True,
    ):
        self.config_path = config_path
        self.data_dir = data_dir or os.environ.get("RACKMASTER_DATA_DIR") or DEFAULT_DATA_DIR
        self.db = DatabaseManager(self.data_dir)
        self.config = bootstrap_or_migrate(self.db, self.config_path)

        initial_devices = self.config.get("devices", [])
        self.registry = DeviceRegistry(initial_devices=initial_devices, db=self.db, strict_pairing=strict_pairing)
        self.discovery = DiscoveryService(self.registry, broadcast_port=9102)
        self.gpio = GPIOController(self.config.get("gpio", {}))
        self.collector = MetricsCollector(self.config, self.registry)
        self.pihole = PiHoleService(self.config)
        self.tailscale = TailscaleService(self.config)
        self.ha = HomeAssistantService(self.config)
        self.night_mode = NightModeService(
            self.config,
            self.registry,
            self.gpio,
            save_config_fn=self._persist_night_mode_to_db,
        )
        self.ai_marketplace = AIMarketplaceService(self.db)
        self.energy = EnergyAnalyticsService(self.db)
        self.alerts = AlertService(self.db, ha_service=self.ha)
        self.v80_infra = V80InfraService(self.db, ha_service=self.ha, alert_service=self.alerts)
        self.courses = CourseHubService(self.db, compute_pool=getattr(self, "compute_pool", None))
        self.ota = OTAManager(self.db, repo_root=REPO_ROOT, alert_service=self.alerts)
        self.compute_queue = XavierComputeQueue(node_id="jetson_agx")
        self.quant = QuantTradingEngine(
            self.db,
            alert_service=self.alerts,
            night_mode_service=self.night_mode,
            repo_root=REPO_ROOT,
            compute_queue=self.compute_queue,
        )
        self.dev_studio = DevStudioService(self.db, alert_service=self.alerts, compute_queue=self.compute_queue)
        self.firewall = FirewallService(self.db, alert_service=self.alerts)
        self.v80_netsec = V80NetSecService(self.db, firewall_service=self.firewall, alert_service=self.alerts)
        self.news = NewsService(self.db, alert_service=self.alerts, compute_queue=self.compute_queue)
        self.workloads = ClusterWorkloadTracker(
            ai_marketplace=self.ai_marketplace,
            quant=self.quant,
            dev_studio=self.dev_studio,
            firewall=self.firewall,
            news=self.news,
            ha=self.ha,
            compute_queue=self.compute_queue,
        )
        self.telemetry_history = TelemetryHistoryService(self.db)
        self.uptime = UptimeMonitorService(self.db, alert_service=self.alerts)
        self.backup = DisasterBackupService(self.db, alert_service=self.alerts)
        self.docker_fleet = ClusterDockerService(self.db)
        self.workloads.docker_fleet = self.docker_fleet
        self.workloads.uptime = self.uptime
        self.audit_2fa = AuditAnd2FAService(self.db)
        self.lan_scanner = LanScannerService(self.db, alert_service=self.alerts)
        self.ups = UpsService(self.db, alert_service=self.alerts)
        self.nas_files = NasFileService(self.db)
        self.remote_tunnel = RemoteTunnelService(self.db, self.registry, repo_root=REPO_ROOT)
        self.compute_pool = ElasticComputePoolService(self.db, self)
        self.cluster_batch = ClusterBatchService(self.db, self.compute_pool, listener=self)
        self.consent = ConsentLedger(self.db, audit_service=self.audit_2fa)
        self.cap_registry = CapabilityRegistry()
        self.ldp = TwoLayerLDPEngine()
        self.soft_gate = SoftGateRouter(self.consent, self.ldp)
        self.drl_scheduler = DuelingDDQNScheduler()
        self.sketch_pipeline = SemanticSketchPipeline(self.consent, self.ldp, self.soft_gate, self.drl_scheduler)
        self.creative_studio = CreativeStudioService(self.db, listener=self)
        self.nas_portal = NasPortalService(self.db, listener=self)
        from services.telegram_nas_backup import TelegramNasBackupService
        self.tg_nas_backup = TelegramNasBackupService(self)
        self.model_hub = ModelHubService(self.db, self)
        self.local_models = LocalModelRegistry(self.db, compute_pool=self.compute_pool, listener=self)
        # 注入全機櫃本地模型自動搜尋路由至全站 AI 服務
        self.news.local_models = self.local_models
        self.dev_studio.local_models = self.local_models
        self.quant.local_models = self.local_models
        self.github_trending = GithubTrendingService(
            self.db,
            compute_pool=self.compute_pool,
            compute_queue=self.compute_queue,
            alert_service=self.alerts,
            local_models=self.local_models,
        )
        self.ai_watchdog = AIWatchdogService(
            self.db,
            local_models=self.local_models,
            alert_service=self.alerts,
            night_mode_service=self.night_mode,
            uptime_service=self.uptime,
            audit_service=self.audit_2fa,
        )
        self.uptime.on_service_down = self.ai_watchdog.handle_service_down
        self.uptime.on_service_recovered = self.ai_watchdog.handle_service_recovered
        self.failover_sync = FailoverSyncService(self.db, repo_root=REPO_ROOT)
        self.plugin_manager = PluginManager(self.db)
        self.plugin_apps = PluginAppsService(
            self.db,
            local_models=self.local_models,
            alert_service=self.alerts,
            courses_service=self.courses,
            data_dir=self.db.data_dir,
        )
        self.cs_grad = CSGradAdmissionService(
            self.db,
            local_models=self.local_models,
            alert_service=self.alerts,
            data_dir=self.db.data_dir,
        )
        self.v12_ops = V12OpsService(
            self.db,
            repo_root=REPO_ROOT,
            backup_service=self.backup,
            failover_service=self.failover_sync,
            tailscale_service=self.tailscale,
            alert_service=self.alerts,
        )
        self.femme_bot = FemmeBotService(repo_root=REPO_ROOT)
        self.iphone_kiosk = IPhoneKioskService(self.db, ha_service=self.ha)
        self.kiosk_music = KioskMusicService(self.db, data_dir=self.db.data_dir)
        self.workloads.nas_portal = self.nas_portal
        self.workloads.ai_watchdog = self.ai_watchdog
        self.workloads.failover_sync = self.failover_sync
        self.workloads.compute_pool = self.compute_pool

        self._running = False
        self._tasks = []
        self._last_db_prune_ts = 0.0
        self._latest_snapshot: Dict[str, Any] = {}
        self._license_cache_key: Optional[str] = "__unset__"
        self._license_cache_val: Optional[Dict[str, Any]] = None
        self._license_cache_ts: float = 0.0
        self._port_labels_cache: Dict[str, Dict[str, str]] = {}

    def get_license_status(self) -> Dict[str, Any]:
        raw_key = self.db.get_meta("license_key")
        now = time.time()
        if (
            self._license_cache_val is not None
            and raw_key == self._license_cache_key
            and (now - self._license_cache_ts) < 30.0
        ):
            return self._license_cache_val
        status = LicenseManager.get_status(raw_key)
        self._license_cache_key = raw_key
        self._license_cache_val = status
        self._license_cache_ts = now
        return status

    def _persist_night_mode_to_db(self, cfg: dict):
        nm = (cfg or {}).get("night_mode", {})
        self.db.set_service_config("night_mode", True, nm, {})

    def reload_config(self):
        """從加密 SQLite 重載設定並即時更新所有驅動與監聽器"""
        self.config = build_runtime_config(self.db, self.config)
        self.gpio = GPIOController(self.config.get("gpio", {}))
        self.collector.reload_drivers(self.config)
        self.pihole = PiHoleService(self.config)
        self.tailscale = TailscaleService(self.config)
        self.ha = HomeAssistantService(self.config)
        self.alerts.ha_service = self.ha
        self.night_mode.gpio = self.gpio
        self.night_mode.reload_from_config(self.config)

    async def approve_pending_device(self, dev_id: str, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """管理員核准待配對節點：檢查版本節點上限、產生專屬 Agent Token 並透過 HTTP 綁定"""
        overrides = overrides or {}
        lic = self.get_license_status()
        current_devs = await self.registry.get_all_devices()
        if len(current_devs) >= lic["node_limit"]:
            raise ValueError(f"Community 社群版最多支援 {lic['node_limit']} 台設備，請升級 Pro 版解鎖無限節點。")

        pending_list = await self.registry.list_pending()
        p_item = next((p for p in pending_list if p["id"] == dev_id), None)
        if not p_item and not overrides.get("ip"):
            raise KeyError(f"找不到待核准設備: {dev_id}")

        base = p_item or {}
        agent_token = self.db.security.generate_agent_token()
        ip = overrides.get("ip") or base.get("ip")
        port = int(overrides.get("port") or base.get("port") or 9100)

        # 嘗試主動將專屬 Token 綁定至遠端 Agent
        paired_remote = False
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(f"http://{ip}:{port}/api/pair", json={"agent_token": agent_token})
                paired_remote = resp.status_code == 200
        except Exception:
            pass

        dev_record = {
            "id": dev_id,
            "rack_id": overrides.get("rack_id", "default"),
            "name": overrides.get("name") or base.get("name", dev_id),
            "hostname": base.get("hostname", ""),
            "category": overrides.get("category") or ("算力" if "gpu" in (base.get("capabilities") or []) else "節點"),
            "type": overrides.get("type") or base.get("type", "universal_agent"),
            "driver": overrides.get("driver", "agent"),
            "ip": ip,
            "port": port,
            "mac": overrides.get("mac") or base.get("mac", ""),
            "gpio_pin": overrides.get("gpio_pin"),
            "ssh_user": overrides.get("ssh_user", "root"),
            "ssh_pass": overrides.get("ssh_pass", ""),
            "agent_token": agent_token,
            "paired": 1,
        }
        self.db.upsert_device(dev_record)
        self.reload_config()
        await self.registry.register(dev_record, trusted=True)
        return {"status": "approved", "device_id": dev_id, "remote_token_bound": paired_remote}

    async def start(self):
        if self._running:
            return
        self._running = True
        self.cluster_batch.start()
        logger.info("啟動機架監聽核心 (RackListener v2.0)...")

        for dev in self.config.get("devices", []):
            await self.registry.register(dev, trusted=True)

        udp_task = asyncio.create_task(self.discovery.start_udp_listener())
        self._tasks.append(udp_task)

        poll_task = asyncio.create_task(self._poll_loop())
        self._tasks.append(poll_task)

        await self.quant.start()
        self.model_hub.start_daily_scanner()

        # 背景預熱慢速快取 (Docker Fleet / AI 市集 / GitHub OTA)，確保首次切換頁籤即秒開
        warmup_task = asyncio.create_task(self._warmup_caches())
        self._tasks.append(warmup_task)

        logger.info("✓ UDP 安全配對發現器、指標採集、省電時序、告警與量化模擬引擎已啟動！")

    async def _warmup_caches(self):
        await asyncio.sleep(2.5)
        loop = asyncio.get_running_loop()
        try:
            self.ota.check_github_release(blocking=False)
            await loop.run_in_executor(None, self.ai_marketplace.get_cached_status, (self._latest_snapshot or {}).get("nodes"), True, False)
            await loop.run_in_executor(None, self.docker_fleet.list_fleet, False)
        except Exception as e:
            logger.debug(f"背景快取預熱略過: {e}")

    async def _poll_loop(self):
        interval = self.config.get("server", {}).get("refresh_interval", 2.0)
        while self._running:
            try:
                snapshot = await self._build_enriched_snapshot()
                self._latest_snapshot = snapshot
                await self.night_mode.check_schedule(snapshot.get("nodes"))
                await self.news.check_schedule()
                try:
                    await self.iphone_kiosk.maybe_run_battery_guard()
                except Exception:
                    pass
                try:
                    await self.github_trending.check_schedule()
                except Exception as ghe:
                    logger.debug(f"GitHub Trending 排程略過: {ghe}")
                self.energy.maybe_record_sample(snapshot)
                self.telemetry_history.maybe_record_snapshot(snapshot.get("nodes"))
                await self.uptime.maybe_check_all(snapshot.get("nodes"))
                try:
                    self.backup.check_schedule()
                except Exception as be:
                    logger.warning(f"排程災難備份略過: {be}")
                lic = self.get_license_status()
                await self.alerts.evaluate_snapshot(snapshot, allow_external_push=lic["features"]["active_push_alerts"])
                try:
                    await self.ai_watchdog.check_offline_nodes(snapshot)
                except Exception as wde:
                    logger.debug(f"AI Watchdog 節點離線巡檢略過: {wde}")
                try:
                    await self.failover_sync.check_schedule()
                except Exception as foe:
                    logger.debug(f"Failover 熱備援排程略過: {foe}")
                try:
                    await self.ota.check_auto_schedule(snapshot, compute_queue=self.compute_queue, quant=self.quant)
                except Exception as otae:
                    logger.debug(f"Auto-OTA 自動排程巡檢略過: {otae}")
                try:
                    self.plugin_apps.check_subscription_reminders()
                except Exception as sube:
                    logger.debug(f"訂閱與保固提醒巡檢略過: {sube}")
                try:
                    self.cs_grad.check_deadline_reminders()
                except Exception as csge:
                    logger.debug(f"資工二階報名截止提醒略過: {csge}")
                if (time.time() - self._last_db_prune_ts) > 21600.0:
                    self._last_db_prune_ts = time.time()
                    try:
                        self.db.downsample_telemetry(raw_keep_hours=24, hourly_keep_days=90)
                        self.db.prune_and_optimize()
                    except Exception as pe:
                        logger.debug(f"DB 定期降採樣與清理略過: {pe}")
                    try:
                        self.v12_ops.maybe_run_weekly_drill()
                    except Exception as de:
                        logger.debug(f"每週災難備份演練略過: {de}")
                try:
                    self.v80_infra.evaluate_thermal_guard(snapshot)
                except Exception as te:
                    logger.debug(f"主動溫控巡檢略過: {te}")
                try:
                    self.v80_netsec.maybe_run_hourly()
                except Exception as se:
                    logger.debug(f"ISP 排程測速略過: {se}")
            except Exception as e:
                logger.error(f"監聽採集輪詢異常: {e}")
            await asyncio.sleep(interval)

    async def _build_enriched_snapshot(self) -> Dict[str, Any]:
        snapshot = await self.collector.collect_all()
        # 注入各交換機端口自訂接入裝置名稱 + 節點 OTA 版本比對狀態
        for nid, nd in (snapshot.get("nodes") or {}).items():
            if nd.get("type") == "switch" and isinstance(nd.get("ports"), list):
                labels = self.get_switch_port_labels(nid)
                nd["port_labels"] = labels
                for p in nd["ports"]:
                    p["label"] = labels.get(str(p.get("port")), "")
        self.ota.annotate_nodes_snapshot(snapshot.get("nodes"))
        snapshot["night_mode"] = self.night_mode.get_status(snapshot.get("nodes"))
        snapshot["pending_devices"] = await self.registry.list_pending()
        snapshot["racks"] = self.db.list_racks()
        snapshot["energy_live"] = self.energy.estimate_rack_watts(
            snapshot.get("nodes"),
            night_active=bool(snapshot["night_mode"].get("active")),
        )
        recent_events = self.alerts.list_events(15)
        unack = [e for e in recent_events if not e.get("acknowledged")]
        snapshot["active_alerts_count"] = len(unack)
        snapshot["recent_alerts"] = recent_events
        try:
            q_pf = self.quant._get_portfolio_state("champion")
            oa = self.quant.okx_account_cache if isinstance(self.quant.okx_account_cache, dict) else None
            latest_digs = self.quant.list_daily_digests(1)
            latest_dig = latest_digs[0] if latest_digs else None
            snapshot["quant_summary"] = {
                "execution_mode": self.quant.public_cfg.get("execution_mode", "paper"),
                "equity_usdt": q_pf["equity_usdt"],
                "total_return_pct": q_pf["total_return_pct"],
                "kill_switch_active": self.quant.firewall.kill_switch_active,
                "breaker_tripped": self.quant.firewall.daily_breaker_tripped or self.quant.firewall.drawdown_breaker_tripped,
                "positions_count": len(q_pf["positions"]),
                "okx_total_eq_usd": round(float(oa.get("total_eq_usd") or 0.0), 2) if oa else None,
                "okx_daily_delta_usd": round(float(oa.get("daily_delta_usd") or 0.0), 2) if oa else None,
                "okx_daily_delta_pct": round(float(oa.get("daily_delta_pct") or 0.0), 2) if oa else None,
                "okx_verdict": oa.get("verdict") if oa else None,
                "okx_key_env": oa.get("key_env") if oa else None,
                "okx_fills_24h": int(oa.get("fills_24h_count") or 0) if oa else 0,
                "okx_open_orders": int(oa.get("open_orders_count") or 0) if oa else 0,
                "okx_updated_ts": oa.get("updated_ts") if oa else None,
                "okx_sync_error": self.quant.okx_sync_error,
                "latest_digest_date": latest_dig.get("date_str") if latest_dig else "",
                "latest_digest_title": latest_dig.get("title") if latest_dig else "",
            }
        except Exception:
            snapshot["quant_summary"] = {}
        try:
            snapshot["workloads"] = self.workloads.build_summary(snapshot.get("nodes"))
            snapshot["compute_queue"] = self.compute_queue.get_status()
        except Exception as e:
            logger.debug(f"工作負載彙整略過: {e}")
            snapshot["workloads"] = {"total_projects": 0, "running_projects": 0, "active_tasks": [], "by_node": {}}
            snapshot["compute_queue"] = {"busy": False, "queued_count": 0}
        try:
            snapshot["plugins_nav"] = self.plugin_manager.list_plugins()
            snapshot["ui_prefs"] = self.plugin_manager.get_ui_prefs()
            snapshot["plugin_widgets"] = self.plugin_manager.build_dashboard_widgets(snapshot)
        except Exception:
            pass
        return snapshot

    def get_switch_port_labels(self, device_id: str) -> Dict[str, str]:
        cached = self._port_labels_cache.get(device_id)
        if cached is not None:
            return dict(cached)
        raw = self.db.get_meta(f"switch_port_labels:{device_id}")
        if not raw:
            self._port_labels_cache[device_id] = {}
            return {}
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                parsed = {str(k): str(v).strip() for k, v in obj.items() if str(v).strip()}
                self._port_labels_cache[device_id] = parsed
                return dict(parsed)
        except Exception:
            pass
        self._port_labels_cache[device_id] = {}
        return {}

    def set_switch_port_labels(
        self,
        device_id: str,
        port: Optional[Any] = None,
        label: Optional[str] = None,
        labels: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        cur = self.get_switch_port_labels(device_id)
        if isinstance(labels, dict):
            cur = {str(k): str(v).strip()[:40] for k, v in labels.items() if str(v).strip()}
        elif port is not None:
            pk = str(port).strip()
            clean = str(label or "").strip()[:40]
            if clean:
                cur[pk] = clean
            else:
                cur.pop(pk, None)
        self.db.set_meta(f"switch_port_labels:{device_id}", json.dumps(cur, ensure_ascii=False))
        self._port_labels_cache[device_id] = dict(cur)
        # 即時更新快取快照，無須等待下一輪輪詢
        snap = self._latest_snapshot
        if isinstance(snap, dict):
            nd = (snap.get("nodes") or {}).get(device_id)
            if isinstance(nd, dict) and isinstance(nd.get("ports"), list):
                nd["port_labels"] = dict(cur)
                for p in nd["ports"]:
                    p["label"] = cur.get(str(p.get("port")), "")
        return cur

    async def get_latest_snapshot(self) -> Dict[str, Any]:
        if self._latest_snapshot:
            self._latest_snapshot["night_mode"] = self.night_mode.get_status(self._latest_snapshot.get("nodes"))
            self._latest_snapshot["pending_devices"] = await self.registry.list_pending()
            self._latest_snapshot["compute_queue"] = self.compute_queue.get_status()
            return self._latest_snapshot
        self._latest_snapshot = await self._build_enriched_snapshot()
        return self._latest_snapshot

    async def scan_subnet(self, subnet_prefix: str = "192.168.50", port: int = 9100):
        return await self.discovery.scan_subnet(subnet_prefix=subnet_prefix, port=port)

    async def execute_control(self, device_id: str, action: str, payload: dict = None) -> dict:
        """執行硬體電源控制 (GPIO 繼電器) 或附帶 X-Rack-Agent-Token 簽章轉發至受控節點"""
        payload = payload or {}

        if action == "power_short_press":
            ok = self.gpio.short_power_press(device_id)
            return {"status": "success" if ok else "failed", "action": "power_short_press"}
        elif action == "power_long_press":
            ok = self.gpio.long_power_press(device_id)
            return {"status": "success" if ok else "failed", "action": "power_long_press"}

        device = self.db.get_device(device_id, include_secrets=True) or await self.registry.get_device(device_id)
        if not device:
            raise KeyError(f"設備 {device_id} 不存在")

        ip = device.get("ip")
        port = device.get("port", 9100)
        url_base = f"http://{ip}:{port}"
        headers = {}
        if device.get("agent_token"):
            headers["X-Rack-Agent-Token"] = device["agent_token"]

        async with httpx.AsyncClient() as client:
            if action == "reboot":
                r = await client.post(f"{url_base}/api/reboot", headers=headers, timeout=3.0)
            elif action == "poweroff":
                r = await client.post(f"{url_base}/api/poweroff", headers=headers, timeout=3.0)
            elif action == "suspend":
                r = await client.post(f"{url_base}/api/suspend", headers=headers, timeout=3.0)
            elif action == "power_mode":
                mode_id = payload.get("mode_id", 0)
                r = await client.post(f"{url_base}/api/power-mode/{mode_id}", headers=headers, timeout=5.0)
            else:
                raise ValueError(f"不支援的操作: {action}")

            if r.status_code >= 400:
                raise RuntimeError(f"Agent 回應錯誤 ({r.status_code}): {r.text}")
            return r.json()

    async def stop(self):
        self._running = False
        try:
            await self.cluster_batch.stop()
        except Exception:
            pass
        try:
            await self.remote_tunnel.stop_all()
        except Exception:
            pass
        self.model_hub.stop_daily_scanner()
        await self.quant.stop()
        await self.collector.close()
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()

    async def run_forever(self):
        await self.start()
        try:
            while self._running:
                await asyncio.sleep(1)
        except (asyncio.CancelledError, KeyboardInterrupt):
            await self.stop()
