# ==============================================================================
#  Rack Quant v1.0 - 量化模擬執行引擎 & 冠軍/挑戰者影子擂台 (QuantTradingEngine)
#  核心職責：
#    1. 24/7 在 Pi 4 主控採集 OKX 即時報價與 15m K 線
#    2. 雙軌模擬安全執行：免 API Key 本地即時紙上模擬 (paper) + OKX 官方模擬盤 (okx_demo)
#    3. 所有下單意圖 100% 經過 QuantRiskFirewall 硬編碼審核 (含強制止損與自動熔斷)
#    4. 維護 Champion (現役) 與 Challenger (影子考場) 雙平行帳本，支援半自動晉升與一鍵回滾
#    5. 遠端觸發 Jetson AGX Xavier 執行 Walk-Forward 自我學習並驗證 SHA256 載入候選模型
# ==============================================================================

import os
import re
import uuid
import math
import json
import time
import asyncio
import logging
import datetime
from typing import Dict, Any, List, Optional, Tuple

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False

from core.database import DatabaseManager
from services.okx_client import (
    OKXClient,
    DangerousApiKeyError,
    LiveTradingLockedError,
    OKX_PROXY_ENV_KEY,
    validate_proxy_url,
    mask_proxy_url,
)
from services.quant_risk import (
    QuantRiskFirewall,
    OrderIntent,
    DEFAULT_RISK_CONFIG,
    DEFAULT_SYMBOL_WHITELIST,
    sanitize_risk_config,
)
from services.quant_strategies import (
    make_baseline_model_artifact,
    compute_artifact_sha256,
    evaluate_signal,
)

logger = logging.getLogger("RackQuant.Engine")

TAKER_FEE_RATE = 0.0010   # OKX 現貨 Taker 0.10%
PAPER_SLIPPAGE_BPS = 3.0  # 本地模擬額外保守滑價 3 bps


class QuantTradingEngine:
    """機櫃 24/7 量化模擬執行引擎 + 影子模型擂台 + Xavier 自動喚醒自我學習 + AI 每日覆盤日報"""

    def __init__(
        self,
        db: DatabaseManager,
        alert_service=None,
        night_mode_service=None,
        repo_root: str = "",
        compute_queue=None,
    ):
        self.db = db
        self.alerts = alert_service
        self.night_mode = night_mode_service
        self.repo_root = repo_root
        self.compute_queue = compute_queue

        self._lock = asyncio.Lock()
        self._running = False
        self._bg_task: Optional[asyncio.Task] = None
        self._training_task: Optional[asyncio.Task] = None

        self._load_or_init_config()
        self.firewall = QuantRiskFirewall(self.public_cfg.get("risk_config"))
        if self.public_cfg.get("kill_switch_active"):
            self.firewall.trigger_kill_switch(self.public_cfg.get("kill_switch_reason") or "系統重啟恢復急停鎖定狀態")

        self._ensure_baseline_model()

        # 即時行情快取與狀態
        self.market_cache: Dict[str, Dict[str, Any]] = {}
        self.candles_cache: Dict[str, List[Dict[str, float]]] = {}
        self.signal_cache: Dict[str, Dict[str, Any]] = {}
        self.last_tick_ts: float = 0.0
        self.last_error: str = ""
        self.last_api_audit: Optional[Dict[str, Any]] = (
            self.public_cfg.get("last_api_audit") if isinstance(self.public_cfg.get("last_api_audit"), dict) else None
        )
        self.okx_account_cache: Optional[Dict[str, Any]] = (
            self.public_cfg.get("okx_account_snapshot") if isinstance(self.public_cfg.get("okx_account_snapshot"), dict) else None
        )
        self._last_okx_account_sync_ts: float = float((self.okx_account_cache or {}).get("updated_ts") or 0.0)
        self.okx_sync_error: Optional[Dict[str, Any]] = None
        self._last_ip_alert_value: str = ""
        self._live_skip_log_ts: Dict[str, float] = {}

        # Xavier 自我學習工作狀態
        self.training_status: Dict[str, Any] = {
            "running": False,
            "node_id": "jetson_agx",
            "started_at": 0.0,
            "finished_at": 0.0,
            "status": "idle",
            "message": "尚未執行過遠端自我學習",
            "logs": "",
            "last_model_id": "",
        }

    # ------------------------------------------------------------------
    # Config & Encrypted Vault Persistence
    # ------------------------------------------------------------------
    def _default_public_config(self) -> Dict[str, Any]:
        now = time.time()
        return {
            "enabled": True,
            "auto_trade": True,             # 自動模擬執行開關
            "execution_mode": "paper",      # 預設鎖死為 paper (可切 okx_demo; live 物理鎖定)
            "initial_capital_usdt": 10000.0,
            "champion_cash_usdt": 10000.0,
            "champion_peak_equity": 10000.0,
            "champion_day_start_equity": 10000.0,
            "champion_day_str": datetime.date.today().isoformat(),
            "challenger_cash_usdt": 10000.0,
            "challenger_peak_equity": 10000.0,
            "demo_started_at": now,
            "bar": "15m",
            "poll_interval_secs": 30,
            "kill_switch_active": False,
            "kill_switch_reason": "",
            "auto_promote_challenger": False,  # 預設半自動：達標通知管理員一鍵確認晉升
            # 每週自動喚醒 Jetson AGX Xavier 自我學習排程
            "weekly_train_enabled": True,
            "weekly_train_weekday": 6,         # 0=週一..6=週日 (-1=每日)
            "weekly_train_time": "03:00",
            "weekly_train_bars": 400,
            "auto_wake_xavier": True,
            "auto_sleep_xavier_after": True,
            "last_scheduled_train_date": "",
            # OpenClaw / Ollama 每日量化覆盤日報排程 (嚴格唯讀，無下單權限)
            "daily_digest_enabled": True,
            "daily_digest_time": "21:30",
            "digest_model": "qwen2.5:1.5b",
            "openclaw_url": os.environ.get("RACKMASTER_OPENCLAW_URL", "http://127.0.0.1:18789"),
            "last_scheduled_digest_date": "",
            "risk_config": dict(DEFAULT_RISK_CONFIG),
        }

    def _load_or_init_config(self):
        stored = self.db.get_service_config("quant", include_secrets=True)
        defaults = self._default_public_config()
        if not stored:
            self.public_cfg = defaults
            self.secrets_cfg = {"api_key": "", "secret_key": "", "passphrase": "", "proxy_url": ""}
            self._save_config()
        else:
            self.secrets_cfg = {
                "api_key": stored.pop("api_key", ""),
                "secret_key": stored.pop("secret_key", ""),
                "passphrase": stored.pop("passphrase", ""),
                "proxy_url": stored.pop("proxy_url", ""),
            }
            merged = dict(defaults)
            merged.update(stored)
            merged["risk_config"] = sanitize_risk_config(merged.get("risk_config"))
            # 安全防護：啟動時若系統未實體解鎖 live，強制降回 paper/okx_demo
            if merged.get("execution_mode") == "live" and not OKXClient.is_live_physically_unlocked():
                merged["execution_mode"] = "paper"
            self.public_cfg = merged

    def _save_config(self):
        if hasattr(self, "firewall") and self.firewall is not None:
            self.public_cfg["kill_switch_active"] = self.firewall.kill_switch_active
            self.public_cfg["kill_switch_reason"] = self.firewall.kill_switch_reason
            self.public_cfg["risk_config"] = dict(self.firewall.config)
        self.db.set_service_config("quant", bool(self.public_cfg.get("enabled", True)), self.public_cfg, self.secrets_cfg)

    def _build_okx_client(self, mode_override: Optional[str] = None, proxy_override: Optional[str] = None) -> OKXClient:
        mode = mode_override or self.public_cfg.get("execution_mode", "paper")
        eff_proxy = self.secrets_cfg.get("proxy_url", "") if proxy_override is None else proxy_override
        return OKXClient(
            api_key=self.secrets_cfg.get("api_key", ""),
            secret_key=self.secrets_cfg.get("secret_key", ""),
            passphrase=self.secrets_cfg.get("passphrase", ""),
            execution_mode=mode,
            proxy_url=eff_proxy,
        )

    async def detect_egress_ip(self, proxy_url_override: Optional[str] = None) -> Dict[str, Any]:
        """測試目前 OKX 通道（直連或指定固定出口 Proxy）對外呈現的實際出口 IP"""
        saved_proxy = self.secrets_cfg.get("proxy_url", "")
        saved_masked = mask_proxy_url(saved_proxy)
        if proxy_url_override is None:
            eff_proxy = saved_proxy
        else:
            raw = str(proxy_url_override).strip()
            if raw in ("********", saved_masked) and saved_proxy:
                eff_proxy = saved_proxy
            else:
                eff_proxy = validate_proxy_url(raw) if raw else ""
        client = self._build_okx_client(proxy_override=eff_proxy)
        return await client.detect_egress_ip()

    # ------------------------------------------------------------------
    # Model Registry (Champion / Challenger / Rollback)
    # ------------------------------------------------------------------
    def _ensure_baseline_model(self):
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT model_id FROM quant_models WHERE role = 'champion' LIMIT 1").fetchone()
            if not row:
                art = make_baseline_model_artifact()
                sha = compute_artifact_sha256(art)
                now = time.time()
                conn.execute(
                    """INSERT OR REPLACE INTO quant_models
                       (model_id, version, role, created_at, trained_on_node, sha256, artifact_json, backtest_metrics_json, shadow_metrics_json, shadow_started_at, promoted_at, notes)
                       VALUES (?, ?, 'champion', ?, 'builtin', ?, ?, ?, '{}', ?, ?, ?)""",
                    (
                        art["model_id"],
                        art["version"],
                        now,
                        sha,
                        json.dumps(art, ensure_ascii=False),
                        json.dumps({"note": "內建多狀態安全基線模型", "oos_sharpe": 1.15, "oos_max_dd_pct": 4.2, "oos_return_pct": 8.4}, ensure_ascii=False),
                        now,
                        now,
                        art["description"],
                    ),
                )

    def get_model_by_role(self, role: str) -> Optional[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM quant_models WHERE role = ? ORDER BY created_at DESC LIMIT 1", (role,)).fetchone()
            if not row:
                return None
            return self._deserialize_model_row(row)

    def list_models(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM quant_models ORDER BY created_at DESC LIMIT 20").fetchall()
            return [self._deserialize_model_row(r) for r in rows]

    @staticmethod
    def _deserialize_model_row(row) -> Dict[str, Any]:
        d = dict(row)
        d["artifact"] = json.loads(d.pop("artifact_json", "{}") or "{}")
        d["backtest_metrics"] = json.loads(d.pop("backtest_metrics_json", "{}") or "{}")
        d["shadow_metrics"] = json.loads(d.pop("shadow_metrics_json", "{}") or "{}")
        return d

    def register_challenger_model(
        self,
        artifact: Dict[str, Any],
        backtest_metrics: Dict[str, Any],
        trained_on_node: str = "jetson_agx",
        expected_sha256: str = "",
        notes: str = "",
    ) -> Dict[str, Any]:
        """驗證候選模型 SHA256 並註冊進影子擂台 (Challenger)，絕不直接覆蓋現役 Champion"""
        calc_sha = compute_artifact_sha256(artifact)
        if expected_sha256 and calc_sha != expected_sha256:
            raise ValueError(f"模型 SHA256 校驗失敗 (expected={expected_sha256[:12]}, got={calc_sha[:12]})")

        model_id = str(artifact.get("model_id") or f"ml_v_{int(time.time())}")
        version = str(artifact.get("version") or f"2.{int(time.time()) % 10000}")
        now = time.time()

        with self.db._lock, self.db._connect() as conn:
            # 舊的 challenger 歸檔
            conn.execute("UPDATE quant_models SET role = 'archived' WHERE role = 'challenger'")
            conn.execute(
                """INSERT OR REPLACE INTO quant_models
                   (model_id, version, role, created_at, trained_on_node, sha256, artifact_json, backtest_metrics_json, shadow_metrics_json, shadow_started_at, promoted_at, notes)
                   VALUES (?, ?, 'challenger', ?, ?, ?, ?, ?, '{}', ?, 0, ?)""",
                (
                    model_id,
                    version,
                    now,
                    trained_on_node,
                    calc_sha,
                    json.dumps(artifact, ensure_ascii=False),
                    json.dumps(backtest_metrics or {}, ensure_ascii=False),
                    now,
                    notes or artifact.get("description", "Xavier Walk-Forward 自我學習候選模型"),
                ),
            )
            # 重置 Challenger 影子虛擬帳本
            conn.execute("DELETE FROM quant_positions WHERE role = 'challenger'")

        init_cap = float(self.public_cfg.get("initial_capital_usdt", 10000.0))
        self.public_cfg["challenger_cash_usdt"] = init_cap
        self.public_cfg["challenger_peak_equity"] = init_cap
        self._save_config()

        self._record_risk_event("info", "challenger_registered", "", f"新自我學習模型 {model_id} 已進入影子擂台開始平行實戰考核")
        return {"status": "registered", "model_id": model_id, "sha256": calc_sha, "role": "challenger"}

    def promote_challenger(self, force: bool = False) -> Dict[str, Any]:
        """將影子擂台中的 Challenger 晉升為現役 Champion (舊 Champion 自動歸檔以供一鍵回滾)"""
        challenger = self.get_model_by_role("challenger")
        if not challenger:
            raise ValueError("目前影子擂台沒有待晉升的 Challenger 候選模型")

        arena = self._compute_arena_comparison()
        if not force and not arena.get("promotion_ready"):
            raise ValueError(f"Challenger 尚未滿足影子考場晉升門檻：{arena.get('promotion_note')}")

        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute("UPDATE quant_models SET role = 'archived' WHERE role = 'champion'")
            conn.execute(
                "UPDATE quant_models SET role = 'champion', promoted_at = ? WHERE model_id = ?",
                (now, challenger["model_id"]),
            )
        self._record_risk_event("info", "model_promoted", "", f"模型 {challenger['model_id']} 已正式晉升為現役 Champion")
        self._push_alert("🏆 量化模型晉升通知", f"挑戰者模型 {challenger['model_id']} 已晉升為現役 Champion。")
        return {"status": "promoted", "model_id": challenger["model_id"]}

    def rollback_model(self, target_model_id: Optional[str] = None) -> Dict[str, Any]:
        """一鍵回滾至指定舊版模型或上一版穩定 Champion"""
        with self.db._lock, self.db._connect() as conn:
            if target_model_id:
                target = conn.execute("SELECT * FROM quant_models WHERE model_id = ?", (target_model_id,)).fetchone()
            else:
                target = conn.execute(
                    "SELECT * FROM quant_models WHERE role = 'archived' ORDER BY promoted_at DESC, created_at DESC LIMIT 1"
                ).fetchone()
            if not target:
                target = conn.execute("SELECT * FROM quant_models WHERE model_id = 'baseline_v1_0_0'").fetchone()
            if not target:
                raise ValueError("找不到可回滾的歷史穩定模型")

            tid = target["model_id"]
            conn.execute("UPDATE quant_models SET role = 'archived' WHERE role = 'champion'")
            conn.execute("UPDATE quant_models SET role = 'champion', promoted_at = ? WHERE model_id = ?", (time.time(), tid))

        self._record_risk_event("warning", "model_rollback", "", f"現役模型已一鍵回滾至穩定版本 {tid}")
        return {"status": "rolled_back", "model_id": tid}

    # ------------------------------------------------------------------
    # Portfolio State Helpers (Champion & Challenger Ledgers)
    # ------------------------------------------------------------------
    def _get_positions(self, role: str) -> Dict[str, Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM quant_positions WHERE role = ? AND qty > 0", (role,)).fetchall()
            out = {}
            for r in rows:
                d = dict(r)
                inst_id = d["inst_id"]
                mark_px = float((self.market_cache.get(inst_id) or {}).get("last") or d["avg_entry_px"])
                d["mark_px"] = mark_px
                d["market_value_usdt"] = round(d["qty"] * mark_px, 2)
                d["unrealized_pnl"] = round((mark_px - d["avg_entry_px"]) * d["qty"], 2)
                d["unrealized_pnl_pct"] = round(((mark_px - d["avg_entry_px"]) / d["avg_entry_px"]) * 100.0, 2) if d["avg_entry_px"] > 0 else 0.0
                out[inst_id] = d
            return out

    def _get_portfolio_state(self, role: str) -> Dict[str, Any]:
        cash_key = "champion_cash_usdt" if role == "champion" else "challenger_cash_usdt"
        peak_key = "champion_peak_equity" if role == "champion" else "challenger_peak_equity"
        init_cap = float(self.public_cfg.get("initial_capital_usdt", 10000.0))
        cash = float(self.public_cfg.get(cash_key, init_cap))
        positions = self._get_positions(role)
        pos_val = sum(p["market_value_usdt"] for p in positions.values())
        unrealized = sum(p["unrealized_pnl"] for p in positions.values())
        equity = round(cash + pos_val, 2)

        peak = max(float(self.public_cfg.get(peak_key, init_cap)), equity)
        self.public_cfg[peak_key] = peak
        drawdown_pct = round(((peak - equity) / peak) * 100.0, 2) if peak > 0 else 0.0

        with self.db._lock, self.db._connect() as conn:
            realized_row = conn.execute(
                "SELECT COALESCE(SUM(pnl_usdt), 0) AS s, COUNT(*) AS cnt FROM quant_orders WHERE role = ? AND side = 'sell' AND status = 'filled'",
                (role,),
            ).fetchone()
            realized_pnl = round(float(realized_row["s"] or 0.0), 2)
            closed_trades = int(realized_row["cnt"] or 0)
            wins_row = conn.execute(
                "SELECT COUNT(*) AS w FROM quant_orders WHERE role = ? AND side = 'sell' AND status = 'filled' AND pnl_usdt > 0",
                (role,),
            ).fetchone()
            wins = int(wins_row["w"] or 0)

        return {
            "role": role,
            "initial_capital_usdt": init_cap,
            "cash_usdt": round(cash, 2),
            "positions_value_usdt": round(pos_val, 2),
            "equity_usdt": equity,
            "peak_equity_usdt": round(peak, 2),
            "unrealized_pnl": round(unrealized, 2),
            "realized_pnl": realized_pnl,
            "total_return_pct": round(((equity - init_cap) / init_cap) * 100.0, 2) if init_cap > 0 else 0.0,
            "drawdown_pct": drawdown_pct,
            "exposure_pct": round((pos_val / equity) * 100.0, 1) if equity > 0 else 0.0,
            "closed_trades": closed_trades,
            "win_rate_pct": round((wins / closed_trades) * 100.0, 1) if closed_trades > 0 else 0.0,
            "positions": positions,
        }

    def _record_risk_event(self, severity: str, event_type: str, inst_id: str, detail: str):
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "INSERT INTO quant_risk_events (ts, severity, event_type, inst_id, detail) VALUES (?, ?, ?, ?, ?)",
                (time.time(), severity, event_type, inst_id, detail),
            )

    def _record_live_skip_throttled(self, inst_id: str, detail: str, cooldown_secs: float = 1800.0):
        """記錄實盤買單略過原因（同幣種預設 30 分鐘限流一次，避免洗版又能讓使用者在風控日誌一眼看見原因）"""
        now = time.time()
        last_ts = float(self._live_skip_log_ts.get(inst_id, 0.0))
        if (now - last_ts) < cooldown_secs:
            return
        self._live_skip_log_ts[inst_id] = now
        logger.info("[QuantEngine] %s", detail)
        self._record_risk_event("warning", "live_buy_skipped", inst_id, detail)

    def _push_alert(self, title: str, message: str):
        if not self.alerts:
            return
        try:
            for ch in self.alerts.list_channels(include_secrets=True):
                if ch.get("enabled"):
                    self.alerts.send_via_channel(ch, title, message)
        except Exception as e:
            logger.debug(f"量化推播通知略過: {e}")

    # ------------------------------------------------------------------
    # Background Trading Loop & Order Execution
    # ------------------------------------------------------------------
    async def start(self):
        if self._running:
            return
        self._running = True
        self._bg_task = asyncio.create_task(self._loop())
        logger.info("✓ Rack Quant 量化模擬引擎與硬風控防火牆已啟動 (模式: %s)", self.public_cfg.get("execution_mode"))

    async def stop(self):
        self._running = False
        if self._bg_task:
            self._bg_task.cancel()
            self._bg_task = None

    async def _loop(self):
        # 啟動 3 秒後先跑第一輪行情同步
        await asyncio.sleep(3.0)
        while self._running:
            try:
                if self.public_cfg.get("enabled", True):
                    await self.run_tick()
                    await self.check_schedules()
                    await self._maybe_auto_sync_okx_account()
            except asyncio.CancelledError:
                break
            except Exception as e:
                err_txt = str(e) or type(e).__name__
                self.last_error = err_txt
                if "OKX" in err_txt or "50110" in err_txt or "IP" in err_txt:
                    self._record_okx_sync_error(e)
                logger.warning(f"[QuantEngine] 輪詢異常: {err_txt}")
            interval = max(10, int(self.public_cfg.get("poll_interval_secs", 30)))
            await asyncio.sleep(interval)

    def _parse_okx_sync_error(self, err_msg: str) -> Dict[str, Any]:
        msg = str(err_msg or "").strip()
        m_code = re.search(r"code=(\d+)", msg)
        code = m_code.group(1) if m_code else ("50110" if "50110" in msg else "")
        m_ip = re.search(r"Your IP\s+([0-9a-fA-F.:]+)", msg)
        detected_ip = m_ip.group(1) if m_ip else ""
        is_ip = code == "50110" or "IP whitelist" in msg or bool(detected_ip)
        return {
            "code": code,
            "message": msg[:260],
            "detected_ip": detected_ip,
            "is_ip_whitelist": is_ip,
            "ts": time.time(),
        }

    def _record_okx_sync_error(self, err: Exception):
        err_txt = str(err) or type(err).__name__
        parsed = self._parse_okx_sync_error(err_txt)
        self.okx_sync_error = parsed
        self.last_error = parsed["message"]
        if parsed["is_ip_whitelist"]:
            new_ip = parsed["detected_ip"] or "未知"
            if new_ip != self._last_ip_alert_value:
                self._last_ip_alert_value = new_ip
                old_wl = (self.last_api_audit or {}).get("ip_whitelist") or "原白名單"
                detail = f"家中對外 IP 已變更為 {new_ip}（原白名單：{old_wl}），OKX 私有 API 回報 50110 阻擋連線，請更新 OKX API IP 白名單。"
                self._record_risk_event("warning", "okx_ip_whitelist", "", detail)
                if self.alerts and hasattr(self.alerts, "record_custom_event"):
                    try:
                        self.alerts.record_custom_event(
                            rule_id="okx_ip_whitelist",
                            severity="warning",
                            title=f"⚠️ OKX IP 白名單阻擋 ({new_ip})",
                            message=detail,
                            node_id="master_pi",
                            allow_push=True,
                        )
                    except Exception:
                        pass

    def _get_live_coin_avail(self, ccy: str) -> float:
        """取得 OKX 真實帳戶指定幣種的可用餘額（供實盤賣單防呆核對）"""
        oa = self.okx_account_cache if isinstance(self.okx_account_cache, dict) else None
        if not oa:
            return 0.0
        target = str(ccy or "").upper().split("-")[0]
        for b in (oa.get("balances") or []):
            if str(b.get("ccy") or "").upper() == target:
                return max(0.0, float(b.get("avail_bal") or 0.0))
        return 0.0

    def _clear_champion_positions(self, reason: str = ""):
        """切換實盤／模擬模式時清空 champion 本地殘留倉位，並返還模擬成本現金，避免造成假性大幅回撤觸發熔斷"""
        refund_usdt = 0.0
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT qty, avg_entry_px FROM quant_positions WHERE role = 'champion'").fetchall()
            cnt = len(rows)
            for r in rows:
                refund_usdt += float(r["qty"] or 0.0) * float(r["avg_entry_px"] or 0.0)
            if cnt:
                conn.execute("DELETE FROM quant_positions WHERE role = 'champion'")
        if cnt:
            if refund_usdt > 0:
                self.public_cfg["champion_cash_usdt"] = round(
                    float(self.public_cfg.get("champion_cash_usdt", 10000.0)) + refund_usdt, 4
                )
            if reason:
                self._record_risk_event("info", "mode_position_sync", "", reason)

    def _get_live_capital_snapshot(self) -> Tuple[float, float]:
        """取得 OKX 真實帳戶總淨值 (USD) 與可用 USDT，供實盤模式下單上限安全隔離使用"""
        oa = self.okx_account_cache if isinstance(self.okx_account_cache, dict) else None
        if not oa:
            return 0.0, 0.0
        total_eq = float(oa.get("total_eq_usd") or 0.0)
        avail_usdt = 0.0
        for b in (oa.get("balances") or []):
            if str(b.get("ccy") or "").upper() == "USDT":
                avail_usdt = float(b.get("avail_bal") or 0.0)
                break
        return max(0.0, total_eq), max(0.0, avail_usdt)

    async def _maybe_auto_sync_okx_account(self, max_age_secs: float = 900.0):
        """若已綁定 OKX API Key，啟動後與每 15 分鐘自動背景唯讀同步帳戶餘額、24h 成交與掛單"""
        if not (self.secrets_cfg.get("api_key") and self.secrets_cfg.get("secret_key") and self.secrets_cfg.get("passphrase")):
            return
        now = time.time()
        needs_full = (
            not isinstance(self.okx_account_cache, dict)
            or "fills_24h_count" not in self.okx_account_cache
            or (now - self._last_okx_account_sync_ts) >= max_age_secs
        )
        if not needs_full:
            return
        try:
            await self.sync_okx_account_activity(hours=24)
        except Exception as e:
            # 失敗時退避 5 分鐘再試，並記錄結構化錯誤供前端顯示
            self._last_okx_account_sync_ts = now - max(0.0, max_age_secs - 300.0)
            self._record_okx_sync_error(e)
            logger.debug(f"[QuantEngine] OKX 背景唯讀同步略過: {e}")

    async def check_schedules(self, now_dt: Optional[datetime.datetime] = None) -> Dict[str, Any]:
        """檢查每週自動喚醒 Xavier 訓練排程 & 每日 AI 量化覆盤日報排程"""
        now = now_dt or datetime.datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        weekday = now.weekday()  # 0=Mon .. 6=Sun
        triggered = []

        # 1. 每週自動喚醒 Jetson AGX Xavier 定期自我學習
        if self.public_cfg.get("weekly_train_enabled", False):
            target_wd = int(self.public_cfg.get("weekly_train_weekday", 6))
            target_hm = str(self.public_cfg.get("weekly_train_time", "03:00")).strip()
            day_match = (target_wd == -1) or (weekday == target_wd)
            if day_match and hhmm == target_hm and self.public_cfg.get("last_scheduled_train_date") != today_str:
                self.public_cfg["last_scheduled_train_date"] = today_str
                self._save_config()
                logger.info(f"[QuantSchedule] 觸發每週定期自我學習 ({today_str} {hhmm})，準備自動喚醒 Jetson Xavier...")
                await self.trigger_xavier_training(
                    lookback_bars=int(self.public_cfg.get("weekly_train_bars", 400)),
                    node_id="jetson_agx",
                    auto_wake=bool(self.public_cfg.get("auto_wake_xavier", True)),
                    sleep_after=bool(self.public_cfg.get("auto_sleep_xavier_after", True)),
                    triggered_by="weekly_schedule",
                )
                triggered.append("weekly_train")

        # 2. 每日 OpenClaw / Ollama AI 量化覆盤日報
        if self.public_cfg.get("daily_digest_enabled", False):
            digest_hm = str(self.public_cfg.get("daily_digest_time", "21:30")).strip()
            if hhmm == digest_hm and self.public_cfg.get("last_scheduled_digest_date") != today_str:
                self.public_cfg["last_scheduled_digest_date"] = today_str
                self._save_config()
                logger.info(f"[QuantSchedule] 觸發每日 AI 量化覆盤日報 ({today_str} {hhmm})...")
                asyncio.create_task(self.generate_daily_digest(push_alert=True))
                triggered.append("daily_digest")

        return {"checked_at": f"{today_str} {hhmm}", "triggered": triggered}

    async def run_tick(self, mock_candles_by_symbol: Optional[Dict[str, List[Dict[str, float]]]] = None) -> Dict[str, Any]:
        """執行單輪行情更新、硬止損監控、熔斷檢查、Champion 決策與 Challenger 影子同步"""
        async with self._lock:
            symbols = list(self.firewall.config.get("symbols") or DEFAULT_SYMBOL_WHITELIST)
            bar = str(self.public_cfg.get("bar", "15m"))
            client = self._build_okx_client()

            # 1. 拉取 OKX 即時行情與 15m K 線 (若單元測試注入模擬 K 線則直接使用)
            for sym in symbols:
                try:
                    if mock_candles_by_symbol and sym in mock_candles_by_symbol:
                        candles = mock_candles_by_symbol[sym]
                        last_c = candles[-1]["close"]
                        last_o = candles[-1]["open"] or last_c
                        self.candles_cache[sym] = candles
                        self.market_cache[sym] = {
                            "inst_id": sym,
                            "last": last_c,
                            "bid": last_c * 0.9999,
                            "ask": last_c * 1.0001,
                            "spread_bps": 2.0,
                            "change_24h_pct": round(((last_c - candles[0]["close"]) / candles[0]["close"]) * 100.0, 2),
                            "last_candle_change_pct": (last_c - last_o) / last_o,
                            "funding_rate": 0.0001,
                            "ts": time.time(),
                        }
                    else:
                        ticker, candles, funding = await asyncio.gather(
                            client.get_ticker(sym),
                            client.get_candles(sym, bar=bar, limit=100),
                            client.get_funding_rate(sym),
                        )
                        if candles:
                            last_o = candles[-1]["open"] or ticker["last"]
                            ticker["last_candle_change_pct"] = (ticker["last"] - last_o) / last_o
                        ticker["funding_rate"] = funding
                        self.market_cache[sym] = ticker
                        self.candles_cache[sym] = candles
                except Exception as e:
                    logger.debug(f"抓取 {sym} 行情失敗: {e}")

            self.last_tick_ts = time.time()

            # 2. 更新換日基準淨值 & 檢查日內/回撤雙重熔斷器
            today_str = datetime.date.today().isoformat()
            champ_pf = self._get_portfolio_state("champion")
            if self.public_cfg.get("champion_day_str") != today_str:
                self.public_cfg["champion_day_str"] = today_str
                self.public_cfg["champion_day_start_equity"] = champ_pf["equity_usdt"]
                self.firewall.daily_breaker_tripped = False

            cb_res = self.firewall.evaluate_circuit_breakers(
                current_equity=champ_pf["equity_usdt"],
                peak_equity=champ_pf["peak_equity_usdt"],
                day_start_equity=float(self.public_cfg.get("champion_day_start_equity", champ_pf["equity_usdt"])),
            )
            for ev_type, msg in cb_res.get("newly_tripped", []):
                self._record_risk_event("critical", ev_type, "", msg)
                self._push_alert("🚨 量化風控自動熔斷", msg)

            # 3. 評估 Champion 與 Challenger (影子擂台)
            champ_model = self.get_model_by_role("champion")
            chall_model = self.get_model_by_role("challenger")

            actions_taken = []
            regimes_seen = []

            for role, model_rec in [("champion", champ_model), ("challenger", chall_model)]:
                if not model_rec:
                    continue
                pf = self._get_portfolio_state(role)
                positions = pf["positions"]

                for sym in symbols:
                    mkt = self.market_cache.get(sym)
                    candles = self.candles_cache.get(sym)
                    if not mkt or not candles or len(candles) < 25:
                        continue

                    pos = positions.get(sym)
                    # 3a. 強制硬止損 / 止盈監控 (優先級最高，即使在急停或熔斷時止損仍須保命執行)
                    if pos:
                        last_px = float(mkt["last"])
                        if pos["stop_loss_px"] > 0 and last_px <= pos["stop_loss_px"]:
                            res = await self._submit_intent(
                                OrderIntent(
                                    cl_ord_id=f"sl{int(time.time())}{uuid.uuid4().hex[:6]}",
                                    inst_id=sym,
                                    side="sell",
                                    requested_notional_usdt=pos["qty"] * last_px,
                                    qty=pos["qty"],
                                    reason=f"觸發硬止損保命平倉 (市價 {last_px:.2f} <= SL {pos['stop_loss_px']:.2f})",
                                    role=role,
                                    model_id=model_rec["model_id"],
                                    is_risk_reducing=True,
                                )
                            )
                            actions_taken.append(res)
                            continue
                        if pos["take_profit_px"] > 0 and last_px >= pos["take_profit_px"]:
                            res = await self._submit_intent(
                                OrderIntent(
                                    cl_ord_id=f"tp{int(time.time())}{uuid.uuid4().hex[:6]}",
                                    inst_id=sym,
                                    side="sell",
                                    requested_notional_usdt=pos["qty"] * last_px,
                                    qty=pos["qty"],
                                    reason=f"觸發目標止盈鎖利 (市價 {last_px:.2f} >= TP {pos['take_profit_px']:.2f})",
                                    role=role,
                                    model_id=model_rec["model_id"],
                                    is_risk_reducing=True,
                                )
                            )
                            actions_taken.append(res)
                            continue

                    # 3b. 策略與 ML Meta-Labeler 訊號推論
                    sig = evaluate_signal(
                        model_rec["artifact"],
                        candles,
                        has_position=bool(pos),
                        entry_px=pos["avg_entry_px"] if pos else 0.0,
                        funding_rate=mkt.get("funding_rate"),
                    )
                    if role == "champion":
                        self.signal_cache[sym] = {
                            "inst_id": sym,
                            "action": sig["action"],
                            "regime": sig.get("regime", "range"),
                            "confidence": sig.get("confidence", 0.0),
                            "reason": sig.get("reason", ""),
                            "rsi_14": round(float((sig.get("features") or {}).get("rsi_14", 50.0)), 1),
                            "atr_pct": round(float((sig.get("features") or {}).get("atr_pct", 0.0)) * 100.0, 2),
                            "ts": self.last_tick_ts,
                        }
                        regimes_seen.append(sig.get("regime", "range"))

                    if not self.public_cfg.get("auto_trade", True):
                        continue

                    if sig["action"] == "buy" and not pos:
                        exec_mode = self.public_cfg.get("execution_mode", "paper")
                        if role == "champion" and exec_mode == "live":
                            live_eq, live_avail_usdt = self._get_live_capital_snapshot()
                            min_notional = float(self.firewall.config.get("min_order_notional_usdt", 5.0))
                            if live_eq <= 0 or live_avail_usdt < min_notional:
                                self._record_live_skip_throttled(
                                    sym,
                                    f"實盤略過 {sym} 買入訊號：可用 USDT ({live_avail_usdt:.2f}) 低於最小下單額 ({min_notional:.1f} USDT) 或尚無最新實盤餘額",
                                )
                                continue
                            max_single_live = min(
                                live_eq * self.firewall.config["max_single_order_pct"],
                                live_avail_usdt * 0.95,
                            )
                            scaled_notional = max_single_live * float(sig.get("size_scale", 0.8))
                            # 小額實盤友善：安全單筆上限已 >= 最小下單額，但半凱利縮放後略低於門檻時，自動補齊至最小下單額（仍嚴格受 max_single_live 與硬風控鉗制）
                            if scaled_notional < min_notional and max_single_live >= min_notional:
                                base_notional = min_notional
                            else:
                                base_notional = scaled_notional
                            if base_notional < min_notional:
                                self._record_live_skip_throttled(
                                    sym,
                                    f"實盤略過 {sym} 買入訊號：依總資產 ${live_eq:.2f} × 單筆上限 {self.firewall.config['max_single_order_pct']*100:.0f}% 計算安全額度為 {max_single_live:.2f} USDT，低於最小下單額 {min_notional:.1f} USDT",
                                )
                                continue
                        else:
                            base_notional = pf["equity_usdt"] * self.firewall.config["max_single_order_pct"] * float(sig.get("size_scale", 0.8))
                        res = await self._submit_intent(
                            OrderIntent(
                                cl_ord_id=f"b{role[0]}{int(time.time())}{uuid.uuid4().hex[:6]}",
                                inst_id=sym,
                                side="buy",
                                requested_notional_usdt=round(base_notional, 2),
                                stop_loss_pct=float(sig.get("stop_loss_pct", 0.025)),
                                take_profit_pct=float(sig.get("take_profit_pct", 0.05)),
                                reason=sig.get("reason", ""),
                                role=role,
                                model_id=model_rec["model_id"],
                            )
                        )
                        actions_taken.append(res)
                    elif sig["action"] == "sell" and pos:
                        res = await self._submit_intent(
                            OrderIntent(
                                cl_ord_id=f"s{role[0]}{int(time.time())}{uuid.uuid4().hex[:6]}",
                                inst_id=sym,
                                side="sell",
                                requested_notional_usdt=pos["qty"] * float(mkt["last"]),
                                qty=pos["qty"],
                                reason=sig.get("reason", ""),
                                role=role,
                                model_id=model_rec["model_id"],
                                is_risk_reducing=bool(sig.get("is_risk_reducing", True)),
                            )
                        )
                        actions_taken.append(res)

            # 4. 記錄權益曲線時序點 (約每 5 分鐘或有成交時記錄一筆，避免 DB 膨脹)
            dom_regime = regimes_seen[0] if regimes_seen else "range"
            self._maybe_record_equity("champion", dom_regime, force=bool(actions_taken))
            if chall_model:
                self._maybe_record_equity("challenger", dom_regime, force=bool(actions_taken))
            self._save_config()

            return {"ok": True, "ts": self.last_tick_ts, "actions": actions_taken, "circuit_breakers": cb_res}

    def _maybe_record_equity(self, role: str, regime: str, force: bool = False):
        pf = self._get_portfolio_state(role)
        now = time.time()
        mode = "shadow" if role == "challenger" else self.public_cfg.get("execution_mode", "paper")
        with self.db._lock, self.db._connect() as conn:
            last = conn.execute("SELECT ts FROM quant_equity_ts WHERE role = ? ORDER BY ts DESC LIMIT 1", (role,)).fetchone()
            if not force and last and (now - float(last["ts"]) < 300.0):
                return
            conn.execute(
                """INSERT INTO quant_equity_ts (ts, role, mode, equity_usdt, cash_usdt, unrealized_pnl, realized_pnl, drawdown_pct, regime)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (now, role, mode, pf["equity_usdt"], pf["cash_usdt"], pf["unrealized_pnl"], pf["realized_pnl"], pf["drawdown_pct"], regime),
            )
            # 僅保留 90 天權益曲線
            conn.execute("DELETE FROM quant_equity_ts WHERE ts < ?", (now - 90 * 86400.0,))

    async def _submit_intent(self, intent: OrderIntent) -> Dict[str, Any]:
        """統一單一出口：所有手動或策略委託都必須先過硬風控防火牆，才能寫入帳本或送出 OKX 模擬盤"""
        role = intent.role
        mode = "shadow" if role == "challenger" else self.public_cfg.get("execution_mode", "paper")
        pf = self._get_portfolio_state(role)
        mkt = self.market_cache.get(intent.inst_id) or {}
        demo_stats = self._get_demo_stats()

        # P0-1 安全隔離：LIVE 實盤買單強制以真實 OKX 總資產與可用 USDT 進行風控審查，絕不混用模擬盤 $10,000 本金
        fw_portfolio = pf
        if role == "champion" and mode == "live" and intent.side == "buy":
            live_eq, live_avail_usdt = self._get_live_capital_snapshot()
            if live_eq <= 0:
                reason_str = "尚無有效 OKX 實盤餘額快照，已安全攔截實盤買單（請先刷新 OKX 帳戶連線）"
                self._record_risk_event("warning", "order_rejected", intent.inst_id, f"[champion] 拒單: {reason_str}")
                return {"status": "rejected", "cl_ord_id": intent.cl_ord_id, "reasons": [reason_str], "checks": []}
            fw_portfolio = {
                **pf,
                "equity_usdt": live_eq,
                "cash_usdt": live_avail_usdt,
                "exposure_pct": round(max(0.0, (live_eq - live_avail_usdt) / live_eq) * 100.0, 1) if live_eq > 0 else 0.0,
            }

        decision = self.firewall.validate_order_intent(
            intent=intent,
            execution_mode="paper" if role == "challenger" else mode,
            portfolio=fw_portfolio,
            market=mkt,
            demo_stats=demo_stats,
            api_audit=self.last_api_audit,
        )

        now = time.time()
        if not decision.approved:
            reason_str = "; ".join(decision.reasons)
            with self.db._lock, self.db._connect() as conn:
                conn.execute(
                    """INSERT OR IGNORE INTO quant_orders
                       (id, ts, mode, role, model_id, inst_id, side, order_type, qty, price, notional_usdt, fee_usdt, slippage_bps, status, reason, risk_checks_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'market', ?, ?, ?, 0, 0, 'rejected', ?, ?)""",
                    (
                        intent.cl_ord_id, now, mode, role, intent.model_id, intent.inst_id, intent.side,
                        intent.qty, float(mkt.get("last") or 0.0), intent.requested_notional_usdt,
                        reason_str, json.dumps(decision.checks, ensure_ascii=False),
                    ),
                )
            self._record_risk_event("warning", "order_rejected", intent.inst_id, f"[{role}] 拒單: {reason_str}")
            return {"status": "rejected", "cl_ord_id": intent.cl_ord_id, "reasons": decision.reasons, "checks": decision.checks}

        # 通過風控！計算模擬/實際成交價 (含保守滑價與 Taker 手續費)
        last_px = float(mkt["last"])
        slip_factor = (1.0 + PAPER_SLIPPAGE_BPS / 10000.0) if intent.side == "buy" else (1.0 - PAPER_SLIPPAGE_BPS / 10000.0)
        fill_px = round(last_px * slip_factor, 4)
        okx_ord_id = ""
        sl_ord_id = ""

        # 若為 Champion 且模式為 okx_demo (或解鎖後的 live)，呼叫 OKX v5 API
        if role == "champion" and mode in ("okx_demo", "live"):
            # 實盤賣單防呆：核對 OKX 真實可用餘額，避免本地殘留模擬盤倉位或已手動平倉部位反覆送出失敗賣單 (code=1 / 51008)
            if mode == "live" and intent.side == "sell":
                base_ccy = intent.inst_id.split("-")[0].upper()
                real_avail = self._get_live_coin_avail(base_ccy)
                min_sell_qty = 1.0 / max(last_px, 1e-6)  # 低於約 $1 USD 視同無可賣實盤持倉
                if real_avail < min_sell_qty:
                    pos_key = f"{role}:{intent.inst_id}"
                    refund = 0.0
                    with self.db._lock, self.db._connect() as conn:
                        row = conn.execute("SELECT qty, avg_entry_px FROM quant_positions WHERE pos_key = ?", (pos_key,)).fetchone()
                        if row:
                            refund = float(row["qty"] or 0.0) * float(row["avg_entry_px"] or 0.0)
                        conn.execute("DELETE FROM quant_positions WHERE pos_key = ?", (pos_key,))
                    if refund > 0:
                        self.public_cfg["champion_cash_usdt"] = round(
                            float(self.public_cfg.get("champion_cash_usdt", 10000.0)) + refund, 4
                        )
                        self._save_config()
                    note = f"OKX 實盤帳戶 {base_ccy} 可用餘額為 {real_avail:.6g}（無對應實盤持倉，應為先前模擬盤殘留部位），已自動同步清理本地帳本並略過實盤賣單。"
                    self._record_risk_event("info", "live_ghost_pos_cleaned", intent.inst_id, note)
                    self.okx_sync_error = None
                    self.last_error = ""
                    return {"status": "skipped", "cl_ord_id": intent.cl_ord_id, "reasons": [note]}
                if decision.adjusted_qty > real_avail:
                    decision.adjusted_qty = round(real_avail * 0.999, 8)

            client = self._build_okx_client(mode)
            if intent.side == "buy":
                okx_res = await client.place_spot_market_order(
                    intent.inst_id, "buy", decision.adjusted_notional_usdt, intent.cl_ord_id, tgt_ccy="quote_ccy"
                )
                okx_ord_id = okx_res.get("okx_ord_id", "")
                est_qty = (decision.adjusted_notional_usdt * (1.0 - TAKER_FEE_RATE)) / fill_px
                try:
                    sl_res = await client.place_exchange_stop_loss(
                        intent.inst_id, est_qty, decision.stop_loss_px, decision.take_profit_px, f"sl{intent.cl_ord_id[:20]}"
                    )
                    sl_ord_id = sl_res.get("algo_id", "")
                except Exception as sl_err:
                    logger.warning(f"OKX 模擬盤掛載條件止損單提醒 ({intent.inst_id}): {sl_err}")
            else:
                await client.cancel_all_algo_orders(intent.inst_id)
                okx_res = await client.place_spot_market_order(
                    intent.inst_id, "sell", decision.adjusted_qty, intent.cl_ord_id, tgt_ccy="base_ccy"
                )
                okx_ord_id = okx_res.get("okx_ord_id", "")

        # 更新本地精確帳本 (paper / okx_demo 同步帳本 / shadow 影子帳本)
        cash_key = "champion_cash_usdt" if role == "champion" else "challenger_cash_usdt"
        pnl_usdt = 0.0
        pos_key = f"{role}:{intent.inst_id}"

        if intent.side == "buy":
            notional = decision.adjusted_notional_usdt
            fee = round(notional * TAKER_FEE_RATE, 4)
            net_notional = notional - fee
            filled_qty = round(net_notional / fill_px, 8)
            self.public_cfg[cash_key] = round(float(self.public_cfg.get(cash_key, 10000.0)) - notional, 4)

            with self.db._lock, self.db._connect() as conn:
                old = conn.execute("SELECT * FROM quant_positions WHERE pos_key = ?", (pos_key,)).fetchone()
                if old and float(old["qty"]) > 0:
                    new_qty = float(old["qty"]) + filled_qty
                    avg_px = ((float(old["qty"]) * float(old["avg_entry_px"])) + (filled_qty * fill_px)) / new_qty
                    conn.execute(
                        """UPDATE quant_positions SET qty=?, avg_entry_px=?, stop_loss_px=?, take_profit_px=?, sl_ord_id=?, updated_at=?
                           WHERE pos_key=?""",
                        (new_qty, avg_px, decision.stop_loss_px, decision.take_profit_px, sl_ord_id, now, pos_key),
                    )
                else:
                    conn.execute(
                        """INSERT OR REPLACE INTO quant_positions
                           (pos_key, role, inst_id, qty, avg_entry_px, stop_loss_px, take_profit_px, sl_ord_id, opened_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (pos_key, role, intent.inst_id, filled_qty, fill_px, decision.stop_loss_px, decision.take_profit_px, sl_ord_id, now, now),
                    )
        else:
            filled_qty = decision.adjusted_qty
            gross_proceeds = filled_qty * fill_px
            fee = round(gross_proceeds * TAKER_FEE_RATE, 4)
            net_proceeds = gross_proceeds - fee
            notional = round(gross_proceeds, 2)
            self.public_cfg[cash_key] = round(float(self.public_cfg.get(cash_key, 10000.0)) + net_proceeds, 4)

            with self.db._lock, self.db._connect() as conn:
                old = conn.execute("SELECT * FROM quant_positions WHERE pos_key = ?", (pos_key,)).fetchone()
                avg_entry = float(old["avg_entry_px"]) if old else fill_px
                pnl_usdt = round((fill_px - avg_entry) * filled_qty - fee, 2)
                rem_qty = max(0.0, (float(old["qty"]) if old else 0.0) - filled_qty)
                if rem_qty <= 1e-8:
                    conn.execute("DELETE FROM quant_positions WHERE pos_key = ?", (pos_key,))
                else:
                    conn.execute("UPDATE quant_positions SET qty=?, updated_at=? WHERE pos_key=?", (rem_qty, now, pos_key))

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO quant_orders
                   (id, ts, mode, role, model_id, inst_id, side, order_type, qty, price, notional_usdt, fee_usdt, slippage_bps, status, okx_ord_id, stop_loss_px, take_profit_px, pnl_usdt, reason, risk_checks_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'market', ?, ?, ?, ?, ?, 'filled', ?, ?, ?, ?, ?, ?)""",
                (
                    intent.cl_ord_id, now, mode, role, intent.model_id, intent.inst_id, intent.side,
                    filled_qty, fill_px, notional, fee, PAPER_SLIPPAGE_BPS,
                    okx_ord_id, decision.stop_loss_px, decision.take_profit_px, pnl_usdt,
                    intent.reason, json.dumps(decision.checks, ensure_ascii=False),
                ),
            )

        if role == "champion":
            side_tw = "買入" if intent.side == "buy" else "賣出"
            pnl_note = f" · 實現盈虧: {pnl_usdt:+.2f} USDT" if intent.side == "sell" else f" · 強制止損: {decision.stop_loss_px:.2f}"
            self._push_alert(
                f"📈 量化模擬{side_tw}成交 ({intent.inst_id})",
                f"模式: {mode.upper()} | 均價: {fill_px:.2f} | 金額: {notional:.2f} USDT{pnl_note}\n原因: {intent.reason}",
            )

        return {
            "status": "filled",
            "cl_ord_id": intent.cl_ord_id,
            "mode": mode,
            "role": role,
            "inst_id": intent.inst_id,
            "side": intent.side,
            "qty": filled_qty,
            "price": fill_px,
            "notional_usdt": notional,
            "fee_usdt": fee,
            "stop_loss_px": decision.stop_loss_px,
            "take_profit_px": decision.take_profit_px,
            "pnl_usdt": pnl_usdt,
        }

    # ------------------------------------------------------------------
    # Admin Controls: Manual Sim Order, Emergency Kill-Switch, Settings, Reset
    # ------------------------------------------------------------------
    async def place_manual_test_order(self, inst_id: str, side: str, notional_usdt: float = 200.0) -> Dict[str, Any]:
        """管理員於儀表板發起一筆模擬測試下單 (同樣嚴格受硬風控防火牆檢核)"""
        async with self._lock:
            sym = inst_id.upper().strip()
            if sym not in self.market_cache:
                client = self._build_okx_client()
                self.market_cache[sym] = await client.get_ticker(sym)
            champ = self.get_model_by_role("champion")
            pos = self._get_positions("champion").get(sym)
            intent = OrderIntent(
                cl_ord_id=f"man{int(time.time())}{uuid.uuid4().hex[:6]}",
                inst_id=sym,
                side=side.lower(),
                requested_notional_usdt=float(notional_usdt),
                qty=float(pos["qty"]) if (side.lower() == "sell" and pos) else 0.0,
                stop_loss_pct=self.firewall.config["default_stop_loss_pct"],
                take_profit_pct=self.firewall.config["default_take_profit_pct"],
                reason="管理員於儀表板手動測試模擬委託",
                role="champion",
                model_id=champ["model_id"] if champ else "manual",
                is_risk_reducing=(side.lower() == "sell"),
            )
            res = await self._submit_intent(intent)
            self._maybe_record_equity("champion", "manual", force=True)
            self._save_config()
            return res

    async def trigger_emergency_kill_switch(self, close_positions: bool = True, reason: str = "管理員按下緊急急停紅鈕") -> Dict[str, Any]:
        """🛑 一鍵緊急急停：立即鎖死引擎、撤銷所有掛單並可選擇一鍵市價清倉"""
        async with self._lock:
            self.firewall.trigger_kill_switch(reason)
            self.public_cfg["auto_trade"] = False
            closed = []
            client = self._build_okx_client()

            for sym in list(self.firewall.config.get("symbols") or DEFAULT_SYMBOL_WHITELIST):
                try:
                    await client.cancel_all_algo_orders(sym)
                except Exception:
                    pass

            if close_positions:
                positions = self._get_positions("champion")
                for sym, pos in positions.items():
                    if sym not in self.market_cache:
                        self.market_cache[sym] = {"last": pos["mark_px"], "spread_bps": 2.0, "ts": time.time()}
                    res = await self._submit_intent(
                        OrderIntent(
                            cl_ord_id=f"kill{int(time.time())}{uuid.uuid4().hex[:5]}",
                            inst_id=sym,
                            side="sell",
                            requested_notional_usdt=pos["market_value_usdt"],
                            qty=pos["qty"],
                            reason=f"緊急急停一鍵平倉 ({reason})",
                            role="champion",
                            model_id="kill_switch",
                            is_risk_reducing=True,
                        )
                    )
                    closed.append(res)

            self._record_risk_event("critical", "kill_switch", "", f"緊急急停已啟動: {reason}，已平倉 {len(closed)} 筆部位")
            self._push_alert("🛑 量化緊急急停已觸發", f"原因: {reason}\n交易引擎已全面鎖死，已自動平倉 {len(closed)} 筆持倉。")
            self._save_config()
            return {"status": "kill_switch_active", "closed_positions": closed, "risk_status": self.firewall.get_status()}

    async def reset_kill_switch(self) -> Dict[str, Any]:
        async with self._lock:
            self.firewall.reset_kill_switch_and_breakers()
            pf = self._get_portfolio_state("champion")
            self.public_cfg["champion_day_start_equity"] = pf["equity_usdt"]
            self.public_cfg["champion_peak_equity"] = pf["equity_usdt"]
            self._record_risk_event("info", "kill_switch_reset", "", "管理員手動重置緊急急停與熔斷器，恢復安全監控")
            self._save_config()
            return {"status": "reset", "risk_status": self.firewall.get_status()}

    async def reset_paper_account(self, initial_capital_usdt: float = 10000.0) -> Dict[str, Any]:
        """重置模擬盤本金與模擬交易紀錄 (不影響歷史已訓練模型)"""
        async with self._lock:
            cap = max(100.0, min(1000000.0, float(initial_capital_usdt)))
            now = time.time()
            with self.db._lock, self.db._connect() as conn:
                conn.execute("DELETE FROM quant_positions")
                conn.execute("DELETE FROM quant_orders")
                conn.execute("DELETE FROM quant_equity_ts")
            self.public_cfg["initial_capital_usdt"] = cap
            self.public_cfg["champion_cash_usdt"] = cap
            self.public_cfg["champion_peak_equity"] = cap
            self.public_cfg["champion_day_start_equity"] = cap
            self.public_cfg["challenger_cash_usdt"] = cap
            self.public_cfg["challenger_peak_equity"] = cap
            self.public_cfg["demo_started_at"] = now
            self.firewall.reset_kill_switch_and_breakers()
            self._maybe_record_equity("champion", "reset", force=True)
            self._save_config()
            return {"status": "reset", "initial_capital_usdt": cap}

    async def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """更新模擬設定、OKX 加密憑證與硬風控參數 (實盤切換受物理鎖強制攔截)"""
        async with self._lock:
            req_mode = payload.get("execution_mode")
            if req_mode in ("paper", "okx_demo", "live"):
                old_mode = self.public_cfg.get("execution_mode", "paper")
                if req_mode == "live":
                    elig = self.firewall.check_live_unlock_eligibility(self._get_demo_stats(), self.last_api_audit)
                    if not elig["eligible"]:
                        failed_labels = [c["label"] for c in elig["checks"] if not c["passed"]]
                        raise LiveTradingLockedError("實盤模式已物理鎖定！尚未通過門檻：" + "、".join(failed_labels))
                if req_mode != old_mode and ("live" in (req_mode, old_mode)):
                    self._clear_champion_positions(
                        f"執行模式由 {old_mode.upper()} 切換為 {req_mode.upper()}，已自動隔離清空舊模式本地殘留持倉，避免誤平倉。"
                    )
                self.public_cfg["execution_mode"] = req_mode

            for bool_key in (
                "enabled",
                "auto_trade",
                "auto_promote_challenger",
                "weekly_train_enabled",
                "auto_wake_xavier",
                "auto_sleep_xavier_after",
                "daily_digest_enabled",
            ):
                if bool_key in payload:
                    self.public_cfg[bool_key] = bool(payload[bool_key])

            if "weekly_train_weekday" in payload:
                wd = int(payload["weekly_train_weekday"])
                self.public_cfg["weekly_train_weekday"] = wd if -1 <= wd <= 6 else 6
            if "weekly_train_time" in payload and payload["weekly_train_time"]:
                self.public_cfg["weekly_train_time"] = str(payload["weekly_train_time"]).strip()[:5]
            if "weekly_train_bars" in payload:
                self.public_cfg["weekly_train_bars"] = max(150, min(1200, int(payload["weekly_train_bars"])))
            if "daily_digest_time" in payload and payload["daily_digest_time"]:
                self.public_cfg["daily_digest_time"] = str(payload["daily_digest_time"]).strip()[:5]
            if "digest_model" in payload and payload["digest_model"]:
                self.public_cfg["digest_model"] = str(payload["digest_model"]).strip()
            if "openclaw_url" in payload and payload["openclaw_url"]:
                self.public_cfg["openclaw_url"] = str(payload["openclaw_url"]).strip()

            if "poll_interval_secs" in payload:
                self.public_cfg["poll_interval_secs"] = max(10, min(300, int(payload["poll_interval_secs"])))

            if isinstance(payload.get("risk_config"), dict):
                self.firewall.update_config(payload["risk_config"])

            # 加密保存 OKX API 憑證 (前端傳入 ******** 時保留舊密文；更換憑證時重置安檢結果要求重新驗證)
            creds_changed = False
            for sec_key in ("api_key", "secret_key", "passphrase"):
                if sec_key in payload and payload[sec_key] is not None and payload[sec_key] != "********":
                    new_val = str(payload[sec_key]).strip()
                    if new_val != self.secrets_cfg.get(sec_key, ""):
                        creds_changed = True
                    self.secrets_cfg[sec_key] = new_val
            if creds_changed:
                self.last_api_audit = None
                self.okx_account_cache = None
                self.public_cfg.pop("last_api_audit", None)
                self.public_cfg.pop("okx_account_snapshot", None)

            # 加密保存 OKX 專用固定出口 Proxy（支援 http/https/socks5/socks5h；傳入遮罩或 ******** 保留原值；傳空字串清除回直連）
            if "proxy_url" in payload and payload["proxy_url"] is not None:
                raw_proxy = str(payload["proxy_url"]).strip()
                cur_proxy = self.secrets_cfg.get("proxy_url", "")
                cur_masked = mask_proxy_url(cur_proxy)
                if raw_proxy == "":
                    self.secrets_cfg["proxy_url"] = ""
                elif raw_proxy not in ("********", cur_masked):
                    self.secrets_cfg["proxy_url"] = validate_proxy_url(raw_proxy)

            self._save_config()
            return self.get_overview()

    def _record_okx_daily_equity(self, total_eq_usd: float) -> Dict[str, Any]:
        """記錄 OKX 每日基準淨值並計算今日賺賠（與昨日收盤或今日首筆淨值比較）"""
        today = datetime.date.today().isoformat()
        hist = self.public_cfg.get("okx_daily_equity")
        if not isinstance(hist, dict):
            hist = {}
        # 找昨日（或最近一個前日）收盤淨值作為今日盈虧基準
        prev_dates = sorted(d for d in hist.keys() if d < today)
        prev_close = float((hist[prev_dates[-1]] or {}).get("latest_eq_usd") or 0.0) if prev_dates else 0.0

        rec = hist.get(today)
        if not isinstance(rec, dict):
            base_open = prev_close if prev_close > 0 else total_eq_usd
            rec = {"open_eq_usd": round(base_open, 4), "latest_eq_usd": round(total_eq_usd, 4), "updated_ts": time.time()}
        else:
            if prev_close > 0 and float(rec.get("open_eq_usd") or 0) <= 0:
                rec["open_eq_usd"] = round(prev_close, 4)
            rec["latest_eq_usd"] = round(total_eq_usd, 4)
            rec["updated_ts"] = time.time()
        hist[today] = rec
        # 只保留最近 90 天
        for old_d in sorted(hist.keys())[:-90]:
            hist.pop(old_d, None)
        self.public_cfg["okx_daily_equity"] = hist

        base_eq = float(rec.get("open_eq_usd") or total_eq_usd or 0.0)
        delta_usd = round(total_eq_usd - base_eq, 2)
        delta_pct = round((delta_usd / base_eq) * 100.0, 2) if base_eq > 0 else 0.0
        if delta_usd > 0.01:
            verdict = "獲利"
        elif delta_usd < -0.01:
            verdict = "虧損"
        else:
            verdict = "持平"
        return {
            "base_eq_usd": round(base_eq, 2),
            "daily_delta_usd": delta_usd,
            "daily_delta_pct": delta_pct,
            "verdict": verdict,
        }

    async def sync_okx_account_activity(self, hours: int = 24) -> Optional[Dict[str, Any]]:
        """唯讀同步 OKX 帳戶資產、近 24h 成交、帳單異動、掛單與今日賺賠統計"""
        if not (self.secrets_cfg.get("api_key") and self.secrets_cfg.get("secret_key") and self.secrets_cfg.get("passphrase")):
            return None
        client = self._build_okx_client("okx_demo")
        preferred_demo: Optional[bool] = None
        if isinstance(self.last_api_audit, dict) and self.last_api_audit.get("key_env") in ("demo", "live"):
            preferred_demo = self.last_api_audit["key_env"] == "demo"
        try:
            act = await client.fetch_account_activity(force_demo=preferred_demo, hours=hours)
        except Exception as e:
            self._record_okx_sync_error(e)
            raise
        pnl_info = self._record_okx_daily_equity(float(act.get("total_eq_usd") or 0.0))
        audit = self.last_api_audit if isinstance(self.last_api_audit, dict) else {}
        merged = {
            **act,
            **pnl_info,
            "perms": audit.get("perms") or [],
            "ip_whitelist": audit.get("ip_whitelist") or "",
            "has_withdraw": bool(audit.get("has_withdraw", False)),
        }
        self.okx_account_cache = merged
        self._last_okx_account_sync_ts = float(merged.get("updated_ts") or time.time())
        self.okx_sync_error = None
        self.last_error = ""
        self._last_ip_alert_value = ""
        self.public_cfg["okx_account_snapshot"] = merged
        self._save_config()
        return merged

    async def test_okx_demo_connection(self) -> Dict[str, Any]:
        """測試 OKX API 連線並執行強制唯讀權限安檢 (含提幣權限立即拒絕；已啟用實體旗標時支援實盤 Key 唯讀安檢)"""
        client = self._build_okx_client("okx_demo")
        try:
            res = await client.verify_connection(force_demo=True, allow_live_fallback=True)
            self.last_api_audit = res.get("audit")
            self.public_cfg["last_api_audit"] = self.last_api_audit
            try:
                synced = await self.sync_okx_account_activity(hours=24)
                if synced:
                    res["account_activity"] = synced
            except Exception as sync_err:
                logger.debug(f"OKX activity follow-up sync skipped: {sync_err}")
                pnl_info = self._record_okx_daily_equity(float(res.get("total_eq_usd") or 0.0))
                now_ts = time.time()
                self.okx_account_cache = {
                    "key_env": res.get("key_env", "demo" if res.get("simulated_header") else "live"),
                    "total_eq_usd": res.get("total_eq_usd", 0.0),
                    "balances": res.get("balances") or [],
                    "perms": (res.get("audit") or {}).get("perms") or [],
                    "ip_whitelist": (res.get("audit") or {}).get("ip_whitelist") or "",
                    "has_withdraw": bool((res.get("audit") or {}).get("has_withdraw", False)),
                    "updated_ts": now_ts,
                    **pnl_info,
                }
                self._last_okx_account_sync_ts = now_ts
                self.public_cfg["okx_account_snapshot"] = self.okx_account_cache
                self._save_config()
            return res
        except DangerousApiKeyError as e:
            self.last_api_audit = {"safe": False, "has_withdraw": True, "reason": str(e)}
            self.public_cfg["last_api_audit"] = self.last_api_audit
            self._save_config()
            self._record_risk_event("critical", "dangerous_api_key", "", str(e))
            raise

    # ------------------------------------------------------------------
    # Remote Self-Learning Orchestration on Jetson AGX Xavier (with Auto-Wake/Sleep)
    # ------------------------------------------------------------------
    async def trigger_xavier_training(
        self,
        lookback_bars: int = 400,
        node_id: str = "jetson_agx",
        auto_wake: Optional[bool] = None,
        sleep_after: Optional[bool] = None,
        triggered_by: str = "manual",
    ) -> Dict[str, Any]:
        """在 Jetson AGX Xavier 上觸發一輪 Walk-Forward 自我學習 (支援休眠自動喚醒與訓完自動休眠)"""
        if self.training_status.get("running"):
            return {"status": "already_running", "training": self.training_status}

        eff_wake = bool(self.public_cfg.get("auto_wake_xavier", True)) if auto_wake is None else bool(auto_wake)
        eff_sleep = bool(self.public_cfg.get("auto_sleep_xavier_after", True)) if sleep_after is None else bool(sleep_after)

        self.training_status.update({
            "running": True,
            "node_id": node_id,
            "started_at": time.time(),
            "finished_at": 0.0,
            "status": "running",
            "triggered_by": triggered_by,
            "woke_node": False,
            "slept_node_after": False,
            "message": f"正在準備 {node_id} 執行 Purged Walk-Forward 自我學習 ({triggered_by})...",
            "logs": "",
        })
        self._training_task = asyncio.create_task(
            self._run_training_job(
                lookback_bars=lookback_bars,
                node_id=node_id,
                auto_wake=eff_wake,
                sleep_after=eff_sleep,
                triggered_by=triggered_by,
            )
        )
        return {"status": "started", "training": self.training_status}

    async def _run_training_job(
        self,
        lookback_bars: int = 400,
        node_id: str = "jetson_agx",
        auto_wake: bool = True,
        sleep_after: bool = True,
        triggered_by: str = "manual",
    ):
        loop = asyncio.get_running_loop()
        woke_by_job = False
        dev = self.db.get_device(node_id, include_secrets=True)
        try:
            # 1. 若開啟自動喚醒且 Xavier 目前休眠中，自動透過 NightModeService (WoL + 安全 GPIO) 喚醒並等待上線
            if auto_wake and self.night_mode and dev and dev.get("ip"):
                awake = await self.night_mode.is_host_awake(dev["ip"], int(dev.get("port") or 9100))
                if not awake:
                    self.training_status["message"] = f"☀️ 偵測到 {node_id} 休眠中，正在發送 WoL + 安全 GPIO 喚醒並等待啟動..."
                    self._record_risk_event("info", "xavier_auto_wake", "", f"定期自我學習自動喚醒 {node_id} ({dev['ip']})")
                    await self.night_mode.wake_all(target_ids=[node_id])
                    woke_by_job = True
                    self.training_status["woke_node"] = True
                    # 最多等待 90 秒讓 Jetson Xavier 從 S3/關機完全啟動
                    for _ in range(18):
                        await asyncio.sleep(5.0)
                        if await self.night_mode.is_host_awake(dev["ip"], int(dev.get("port") or 9100)):
                            break
                    # 額外緩衝 3 秒確保 SSH 守護服務就緒
                    await asyncio.sleep(3.0)

            self.training_status["message"] = f"🧠 正在 {node_id} 同步 OKX 歷史 K 線並執行 Purged Walk-Forward 自我學習..."
            symbols_csv = ",".join(self.firewall.config.get("symbols") or DEFAULT_SYMBOL_WHITELIST)
            trainer_dir = os.path.join(self.repo_root, "agents", "quant_trainer") if self.repo_root else ""

            # 優先透過加密 SSH 派發至 Jetson AGX Xavier 執行；若本機測試環境無 Xavier 連線則自動降級本機執行
            async def _run_train_exec():
                if dev and dev.get("ip") and dev.get("ssh_pass") and HAS_PARAMIKO and os.path.isdir(trainer_dir):
                    return await loop.run_in_executor(
                        None, self._execute_remote_xavier_trainer, dev, trainer_dir, symbols_csv, lookback_bars
                    )
                return await loop.run_in_executor(
                    None, self._execute_local_trainer, trainer_dir, symbols_csv, lookback_bars
                )

            if self.compute_queue:
                async with self.compute_queue.acquire(
                    kind="quant_training",
                    title="Quant Walk-Forward 自我學習",
                    stage=f"同步 OKX K 線並訓練 GBDT ({lookback_bars} 根)",
                    target_tab="quant",
                    progress_pct=30,
                    node_id=node_id,
                ) as cq_handle:
                    result = await _run_train_exec()
                    cq_handle.update(progress_pct=92, stage="驗證模型 SHA256 並部署至影子擂台")
            else:
                result = await _run_train_exec()

            artifact = result["artifact"]
            metrics = result["backtest_metrics"]
            sha = result.get("sha256", "")
            reg = self.register_challenger_model(
                artifact=artifact,
                backtest_metrics=metrics,
                trained_on_node=result.get("trained_on", node_id),
                expected_sha256=sha,
                notes=f"Walk-Forward OOS 報酬 {metrics.get('oos_return_pct', 0):+.2f}% · Sharpe {metrics.get('oos_sharpe', 0):.2f} · MaxDD {metrics.get('oos_max_dd_pct', 0):.2f}%",
            )
            self.training_status.update({
                "running": False,
                "finished_at": time.time(),
                "status": "completed",
                "message": f"自我學習完成！新候選模型 {reg['model_id']} 已部署至影子擂台開始平行考核。",
                "logs": result.get("logs", "")[-2000:],
                "last_model_id": reg["model_id"],
            })
            self._push_alert(
                "🧠 量化自我學習完成 (新 Challenger 上場)",
                f"觸發來源: {triggered_by} | 節點: {result.get('trained_on', node_id)} | 模型: {reg['model_id']}\n樣本外回測: 報酬 {metrics.get('oos_return_pct', 0):+.2f}% / Sharpe {metrics.get('oos_sharpe', 0):.2f} / 回撤 {metrics.get('oos_max_dd_pct', 0):.2f}%\n已自動進入影子考場，絕不直接影響現役倉位。",
            )
        except Exception as e:
            logger.error(f"[QuantTrainer] 自我學習任務失敗: {e}")
            self.training_status.update({
                "running": False,
                "finished_at": time.time(),
                "status": "failed",
                "message": f"自我學習任務失敗: {e}",
            })
        finally:
            # 2. 若本次是從休眠中自動喚醒 (或目前處於夜間省電模式) 且勾選訓完自動休眠 -> 安全送回休眠省電
            if sleep_after and self.night_mode and dev and (woke_by_job or self.night_mode.active):
                try:
                    await self.night_mode.sleep_all(target_ids=[node_id])
                    self.training_status["slept_node_after"] = True
                    self.training_status["message"] += f"（已自動讓 {node_id} 恢復夜間休眠省電）"
                    self._record_risk_event("info", "xavier_auto_sleep", "", f"自我學習結束，已自動將 {node_id} 送回夜間休眠省電")
                except Exception as se:
                    logger.warning(f"[QuantTrainer] 訓完自動休眠 {node_id} 失敗: {se}")

    # ------------------------------------------------------------------
    # OpenClaw / Ollama Daily AI Quant Review Digest (Strictly Read-Only!)
    # ------------------------------------------------------------------
    def _build_digest_context(self) -> Dict[str, Any]:
        """組裝唯讀覆盤快照 (絕不含 API Key，亦不賦予 AI 任何下單或風控修改權限)"""
        champ_pf = self._get_portfolio_state("champion")
        arena = self._compute_arena_comparison()
        day_start = float(self.public_cfg.get("champion_day_start_equity", champ_pf["equity_usdt"]) or 1.0)
        daily_pnl = round(champ_pf["equity_usdt"] - day_start, 2)
        daily_pnl_pct = round((daily_pnl / day_start) * 100.0, 2) if day_start > 0 else 0.0

        since_24h = time.time() - 86400.0
        with self.db._lock, self.db._connect() as conn:
            orders_24h = [
                dict(r)
                for r in conn.execute(
                    "SELECT inst_id, side, price, notional_usdt, status, pnl_usdt, reason FROM quant_orders WHERE ts >= ? AND role = 'champion' ORDER BY ts DESC LIMIT 15",
                    (since_24h,),
                ).fetchall()
            ]
            risk_24h = [
                dict(r)
                for r in conn.execute(
                    "SELECT severity, event_type, inst_id, detail FROM quant_risk_events WHERE ts >= ? ORDER BY ts DESC LIMIT 10",
                    (since_24h,),
                ).fetchall()
            ]

        return {
            "date": datetime.date.today().isoformat(),
            "execution_mode": self.public_cfg.get("execution_mode", "paper"),
            "equity_usdt": champ_pf["equity_usdt"],
            "cash_usdt": champ_pf["cash_usdt"],
            "daily_pnl_usdt": daily_pnl,
            "daily_pnl_pct": daily_pnl_pct,
            "total_return_pct": champ_pf["total_return_pct"],
            "drawdown_pct": champ_pf["drawdown_pct"],
            "exposure_pct": champ_pf["exposure_pct"],
            "win_rate_pct": champ_pf["win_rate_pct"],
            "closed_trades": champ_pf["closed_trades"],
            "positions": [
                {
                    "inst_id": p["inst_id"],
                    "qty": round(p["qty"], 6),
                    "entry": p["avg_entry_px"],
                    "mark": p["mark_px"],
                    "stop_loss": p["stop_loss_px"],
                    "take_profit": p["take_profit_px"],
                    "unrealized_pnl": p["unrealized_pnl"],
                    "unrealized_pnl_pct": p["unrealized_pnl_pct"],
                }
                for p in champ_pf["positions"].values()
            ],
            "markets": [
                {
                    "inst_id": m.get("inst_id"),
                    "last": m.get("last"),
                    "change_24h_pct": m.get("change_24h_pct"),
                    "regime": (self.signal_cache.get(m.get("inst_id", "")) or {}).get("regime", "range"),
                }
                for m in self.market_cache.values()
            ],
            "orders_24h_count": len(orders_24h),
            "rejected_24h_count": sum(1 for o in orders_24h if o.get("status") == "rejected"),
            "recent_orders": orders_24h[:6],
            "risk_events_24h": risk_24h[:5],
            "champion_model": (arena.get("champion") or {}).get("model_id", "baseline_v1_0_0"),
            "challenger_model": (arena.get("challenger") or {}).get("model_id", ""),
            "challenger_note": arena.get("promotion_note", ""),
            "kill_switch_active": self.firewall.kill_switch_active,
            "okx_exchange": self.okx_account_cache,
        }

    @staticmethod
    def _build_rule_fallback_digest(ctx: Dict[str, Any]) -> str:
        """當本地 Ollama 休眠或離線時，自動產出結構化繁體中文交易所＋策略覆盤日報 (零失敗保底)"""
        okx = ctx.get("okx_exchange") if isinstance(ctx.get("okx_exchange"), dict) else None
        okx_section = ""
        if okx:
            env_tag = "LIVE 實盤帳戶" if okx.get("key_env") == "live" else "DEMO 模擬盤帳戶"
            verdict = okx.get("verdict") or "持平"
            d_usd = float(okx.get("daily_delta_usd") or 0.0)
            d_pct = float(okx.get("daily_delta_pct") or 0.0)
            tot_eq = float(okx.get("total_eq_usd") or 0.0)
            r_pnl = float(okx.get("realized_pnl_24h") or 0.0)
            fees = float(okx.get("fees_24h_usd") or 0.0)

            act_lines = []
            fills = okx.get("fills_24h") or []
            if fills:
                act_lines.append(
                    f"- 成交紀錄：共 **{okx.get('fills_24h_count', len(fills))} 筆**（買入 {okx.get('buy_count_24h', 0)} 筆 / 賣出 {okx.get('sell_count_24h', 0)} 筆）"
                )
                for f in fills[:5]:
                    act_lines.append(
                        f"  - `{f.get('inst_id')}` {str(f.get('side','')).upper()} 數量 `{f.get('fill_sz')}` @ `${f.get('fill_px')}`（金額 `${f.get('notional')}` · 盈虧 `{float(f.get('fill_pnl') or 0):+.4f}`）"
                    )
            else:
                act_lines.append("- 成交紀錄：近 24 小時無實際買賣成交。")

            bills = okx.get("bills_24h") or []
            if bills:
                bill_types = {}
                for b in bills:
                    lbl = b.get("type_label") or "帳務異動"
                    bill_types[lbl] = bill_types.get(lbl, 0) + 1
                summary_b = "、".join(f"{k} {v} 筆" for k, v in bill_types.items())
                act_lines.append(f"- 帳單異動（劃轉/理財/費用）：共 `{okx.get('bills_24h_count', len(bills))}` 筆（{summary_b}）")

            open_ords = okx.get("open_orders") or []
            if open_ords:
                act_lines.append(f"- 當前未成交掛單：`{len(open_ords)}` 筆")
                for o in open_ords[:4]:
                    act_lines.append(f"  - `{o.get('inst_id')}` {str(o.get('side','')).upper()} 委託價 `${o.get('px')}` 數量 `{o.get('sz')}`")
            else:
                act_lines.append("- 當前未成交掛單：0 筆")

            bal_lines = []
            usdt_avail = 0.0
            usdt_total = 0.0
            top_ccy = None
            for b in (okx.get("balances") or [])[:8]:
                ccy = str(b.get("ccy") or "")
                eq = float(b.get("eq") or 0)
                av = float(b.get("avail_bal") or 0)
                usd = float(b.get("eq_usd") or 0)
                sh = float(b.get("share_pct") or 0)
                if ccy.upper() == "USDT":
                    usdt_avail = av
                    usdt_total = eq
                if top_ccy is None and ccy.upper() not in ("USDT", "USDC", "USDG"):
                    top_ccy = (ccy, sh, usd)
                bal_lines.append(f"- **{ccy}**：總額 `{eq:.6g}`（可用 `{av:.6g}` · 約 `${usd:.2f} USD` · 佔 `{sh:.1f}%`）")

            advice = []
            if usdt_total >= 5 and usdt_avail < 5:
                advice.append(f"目前 USDT 總額約 `{usdt_total:.2f}` 但可用僅 `{usdt_avail:.4f}`，資金可能停留在掛單或理財帳戶；若欲讓自動化策略下單，請保留足夠可用 USDT 於交易帳戶。")
            if top_ccy and top_ccy[1] >= 50.0:
                advice.append(f"單一幣種 `{top_ccy[0]}` 佔總資產達 `{top_ccy[1]:.1f}%`，集中度偏高，建議留意波動風險並設定分批止盈／止損。")
            if not fills and not open_ords:
                advice.append("今日帳戶無主動交易與掛單，維持觀望狀態；可持續觀察大盤狀態（BTC/ETH/SOL）再決定是否調整倉位。")
            advice.append("以上統整與建議僅供數據參考與風控輔助，不構成任何投資建議。")

            okx_section = (
                f"### 📋 1. 今日 OKX 交易所做了什麼（{env_tag}）\n"
                + "\n".join(act_lines)
                + "\n\n"
                f"### 💹 2. 今日賺還是賠（{ctx['date']}）\n"
                f"- 判定結果：**{verdict}**（今日淨值變化 `{d_usd:+.2f} USD / {d_pct:+.2f}%`，基準淨值 `${float(okx.get('base_eq_usd') or tot_eq):.2f}` → 最新 `${tot_eq:.2f}`）\n"
                f"- 近 24h 已實現成交盈虧：`{r_pnl:+.4f} USD` · 手續費支出：`{fees:.4f} USD`\n\n"
                f"### 💰 3. OKX 現在資產總覽（總估值 `${tot_eq:,.2f} USD`）\n"
                + ("\n".join(bal_lines) if bal_lines else "- 暫無餘額資料")
                + "\n\n"
                f"### 💡 4. 今日帳戶建議與風控提醒\n"
                + "\n".join(f"- {a}" for a in advice)
                + "\n\n---\n\n"
            )

        pos_lines = []
        for p in ctx.get("positions") or []:
            dist_sl = round(((p["mark"] - p["stop_loss"]) / p["mark"]) * 100.0, 2) if p["mark"] > 0 else 0.0
            pos_lines.append(
                f"- **{p['inst_id']}**：成本 `${p['entry']}` → 現價 `${p['mark']}`（浮動 `{p['unrealized_pnl']:+.2f} USDT / {p['unrealized_pnl_pct']:+.2f}%`），硬止損 `${p['stop_loss']}`（距止損安全緩衝 `{dist_sl}%`）"
            )
        pos_block = "\n".join(pos_lines) if pos_lines else "- 目前 100% 持有 USDT 安全空倉，無曝險持倉。"

        mkt_lines = [
            f"- {m['inst_id']}：`${m['last']}`（24h `{m['change_24h_pct']:+.2f}%` · 狀態 `{m['regime']}`）"
            for m in (ctx.get("markets") or [])
        ]
        mkt_block = "\n".join(mkt_lines) if mkt_lines else "- 尚待下一輪行情同步。"

        return (
            f"{okx_section}"
            f"### 📊 今日模擬績效總結 ({ctx['date']})\n"
            f"- 執行模式：`{ctx['execution_mode'].upper()}` · 模擬總淨值：**{ctx['equity_usdt']:,.2f} USDT**（今日 `{ctx['daily_pnl_usdt']:+.2f} USDT / {ctx['daily_pnl_pct']:+.2f}%`，最大回撤 `-{ctx['drawdown_pct']}%`）\n"
            f"- 現役 Champion：`{ctx['champion_model']}` · Challenger：`{ctx['challenger_model'] or '尚未部署'}`\n"
            f"{pos_block}\n"
            f"- 市場報價：\n{mkt_block}"
        )

    async def generate_daily_digest(
        self,
        push_alert: bool = True,
        model_override: Optional[str] = None,
        force_fallback: bool = False,
    ) -> Dict[str, Any]:
        """串接本地 Ollama（優先 RTX 4070 / Xavier）生成唯讀每日 OKX 交易所＋策略覆盤日報並寫入 SQLite 歷史"""
        import httpx
        from core.zh_traditional import to_traditional_tw

        # 若已綁定 OKX API Key，先即時唯讀同步近 24h 成交、帳單、掛單與今日淨值賺賠
        if self.secrets_cfg.get("api_key") and self.secrets_cfg.get("secret_key"):
            try:
                await self.sync_okx_account_activity(hours=24)
            except Exception as sync_err:
                logger.info(f"[QuantDigest] OKX 帳戶即時同步略過（沿用快取）: {sync_err}")

        ctx = self._build_digest_context()
        model_name = (model_override or self.public_cfg.get("digest_model") or "qwen2.5:1.5b").strip()
        xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
        xavier_ip = xavier_dev.get("ip") or os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1")

        pos_brief = "; ".join(
            f"{p['inst_id']} 成本{p['entry']:.2f} 現價{p['mark']:.2f} 止損{p['stop_loss']:.2f} 盈虧{p['unrealized_pnl']:+.2f}U"
            for p in (ctx.get("positions") or [])
        ) or "全額空倉"
        mkt_brief = "; ".join(
            f"{m['inst_id']}={m['last']}({m['change_24h_pct']:+.1f}%,{m['regime']})"
            for m in (ctx.get("markets") or [])
        )
        okx = ctx.get("okx_exchange") if isinstance(ctx.get("okx_exchange"), dict) else None
        if okx:
            bal_brief = "; ".join(
                f"{b['ccy']}={b['eq']:.6g}(可用{b['avail_bal']:.6g},約${b['eq_usd']:.2f},{b.get('share_pct',0):.1f}%)"
                for b in (okx.get("balances") or [])[:6]
            ) or "無餘額"
            fill_brief = "; ".join(
                f"{f['inst_id']} {f['side']} {f['fill_sz']}@{f['fill_px']}(盈虧{f['fill_pnl']:+.3f})"
                for f in (okx.get("fills_24h") or [])[:5]
            ) or "今日無成交"
            ord_brief = f"{okx.get('open_orders_count', 0)}筆掛單"
            bill_brief = f"{okx.get('bills_24h_count', 0)}筆帳單異動"
            prompt = (
                "你是唯讀 OKX 交易所帳戶覆盤助理（無下單權）。請嚴格使用【台灣繁體中文（正體中文）】（約320字內、禁止簡體字）"
                "分成 4 個清楚標題撰寫今日統整報告：\n"
                "### 📋 1. 今日交易所做了什麼\n### 💹 2. 賺還是賠\n### 💰 3. 現在資產\n### 💡 4. 操作與風控建議\n"
                "務必根據下方真實數據作答，不可捏造數字，最後加一句「僅供數據參考，不構成投資建議」。\n"
                f"日期:{ctx['date']} OKX帳戶環境:{okx.get('key_env','live')}\n"
                f"今日判定:{okx.get('verdict','持平')} 淨值變化:{float(okx.get('daily_delta_usd') or 0):+.2f} USD ({float(okx.get('daily_delta_pct') or 0):+.2f}%)\n"
                f"總資產估值:${float(okx.get('total_eq_usd') or 0):.2f} USD | 24h已實現盈虧:{float(okx.get('realized_pnl_24h') or 0):+.4f} USD | 手續費:{float(okx.get('fees_24h_usd') or 0):.4f} USD\n"
                f"各幣種資產:{bal_brief}\n"
                f"24h成交({okx.get('fills_24h_count',0)}筆):{fill_brief} | {bill_brief} | {ord_brief}\n"
                f"大盤行情:{mkt_brief}\n"
                f"本地策略對照:淨值{ctx['equity_usdt']}U 今日{ctx['daily_pnl_pct']:+.2f}% 持倉:{pos_brief}"
            )
        else:
            prompt = (
                "你是唯讀量化風控覆盤助理(無下單權)。請嚴格使用【台灣繁體中文（正體中文）】（220字內、禁止任何簡體字）寫4點覆盤："
                "1.今日做了什麼 2.賺還是賠 3.現在資產 4.明日風險與建議。\n"
                f"日期:{ctx['date']} 模式:{ctx['execution_mode']} 淨值:{ctx['equity_usdt']}U "
                f"今日:{ctx['daily_pnl_usdt']:+.2f}U({ctx['daily_pnl_pct']:+.2f}%) 水位:{ctx['exposure_pct']}% 回撤:-{ctx['drawdown_pct']}%\n"
                f"持倉:{pos_brief}\n行情:{mkt_brief}\n"
                f"24h委託:{ctx['orders_24h_count']}筆 拒單:{ctx['rejected_24h_count']}筆 "
                f"Champion:{ctx['champion_model']} Challenger:{ctx['challenger_model'] or '無'}"
            )

        summary_md = ""
        engine_used = "rule_fallback"
        used_model = "deterministic-summary"
        used_node_id = ""
        used_node_label = ""

        if not force_fallback:
            # 優先透過全機櫃本地模型自動路由 (RTX 4070 / Jetson AGX Xavier) 生成自然語言覆盤
            async def _invoke_quant_ollama():
                nonlocal summary_md, engine_used, used_model, model_name, used_node_id, used_node_label
                lm = getattr(self, "local_models", None)
                if lm is not None:
                    sel = (model_override if model_override is not None else self.public_cfg.get("digest_model") or "").strip()
                    res_gen = await lm.generate_text(
                        prompt, selection=sel, num_predict=380, num_ctx=2048, temperature=0.3, timeout=90.0
                    )
                    text = (res_gen.get("text") or "").strip()
                    if len(text) >= 40:
                        summary_md = text
                        engine_used = "openclaw_ollama"
                        used_model = f"{res_gen['model']} ({res_gen['node_name']})"
                        used_node_id = str(res_gen.get("node_id") or "")
                        used_node_label = str(res_gen.get("node_name") or "")
                    return

                async with httpx.AsyncClient(timeout=90.0) as client:
                    # 確認模型清單，若指定模型不在則自動選第一個可用模型
                    tags_r = await client.get(f"http://{xavier_ip}:11435/api/tags", timeout=3.0)
                    if tags_r.status_code == 200:
                        avail = [m.get("name") for m in (tags_r.json().get("models") or []) if m.get("name")]
                        if avail and model_name not in avail:
                            model_name = avail[0]

                    gen_r = await client.post(
                        f"http://{xavier_ip}:11435/api/generate",
                        json={
                            "model": model_name,
                            "prompt": prompt,
                            "stream": False,
                            "options": {"temperature": 0.3, "num_predict": 300, "num_ctx": 1024},
                        },
                    )
                    if gen_r.status_code == 200:
                        text = (gen_r.json().get("response") or "").strip()
                        if len(text) >= 40:
                            summary_md = text
                            engine_used = "openclaw_ollama"
                            used_model = model_name

            try:
                if self.compute_queue:
                    async with self.compute_queue.acquire(
                        kind="quant_digest",
                        title="OKX 每日量化 AI 覆盤日報",
                        stage=f"使用 {model_name} 產出唯讀風控覆盤",
                        target_tab="quant",
                        progress_pct=40,
                    ) as cq_handle:
                        await _invoke_quant_ollama()
                        cq_handle.update(
                            progress_pct=95,
                            stage=f"日報撰寫完成 ({used_model})",
                            node_id=used_node_id or None,
                            node_label=used_node_label or None,
                        )
                else:
                    await _invoke_quant_ollama()
            except Exception as e:
                logger.info(f"[QuantDigest] Xavier Ollama 未回應 (可能夜間休眠中)，自動啟用保底覆盤模板: {e}")

        if not summary_md:
            summary_md = self._build_rule_fallback_digest(ctx)
        summary_md = to_traditional_tw(summary_md)

        now = time.time()
        date_str = ctx["date"]
        if okx:
            title = to_traditional_tw(
                f"🏦 {date_str} OKX 帳戶每日復盤 ({okx.get('verdict','持平')} {float(okx.get('daily_delta_usd') or 0):+.2f} USD / ${float(okx.get('total_eq_usd') or 0):.2f})"
            )
        else:
            title = to_traditional_tw(f"📝 {date_str} OKX 量化模擬覆盤日報 ({ctx['daily_pnl_pct']:+.2f}%)")
        pushed = 0

        if push_alert:
            preview = summary_md[:700] + ("\n...(詳見 Rack Master 儀表板)" if len(summary_md) > 700 else "")
            self._push_alert(title, f"引擎: {engine_used} ({used_model})\n\n{preview}")
            pushed = 1

        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute(
                """INSERT INTO quant_daily_digests (date_str, ts, engine, model_name, title, summary_md, metrics_json, pushed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (date_str, now, engine_used, used_model, title, summary_md, json.dumps(ctx, ensure_ascii=False), pushed),
            )
            digest_id = cur.lastrowid
            # 僅保留最近 30 篇覆盤日報
            conn.execute(
                "DELETE FROM quant_daily_digests WHERE id NOT IN (SELECT id FROM quant_daily_digests ORDER BY ts DESC LIMIT 30)"
            )

        return {
            "id": digest_id,
            "date_str": date_str,
            "ts": now,
            "engine": engine_used,
            "model_name": used_model,
            "title": title,
            "summary_md": summary_md,
            "metrics": ctx,
            "pushed": bool(pushed),
            "openclaw_url": self.public_cfg.get("openclaw_url", os.environ.get("RACKMASTER_OPENCLAW_URL", "http://127.0.0.1:18789")),
        }

    def list_daily_digests(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM quant_daily_digests ORDER BY ts DESC LIMIT ?",
                (max(1, min(30, int(limit))),),
            ).fetchall()
            out = []
            from core.zh_traditional import to_traditional_tw
            for r in rows:
                d = dict(r)
                d["title"] = to_traditional_tw(d.get("title", ""))
                d["summary_md"] = to_traditional_tw(d.get("summary_md", ""))
                d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
                d["pushed"] = bool(d.get("pushed"))
                out.append(d)
            return out

    def _execute_remote_xavier_trainer(self, dev: Dict[str, Any], local_trainer_dir: str, symbols_csv: str, lookback_bars: int) -> Dict[str, Any]:
        from core.ssh_security import create_hardened_ssh_client
        ssh = create_hardened_ssh_client(db=self.db)
        ssh.connect(dev["ip"], username=dev.get("ssh_user", "mark"), password=dev.get("ssh_pass", ""), timeout=10)
        try:
            remote_dir = "/tmp/rack-quant-trainer"
            ssh.exec_command(f"mkdir -p {remote_dir}")
            sftp = ssh.open_sftp()
            for fname in ("data_sync.py", "backtester.py", "trainer.py"):
                local_f = os.path.join(local_trainer_dir, fname)
                if os.path.exists(local_f):
                    sftp.put(local_f, f"{remote_dir}/{fname}")
            sftp.close()

            out_file = f"{remote_dir}/latest_model.json"
            cmd = f"cd {remote_dir} && python3 trainer.py --symbols '{symbols_csv}' --bars {int(lookback_bars)} --out {out_file}"
            _, stdout, stderr = ssh.exec_command(cmd, timeout=240)
            exit_code = stdout.channel.recv_exit_status()
            out_txt = stdout.read().decode("utf-8", errors="ignore")
            err_txt = stderr.read().decode("utf-8", errors="ignore")
            if exit_code != 0:
                raise RuntimeError(f"Xavier 訓練腳本回傳 {exit_code}: {err_txt or out_txt}")

            sftp = ssh.open_sftp()
            with sftp.file(out_file, "r") as f:
                payload = json.loads(f.read().decode("utf-8"))
            sftp.close()
            payload["logs"] = out_txt
            payload["trained_on"] = f"jetson_agx ({dev['ip']})"
            return payload
        finally:
            ssh.close()

    def _execute_local_trainer(self, trainer_dir: str, symbols_csv: str, lookback_bars: int) -> Dict[str, Any]:
        import sys
        import importlib.util
        trainer_path = os.path.join(trainer_dir, "trainer.py")
        if not os.path.exists(trainer_path):
            raise FileNotFoundError(f"找不到訓練腳本: {trainer_path}")
        if trainer_dir not in sys.path:
            sys.path.insert(0, trainer_dir)
        spec = importlib.util.spec_from_file_location("rack_quant_local_trainer", trainer_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore
        payload = mod.run_self_learning_pipeline(symbols=symbols_csv.split(","), lookback_bars=lookback_bars)
        payload["trained_on"] = "local_master"
        return payload

    # ------------------------------------------------------------------
    # Overview & Arena Analytics for Frontend
    # ------------------------------------------------------------------
    def _get_demo_stats(self) -> Dict[str, Any]:
        pf = self._get_portfolio_state("champion")
        started = float(self.public_cfg.get("demo_started_at") or time.time())
        days = round(max(0.0, (time.time() - started) / 86400.0), 2)
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(drawdown_pct), 0) AS mdd FROM quant_equity_ts WHERE role = 'champion'"
            ).fetchone()
            hist_mdd = float(row["mdd"] or 0.0) if row else 0.0
        return {
            "demo_running_days": days,
            "closed_trades": pf["closed_trades"],
            "max_drawdown_pct": round(max(hist_mdd, pf["drawdown_pct"]), 2),
        }

    def _compute_arena_comparison(self) -> Dict[str, Any]:
        champ_m = self.get_model_by_role("champion")
        chall_m = self.get_model_by_role("challenger")
        champ_pf = self._get_portfolio_state("champion")
        chall_pf = self._get_portfolio_state("challenger") if chall_m else None

        if not chall_m or not chall_pf:
            return {
                "has_challenger": False,
                "champion": champ_m,
                "challenger": None,
                "promotion_ready": False,
                "promotion_note": "尚未有候選模型在影子考場運行，可點擊『觸發 Xavier 自我學習』產生新挑戰者。",
            }

        shadow_hours = round(max(0.0, (time.time() - float(chall_m.get("shadow_started_at") or time.time())) / 3600.0), 1)
        bt = chall_m.get("backtest_metrics") or {}
        oos_ok = float(bt.get("oos_return_pct", 0.0)) > 0 and float(bt.get("oos_max_dd_pct", 99.0)) <= 8.0
        shadow_outperforms = (
            chall_pf["total_return_pct"] >= champ_pf["total_return_pct"]
            and chall_pf["drawdown_pct"] <= max(champ_pf["drawdown_pct"], 5.0)
        )
        enough_shadow = shadow_hours >= 24.0 or chall_pf["closed_trades"] >= 5
        ready = bool(oos_ok and shadow_outperforms and enough_shadow)

        if ready:
            note = "挑戰者已通過樣本外回測與影子平行考驗，等待管理員確認晉升！"
        elif not oos_ok:
            note = "樣本外回測績效尚未優於安全標準，建議繼續觀察或重新訓練。"
        else:
            note = f"影子平行考核中（已運行 {shadow_hours} 小時 · 成交 {chall_pf['closed_trades']} 筆），達標後將開放一鍵晉升。"

        return {
            "has_challenger": True,
            "champion": champ_m,
            "champion_live": champ_pf,
            "challenger": chall_m,
            "challenger_shadow": chall_pf,
            "shadow_hours": shadow_hours,
            "promotion_ready": ready,
            "promotion_note": note,
        }

    def compute_institutional_metrics(self, role: str = "champion") -> Dict[str, Any]:
        """計算專業機構級量化指標 (Sharpe / Sortino / Profit Factor / Calmar / 最大連虧 / 總手續費)"""
        with self.db._lock, self.db._connect() as conn:
            eq_rows = conn.execute(
                "SELECT ts, equity_usdt, drawdown_pct FROM quant_equity_ts WHERE role = ? ORDER BY ts ASC",
                (role,),
            ).fetchall()
            ord_rows = conn.execute(
                "SELECT side, status, pnl_usdt, fee_usdt FROM quant_orders WHERE role = ? AND status = 'filled' ORDER BY ts ASC",
                (role,),
            ).fetchall()

        equities = [float(r["equity_usdt"] or 0.0) for r in eq_rows if float(r["equity_usdt"] or 0.0) > 0]
        returns = []
        for i in range(1, len(equities)):
            if equities[i - 1] > 0:
                returns.append((equities[i] - equities[i - 1]) / equities[i - 1])

        sharpe = 0.0
        sortino = 0.0
        if len(returns) >= 2:
            mean_r = sum(returns) / len(returns)
            var_r = sum((x - mean_r) ** 2 for x in returns) / max(1, len(returns) - 1)
            std_r = math.sqrt(var_r)
            down = [min(0.0, x) for x in returns]
            down_var = sum(x * x for x in down) / max(1, len(down))
            down_std = math.sqrt(down_var)
            ann_factor = math.sqrt(96 * 365)  # 15m bar 年化因子
            if std_r > 1e-9:
                sharpe = round((mean_r / std_r) * ann_factor, 2)
            if down_std > 1e-9:
                sortino = round((mean_r / down_std) * ann_factor, 2)

        closed_pnls = [float(r["pnl_usdt"] or 0.0) for r in ord_rows if r["side"] == "sell"]
        total_fees = round(sum(float(r["fee_usdt"] or 0.0) for r in ord_rows), 4)
        wins = [p for p in closed_pnls if p > 0]
        losses = [p for p in closed_pnls if p < 0]
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 1e-9 else (round(gross_profit, 2) if gross_profit > 0 else 0.0)
        win_rate_pct = round((len(wins) / len(closed_pnls)) * 100.0, 1) if closed_pnls else 0.0
        avg_pnl = round(sum(closed_pnls) / len(closed_pnls), 2) if closed_pnls else 0.0

        max_consec_losses = 0
        cur_losses = 0
        for p in closed_pnls:
            if p < 0:
                cur_losses += 1
                max_consec_losses = max(max_consec_losses, cur_losses)
            else:
                cur_losses = 0

        max_dd = max([float(r["drawdown_pct"] or 0.0) for r in eq_rows] or [0.0])
        total_ret_pct = ((equities[-1] - equities[0]) / equities[0] * 100.0) if len(equities) >= 2 and equities[0] > 0 else 0.0
        calmar = round(total_ret_pct / max_dd, 2) if max_dd > 0.05 else 0.0

        return {
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "profit_factor": profit_factor,
            "calmar_ratio": calmar,
            "win_rate_pct": win_rate_pct,
            "closed_trades": len(closed_pnls),
            "avg_trade_pnl_usdt": avg_pnl,
            "max_consecutive_losses": max_consec_losses,
            "total_fees_usdt": total_fees,
        }

    def export_orders_csv(self) -> str:
        """匯出所有模擬委託與成交紀錄為 UTF-8-SIG CSV 對帳單"""
        import csv
        import io
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM quant_orders ORDER BY ts DESC LIMIT 500").fetchall()

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "order_id", "timestamp", "role", "mode", "inst_id", "side",
            "qty", "price", "notional_usdt", "fee_usdt", "stop_loss",
            "status", "realized_pnl_usdt", "reason",
        ])
        for r in rows:
            ts_iso = datetime.datetime.fromtimestamp(float(r["ts"] or 0)).strftime("%Y-%m-%d %H:%M:%S")
            writer.writerow([
                r["id"], ts_iso, r["role"], r["mode"], r["inst_id"], r["side"],
                r["qty"], r["price"], r["notional_usdt"], r["fee_usdt"], r["stop_loss_px"],
                r["status"], r["pnl_usdt"], r["reason"],
            ])
        return "\ufeff" + buf.getvalue()

    async def run_historical_backtest(
        self,
        inst_id: str = "BTC-USDT",
        days: int = 90,
        stop_loss_pct: float = 0.03,
        take_profit_pct: float = 0.07,
        position_pct: float = 0.35,
        initial_capital: float = 10000.0,
        mock_candles: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """90 天歷史 K 線策略回測沙盒（含 0.1% 手續費 + 5bps 滑點 + Buy&Hold 基準對比）"""
        import math

        sym = str(inst_id or "BTC-USDT").upper().strip()
        fw_cfg = getattr(self.firewall, "config", None) or {}
        allowed = set(fw_cfg.get("symbols") or ["BTC-USDT", "ETH-USDT", "SOL-USDT"])
        if sym not in allowed:
            sym = "BTC-USDT"

        days = max(14, min(180, int(days)))
        sl_pct = max(0.005, min(0.15, float(stop_loss_pct)))
        tp_pct = max(0.01, min(0.40, float(take_profit_pct)))
        pos_pct = max(0.05, min(0.60, float(position_pct)))
        cap0 = max(100.0, float(initial_capital))

        candles: List[Dict[str, Any]] = []
        data_source = "okx_live_4h"
        if mock_candles:
            candles = list(mock_candles)
            data_source = "mock"
        else:
            try:
                bar_limit = min(300, max(60, days * 6))
                candles = await self.okx.get_candles(sym, bar="4H", limit=bar_limit)
            except Exception as e:
                logger.info(f"[Backtest] OKX 歷史 K 線抓取失敗，改用離線基準序列: {e}")
                candles = []

        if len(candles) < 30:
            # 離線或 API 限流時產出確定性基準模擬序列
            data_source = "offline_synthetic"
            base_px = 65000.0 if sym.startswith("BTC") else (3200.0 if sym.startswith("ETH") else 150.0)
            now_ts = time.time()
            n_bars = min(240, max(60, days * 4))
            candles = []
            px = base_px
            for i in range(n_bars):
                drift = 0.0012 * math.sin(i / 11.0) + 0.0005 * math.cos(i / 4.5) + 0.00025
                px = max(1.0, px * (1.0 + drift))
                candles.append({
                    "ts": now_ts - (n_bars - i) * 14400,
                    "open": px * 0.998,
                    "high": px * 1.006,
                    "low": px * 0.994,
                    "close": px,
                    "vol": 100.0,
                })

        closes = [float(c["close"]) for c in candles]
        times = [float(c.get("ts") or 0) for c in candles]
        fee_rate = 0.001  # 0.10% taker
        slip = 0.0005     # 5 bps slippage

        # 預計算 EMA12 / EMA26 / RSI14
        ema12, ema26 = [closes[0]], [closes[0]]
        a12, a26 = 2.0 / 13.0, 2.0 / 27.0
        for px in closes[1:]:
            ema12.append(px * a12 + ema12[-1] * (1.0 - a12))
            ema26.append(px * a26 + ema26[-1] * (1.0 - a26))

        rsi = [50.0] * len(closes)
        gains, losses = [], []
        for i in range(1, len(closes)):
            d = closes[i] - closes[i - 1]
            gains.append(max(0.0, d))
            losses.append(max(0.0, -d))
            if i >= 14:
                ag = sum(gains[-14:]) / 14.0
                al = sum(losses[-14:]) / 14.0
                rsi[i] = 100.0 if al == 0 else (100.0 - 100.0 / (1.0 + ag / al))

        cash = cap0
        qty = 0.0
        entry_px = 0.0
        wins = 0
        closed_trades = 0
        peak_eq = cap0
        max_dd = 0.0
        eq_series: List[float] = []
        bm_series: List[float] = []
        bar_returns: List[float] = []
        prev_eq = cap0
        p0 = closes[26] if len(closes) > 26 else closes[0]

        for i in range(26, len(closes)):
            px = closes[i]
            hi = float(candles[i].get("high", px))
            lo = float(candles[i].get("low", px))

            # 檢查持倉硬止損 / 止盈 / 轉空訊號
            if qty > 0:
                exit_px = None
                if lo <= entry_px * (1.0 - sl_pct):
                    exit_px = entry_px * (1.0 - sl_pct) * (1.0 - slip)
                elif hi >= entry_px * (1.0 + tp_pct):
                    exit_px = entry_px * (1.0 + tp_pct) * (1.0 - slip)
                elif ema12[i] < ema26[i] and rsi[i] < 45.0:
                    exit_px = px * (1.0 - slip)

                if exit_px is not None:
                    proceeds = qty * exit_px * (1.0 - fee_rate)
                    pnl = proceeds - (qty * entry_px)
                    cash += proceeds
                    closed_trades += 1
                    if pnl > 0:
                        wins += 1
                    qty = 0.0
                    entry_px = 0.0
            else:
                # 順勢多頭或超賣反彈進場
                if (ema12[i] > ema26[i] and 35.0 <= rsi[i] <= 68.0) or (rsi[i] < 30.0 and closes[i] > closes[i - 1]):
                    alloc = cash * pos_pct
                    if alloc >= 20.0:
                        buy_px = px * (1.0 + slip)
                        net = alloc * (1.0 - fee_rate)
                        qty = net / buy_px
                        entry_px = buy_px
                        cash -= alloc

            cur_eq = cash + qty * px
            if cur_eq > peak_eq:
                peak_eq = cur_eq
            dd = ((peak_eq - cur_eq) / peak_eq) * 100.0 if peak_eq > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
            if prev_eq > 0:
                bar_returns.append((cur_eq - prev_eq) / prev_eq)
            prev_eq = cur_eq
            eq_series.append(round(cur_eq, 2))
            bm_series.append(round(cap0 * (px / p0), 2))

        final_eq = eq_series[-1] if eq_series else cap0
        final_bm = bm_series[-1] if bm_series else cap0
        tot_ret = round(((final_eq - cap0) / cap0) * 100.0, 2)
        bm_ret = round(((final_bm - cap0) / cap0) * 100.0, 2)
        win_rate = round((wins / closed_trades) * 100.0, 1) if closed_trades > 0 else 0.0

        sharpe = 0.0
        if len(bar_returns) >= 5:
            mean_r = sum(bar_returns) / len(bar_returns)
            var_r = sum((r - mean_r) ** 2 for r in bar_returns) / max(1, len(bar_returns) - 1)
            std_r = math.sqrt(var_r)
            if std_r > 1e-9:
                sharpe = round((mean_r / std_r) * math.sqrt(365 * 6), 2)

        # 下採樣至最多 60 點供前端繪圖
        step = max(1, len(eq_series) // 60)
        sampled_eq = eq_series[::step]
        sampled_bm = bm_series[::step]
        if eq_series and sampled_eq[-1] != eq_series[-1]:
            sampled_eq.append(eq_series[-1])
            sampled_bm.append(bm_series[-1])

        return {
            "inst_id": sym,
            "days": days,
            "data_source": data_source,
            "candles_used": len(candles),
            "initial_capital": cap0,
            "final_equity_usdt": round(final_eq, 2),
            "total_return_pct": tot_ret,
            "benchmark_return_pct": bm_ret,
            "alpha_pct": round(tot_ret - bm_ret, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "sharpe_ratio": sharpe,
            "win_rate_pct": win_rate,
            "trades_count": closed_trades,
            "equity_curve": sampled_eq,
            "benchmark_curve": sampled_bm,
        }

    def get_overview(self) -> Dict[str, Any]:
        champ_pf = self._get_portfolio_state("champion")
        demo_stats = self._get_demo_stats()
        live_elig = self.firewall.check_live_unlock_eligibility(demo_stats, self.last_api_audit)

        with self.db._lock, self.db._connect() as conn:
            orders = [
                dict(r)
                for r in conn.execute("SELECT * FROM quant_orders ORDER BY ts DESC LIMIT 40").fetchall()
            ]
            eq_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT ts, role, equity_usdt, drawdown_pct, regime FROM quant_equity_ts WHERE role = 'champion' ORDER BY ts DESC LIMIT 120"
                ).fetchall()
            ]
            risk_events = [
                dict(r)
                for r in conn.execute("SELECT * FROM quant_risk_events ORDER BY ts DESC LIMIT 25").fetchall()
            ]

        eq_rows.reverse()
        day_start = float(self.public_cfg.get("champion_day_start_equity", champ_pf["equity_usdt"]) or 1.0)
        daily_pnl_usdt = round(champ_pf["equity_usdt"] - day_start, 2)
        daily_pnl_pct = round((daily_pnl_usdt / day_start) * 100.0, 2) if day_start > 0 else 0.0

        return {
            "enabled": bool(self.public_cfg.get("enabled", True)),
            "auto_trade": bool(self.public_cfg.get("auto_trade", True)),
            "execution_mode": self.public_cfg.get("execution_mode", "paper"),
            "has_okx_credentials": bool(self.secrets_cfg.get("api_key") and self.secrets_cfg.get("secret_key")),
            "api_credentials_masked": {
                "api_key": "********" if self.secrets_cfg.get("api_key") else "",
                "secret_key": "********" if self.secrets_cfg.get("secret_key") else "",
                "passphrase": "********" if self.secrets_cfg.get("passphrase") else "",
            },
            "proxy_configured": bool(self.secrets_cfg.get("proxy_url") or os.environ.get(OKX_PROXY_ENV_KEY)),
            "proxy_masked": mask_proxy_url(self.secrets_cfg.get("proxy_url") or os.environ.get(OKX_PROXY_ENV_KEY, "")),
            "proxy_source": "vault" if self.secrets_cfg.get("proxy_url") else ("env" if os.environ.get(OKX_PROXY_ENV_KEY) else "direct"),
            "last_api_audit": self.last_api_audit,
            "okx_account": self.okx_account_cache,
            "okx_sync_error": self.okx_sync_error,
            "last_tick_ts": self.last_tick_ts,
            "last_error": self.last_error,
            "portfolio": {
                **champ_pf,
                "daily_pnl_usdt": daily_pnl_usdt,
                "daily_pnl_pct": daily_pnl_pct,
                "positions_list": list(champ_pf["positions"].values()),
            },
            "markets": list(self.market_cache.values()),
            "signals": list(self.signal_cache.values()),
            "risk": self.firewall.get_status(),
            "institutional_metrics": self.compute_institutional_metrics("champion"),
            "demo_stats": demo_stats,
            "live_unlock": live_elig,
            "arena": self._compute_arena_comparison(),
            "models": self.list_models(),
            "training": self.training_status,
            "schedules": {
                "weekly_train_enabled": bool(self.public_cfg.get("weekly_train_enabled", True)),
                "weekly_train_weekday": int(self.public_cfg.get("weekly_train_weekday", 6)),
                "weekly_train_time": str(self.public_cfg.get("weekly_train_time", "03:00")),
                "weekly_train_bars": int(self.public_cfg.get("weekly_train_bars", 400)),
                "auto_wake_xavier": bool(self.public_cfg.get("auto_wake_xavier", True)),
                "auto_sleep_xavier_after": bool(self.public_cfg.get("auto_sleep_xavier_after", True)),
                "last_scheduled_train_date": str(self.public_cfg.get("last_scheduled_train_date", "")),
                "daily_digest_enabled": bool(self.public_cfg.get("daily_digest_enabled", True)),
                "daily_digest_time": str(self.public_cfg.get("daily_digest_time", "21:30")),
                "digest_model": str(self.public_cfg.get("digest_model", "qwen2.5:1.5b")),
                "openclaw_url": str(self.public_cfg.get("openclaw_url", os.environ.get("RACKMASTER_OPENCLAW_URL", "http://127.0.0.1:18789"))),
                "last_scheduled_digest_date": str(self.public_cfg.get("last_scheduled_digest_date", "")),
            },
            "digests": self.list_daily_digests(8),
            "equity_curve": eq_rows,
            "orders": orders,
            "risk_events": risk_events,
        }

    def get_arbitrage_and_grid_overview(self, capital_usdt: float = 0.0) -> Dict[str, Any]:
        """計算 OKX 期現資金費率套利（Delta-Neutral）與動態區間網格建議參數（純即時運算，零額外 API 負載）"""
        pf = self._get_portfolio_state("champion")
        eff_cap = float(capital_usdt or 0.0)
        if eff_cap <= 0:
            eff_cap = float(pf.get("equity_usdt") or 100.0)
        eff_cap = max(10.0, eff_cap)

        roundtrip_fee_rate = 0.0020  # 現貨 0.10% + 永續 0.05% 雙邊估算 ≈ 0.20%
        items: List[Dict[str, Any]] = []

        symbols = list(self.public_cfg.get("symbols") or ["BTC-USDT", "ETH-USDT", "SOL-USDT"])
        for sym in symbols:
            mkt = self.market_cache.get(sym) or {}
            candles = self.candles_cache.get(sym) or []
            last_px = float(mkt.get("last") or (candles[-1]["close"] if candles else 0.0) or 0.0)
            fr = float(mkt.get("funding_rate") or 0.0)
            daily_rate = fr * 3.0  # 每 8 小時結算一次，每日 3 次
            apr_pct = round(daily_rate * 365.0 * 100.0, 2)
            est_daily_usdt = round(eff_cap * daily_rate, 4)
            est_monthly_usdt = round(est_daily_usdt * 30.0, 2)
            breakeven_days = round(roundtrip_fee_rate / daily_rate, 1) if daily_rate > 1e-7 else None

            if apr_pct >= 10.0 and breakeven_days is not None and breakeven_days <= 10.0:
                arb_verdict = "適合建倉"
            elif apr_pct > 0:
                arb_verdict = "觀望（費率偏低）"
            else:
                arb_verdict = "禁止建倉（負費率）"

            # 動態區間網格：依近期 K 線高低點估算合理震盪區間與每格淨利
            lows = [float(c.get("low") or last_px) for c in candles[-96:] if c.get("low")] if candles else []
            highs = [float(c.get("high") or last_px) for c in candles[-96:] if c.get("high")] if candles else []
            if lows and highs and last_px > 0:
                hi_24 = max(highs)
                lo_24 = min(lows)
                span_pct = max(0.025, min(0.18, ((hi_24 - lo_24) / last_px) * 1.25))
            else:
                span_pct = 0.06

            lower_px = round(last_px * (1.0 - span_pct / 2.0), 4) if last_px > 0 else 0.0
            upper_px = round(last_px * (1.0 + span_pct / 2.0), 4) if last_px > 0 else 0.0
            grid_count = max(6, min(20, int(round((span_pct * 100.0) / 0.65))))
            gross_step_pct = (span_pct * 100.0) / grid_count
            net_grid_profit_pct = round(max(0.0, gross_step_pct - 0.16), 2)  # 扣除 Maker/Taker 雙邊手續費
            min_grid_capital_usdt = round(grid_count * 6.0, 1)

            items.append({
                "symbol": sym,
                "last_price": round(last_px, 4),
                "change_24h_pct": round(float(mkt.get("change_24h_pct") or 0.0), 2),
                "funding_rate_8h_pct": round(fr * 100.0, 4),
                "funding_apr_pct": apr_pct,
                "est_daily_usdt": est_daily_usdt,
                "est_monthly_usdt": est_monthly_usdt,
                "breakeven_days": breakeven_days,
                "arb_verdict": arb_verdict,
                "grid": {
                    "lower_price": lower_px,
                    "upper_price": upper_px,
                    "range_pct": round(span_pct * 100.0, 2),
                    "grid_count": grid_count,
                    "net_profit_per_grid_pct": net_grid_profit_pct,
                    "min_capital_usdt": min_grid_capital_usdt,
                },
            })

        best = max(items, key=lambda x: x["funding_apr_pct"]) if items else None
        return {
            "capital_usdt": round(eff_cap, 2),
            "updated_at": int(self.last_tick_ts or time.time()),
            "best_symbol": best["symbol"] if best else "",
            "best_apr_pct": best["funding_apr_pct"] if best else 0.0,
            "items": items,
        }
