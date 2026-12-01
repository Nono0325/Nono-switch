# ==============================================================================
#  Rack Quant v1.0 - 獨立硬編碼風控防火牆 (Hard-Coded Risk Firewall)
#  設計鐵律：
#    - 所有策略與 AI 模型無權直接呼叫下單 API，只能送出 OrderIntent
#    - 本模組為純確定性規則引擎，強制把關倉位上限、強制止損、日虧熔斷、
#      最大回撤鎖死、幣種白名單、異常滑價插針與頻率防抖
#    - 即使外部設定試圖調高風險上限，仍受硬編碼天花板 (SAFETY_CEILINGS) 鉗制
# ==============================================================================

import time
import logging
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, List, Optional, Set

from services.okx_client import OKXClient

logger = logging.getLogger("RackQuant.RiskFirewall")

DEFAULT_SYMBOL_WHITELIST = ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
ALLOWED_SPOT_UNIVERSE = {
    "BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT", "ADA-USDT", "AVAX-USDT", "LINK-USDT"
}

# 硬編碼安全天花板（任何設定檔或網頁 API 都無法突破以下紅線）
SAFETY_CEILINGS = {
    "max_single_order_pct": 0.15,      # 單筆最多不可超過總資金 15% (預設 5%)
    "max_symbol_exposure_pct": 0.35,   # 單一幣種總倉位最多 35% (預設 20%)
    "max_total_exposure_pct": 0.80,    # 全帳戶最高持倉水位 80% (預設 60%，保留 40% USDT)
    "max_risk_per_trade_pct": 0.02,    # 單筆最大止損虧損 <= 總淨值 2% (預設 1%)
    "max_daily_loss_pct": 0.05,        # 單日熔斷線最寬 5% (預設 3%)
    "max_drawdown_pct": 0.15,          # 歷史最大回撤鎖死最寬 15% (預設 8%)
    "min_stop_loss_pct": 0.005,        # 止損不可小於 0.5%
    "max_stop_loss_pct": 0.08,         # 止損不可大於 8% (預設 2.5%)
    "max_spread_bps": 50.0,            # 盤口價差超過 50 bps 拒單 (預設 35 bps)
    "max_orders_per_minute": 10,       # 每分鐘最多 10 筆 (預設 6 筆)
    "max_orders_per_day": 60,          # 每日最多 60 筆 (預設 40 筆)
}

DEFAULT_RISK_CONFIG = {
    "symbols": list(DEFAULT_SYMBOL_WHITELIST),
    "max_single_order_pct": 0.05,      # 單筆最高 5%
    "max_symbol_exposure_pct": 0.20,   # 單幣最高 20%
    "max_total_exposure_pct": 0.60,    # 全倉最高 60% (保留 40% 現金)
    "max_risk_per_trade_pct": 0.01,    # 單筆止損風險 <= 1%
    "max_daily_loss_pct": 0.03,        # 單日虧損 -3% 熔斷
    "max_drawdown_pct": 0.08,          # 總回撤 -8% 熔斷鎖死
    "default_stop_loss_pct": 0.025,    # 強制止損 2.5%
    "default_take_profit_pct": 0.05,   # 預設止盈 5.0% (2:1 盈虧比)
    "max_spread_bps": 35.0,            # 最大允許價差 0.35%
    "max_flash_move_pct": 0.06,        # 單根 15m K 線波動 > 6% 拒絕追買
    "max_orders_per_minute": 6,
    "max_orders_per_day": 40,
    "min_order_notional_usdt": 15.0,   # 避免碎片粉塵單
}

# 未來實盤解鎖強制門檻
LIVE_UNLOCK_REQUIREMENTS = {
    "min_demo_days": 14.0,
    "min_demo_trades": 30,
    "max_allowed_demo_dd_pct": 8.0,
}


@dataclass
class OrderIntent:
    cl_ord_id: str
    inst_id: str
    side: str                       # "buy" | "sell"
    requested_notional_usdt: float  # 買入時為目標 USDT，賣出時為目標估算金額或依 qty
    qty: float = 0.0                # 賣出時指定數量
    stop_loss_pct: float = 0.025
    take_profit_pct: float = 0.05
    reason: str = ""
    role: str = "champion"          # "champion" | "challenger"
    model_id: str = ""
    is_risk_reducing: bool = False  # 止損 / 止盈 / 緊急平倉賣單標記


@dataclass
class RiskDecision:
    approved: bool
    reasons: List[str] = field(default_factory=list)
    checks: List[Dict[str, Any]] = field(default_factory=list)
    adjusted_notional_usdt: float = 0.0
    adjusted_qty: float = 0.0
    stop_loss_px: float = 0.0
    take_profit_px: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def sanitize_risk_config(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """鉗制使用者傳入的風控設定，確保絕對無法突破硬編碼安全紅線"""
    cfg = dict(DEFAULT_RISK_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    if isinstance(raw.get("symbols"), list) and raw["symbols"]:
        clean_syms = [str(s).upper().strip() for s in raw["symbols"] if str(s).upper().strip() in ALLOWED_SPOT_UNIVERSE]
        if clean_syms:
            cfg["symbols"] = clean_syms

    float_keys = [
        ("max_single_order_pct", 0.01, SAFETY_CEILINGS["max_single_order_pct"]),
        ("max_symbol_exposure_pct", 0.02, SAFETY_CEILINGS["max_symbol_exposure_pct"]),
        ("max_total_exposure_pct", 0.05, SAFETY_CEILINGS["max_total_exposure_pct"]),
        ("max_risk_per_trade_pct", 0.002, SAFETY_CEILINGS["max_risk_per_trade_pct"]),
        ("max_daily_loss_pct", 0.005, SAFETY_CEILINGS["max_daily_loss_pct"]),
        ("max_drawdown_pct", 0.02, SAFETY_CEILINGS["max_drawdown_pct"]),
        ("default_stop_loss_pct", SAFETY_CEILINGS["min_stop_loss_pct"], SAFETY_CEILINGS["max_stop_loss_pct"]),
        ("default_take_profit_pct", 0.01, 0.25),
        ("max_spread_bps", 5.0, SAFETY_CEILINGS["max_spread_bps"]),
        ("max_flash_move_pct", 0.02, 0.12),
        ("min_order_notional_usdt", 5.0, 500.0),
    ]
    for key, lo, hi in float_keys:
        if key in raw:
            try:
                val = float(raw[key])
                cfg[key] = max(lo, min(hi, val))
            except Exception:
                pass

    for key, lo, hi in [
        ("max_orders_per_minute", 1, SAFETY_CEILINGS["max_orders_per_minute"]),
        ("max_orders_per_day", 2, SAFETY_CEILINGS["max_orders_per_day"]),
    ]:
        if key in raw:
            try:
                cfg[key] = max(lo, min(hi, int(raw[key])))
            except Exception:
                pass

    return cfg


class QuantRiskFirewall:
    """獨立硬編碼風控防火牆：負責審核每一筆下單意圖、管理熔斷器與急停鎖定"""

    def __init__(self, risk_config: Optional[Dict[str, Any]] = None):
        self.config = sanitize_risk_config(risk_config)
        self.kill_switch_active: bool = False
        self.kill_switch_reason: str = ""
        self.daily_breaker_tripped: bool = False
        self.drawdown_breaker_tripped: bool = False
        self.breaker_reason: str = ""
        self._seen_cl_ord_ids: Set[str] = set()
        self._recent_order_ts: List[float] = []

    def update_config(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        self.config = sanitize_risk_config(raw)
        return dict(self.config)

    def trigger_kill_switch(self, reason: str = "管理員手動觸發緊急急停"):
        self.kill_switch_active = True
        self.kill_switch_reason = reason
        logger.critical(f"[RiskFirewall] 🛑 EMERGENCY KILL-SWITCH ACTIVATED: {reason}")

    def reset_kill_switch_and_breakers(self):
        self.kill_switch_active = False
        self.kill_switch_reason = ""
        self.daily_breaker_tripped = False
        self.drawdown_breaker_tripped = False
        self.breaker_reason = ""
        logger.warning("[RiskFirewall] 管理員已手動重置急停與熔斷器狀態")

    def evaluate_circuit_breakers(
        self,
        current_equity: float,
        peak_equity: float,
        day_start_equity: float,
    ) -> Dict[str, Any]:
        """計算當日盈虧與歷史最大回撤，超標立即觸發不可繞過熔斷器"""
        daily_pnl_pct = ((current_equity - day_start_equity) / day_start_equity) if day_start_equity > 0 else 0.0
        drawdown_pct = ((peak_equity - current_equity) / peak_equity) if peak_equity > 0 else 0.0
        newly_tripped = []

        if daily_pnl_pct <= -self.config["max_daily_loss_pct"] and not self.daily_breaker_tripped:
            self.daily_breaker_tripped = True
            msg = f"單日虧損達 {daily_pnl_pct * 100:.2f}%，觸及日內熔斷紅線 (-{self.config['max_daily_loss_pct'] * 100:.1f}%)，禁止開新倉！"
            self.breaker_reason = msg
            newly_tripped.append(("daily_loss_breaker", msg))
            logger.critical(f"[RiskFirewall] {msg}")

        if drawdown_pct >= self.config["max_drawdown_pct"] and not self.drawdown_breaker_tripped:
            self.drawdown_breaker_tripped = True
            msg = f"總淨值回撤達 -{drawdown_pct * 100:.2f}%，觸及最大回撤鎖死線 (-{self.config['max_drawdown_pct'] * 100:.1f}%)，交易引擎全面暫停！"
            self.breaker_reason = msg
            newly_tripped.append(("max_drawdown_breaker", msg))
            logger.critical(f"[RiskFirewall] {msg}")

        return {
            "daily_pnl_pct": round(daily_pnl_pct * 100.0, 2),
            "drawdown_pct": round(drawdown_pct * 100.0, 2),
            "daily_breaker_tripped": self.daily_breaker_tripped,
            "drawdown_breaker_tripped": self.drawdown_breaker_tripped,
            "kill_switch_active": self.kill_switch_active,
            "newly_tripped": newly_tripped,
        }

    def check_live_unlock_eligibility(self, demo_stats: Dict[str, Any], api_audit: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """檢查是否同時滿足 5 項實盤解鎖安全門檻"""
        env_ok = OKXClient.is_live_physically_unlocked()
        days_ok = float(demo_stats.get("demo_running_days", 0.0)) >= LIVE_UNLOCK_REQUIREMENTS["min_demo_days"]
        trades_ok = int(demo_stats.get("closed_trades", 0)) >= LIVE_UNLOCK_REQUIREMENTS["min_demo_trades"]
        dd_ok = float(demo_stats.get("max_drawdown_pct", 0.0)) < LIVE_UNLOCK_REQUIREMENTS["max_allowed_demo_dd_pct"]
        api_ok = bool(api_audit and api_audit.get("safe") and not api_audit.get("has_withdraw"))

        checks = [
            {"id": "env_lock", "label": "系統實體環境變數授權旗標", "passed": env_ok},
            {"id": "demo_days", "label": f"模擬盤連續運行 ≥ {int(LIVE_UNLOCK_REQUIREMENTS['min_demo_days'])} 天", "passed": days_ok},
            {"id": "demo_trades", "label": f"模擬盤累積成交 ≥ {LIVE_UNLOCK_REQUIREMENTS['min_demo_trades']} 筆", "passed": trades_ok},
            {"id": "demo_dd", "label": f"模擬最大回撤 < {LIVE_UNLOCK_REQUIREMENTS['max_allowed_demo_dd_pct']}%", "passed": dd_ok},
            {"id": "api_audit", "label": "OKX API Key 無提幣權限安檢", "passed": api_ok},
        ]
        return {
            "eligible": all(c["passed"] for c in checks),
            "checks": checks,
        }

    def validate_order_intent(
        self,
        intent: OrderIntent,
        execution_mode: str,
        portfolio: Dict[str, Any],
        market: Dict[str, Any],
        demo_stats: Optional[Dict[str, Any]] = None,
        api_audit: Optional[Dict[str, Any]] = None,
    ) -> RiskDecision:
        """逐層執行硬風控審核，任何一項紅線不通過即拒單"""
        checks: List[Dict[str, Any]] = []
        reasons: List[str] = []
        now = time.time()

        def record(name: str, ok: bool, detail: str):
            checks.append({"rule": name, "passed": ok, "detail": detail})
            if not ok:
                reasons.append(f"[{name}] {detail}")

        side = (intent.side or "").lower()
        inst_id = (intent.inst_id or "").upper().strip()

        # 1. 環境物理鎖檢查 (Live mode 雙重驗證)
        if execution_mode == "live":
            elig = self.check_live_unlock_eligibility(demo_stats or {}, api_audit)
            record("live_unlock_gate", elig["eligible"], "實盤物理鎖檢查通過" if elig["eligible"] else "實盤未達解鎖安全門檻，強制拒單")
        else:
            record("simulation_isolation", True, f"安全隔離模式 ({execution_mode})")

        # 2. 緊急急停檢查 (非緊急減倉單一律阻斷)
        if self.kill_switch_active and not intent.is_risk_reducing:
            record("kill_switch", False, f"緊急急停已啟動: {self.kill_switch_reason}")
        else:
            record("kill_switch", True, "急停開關正常")

        # 3. 熔斷器檢查 (僅阻斷開新多單，不阻斷止損/平倉減風險賣單)
        if side == "buy":
            if self.drawdown_breaker_tripped:
                record("drawdown_breaker", False, self.breaker_reason or "總淨值回撤熔斷已觸發")
            elif self.daily_breaker_tripped:
                record("daily_loss_breaker", False, self.breaker_reason or "日內虧損熔斷已觸發")
            else:
                record("circuit_breakers", True, "日虧與總回撤均在安全區間")
        else:
            record("circuit_breakers", True, "平倉/減風險賣單允許放行")

        # 4. 幣種白名單與現貨約束
        in_whitelist = inst_id in self.config["symbols"] and inst_id in ALLOWED_SPOT_UNIVERSE
        record("spot_whitelist", in_whitelist, f"{inst_id} 位於現貨白名單" if in_whitelist else f"{inst_id} 不在允許現貨白名單內")

        # 5. Idempotency 防重複下單 + 頻率限制 (只針對真實或主策略 champion，不互相卡影子帳本)
        if intent.cl_ord_id in self._seen_cl_ord_ids:
            record("idempotency", False, f"偵測到重複委託編號 {intent.cl_ord_id}")
        else:
            record("idempotency", True, "唯一委託編號")

        # 清理 24 小時前紀錄
        self._recent_order_ts = [t for t in self._recent_order_ts if now - t < 86400.0]
        if intent.role == "champion" and not intent.is_risk_reducing:
            cnt_1m = sum(1 for t in self._recent_order_ts if now - t < 60.0)
            cnt_1d = len(self._recent_order_ts)
            rate_ok = (cnt_1m < self.config["max_orders_per_minute"]) and (cnt_1d < self.config["max_orders_per_day"])
            record("rate_limit", rate_ok, f"近1分 {cnt_1m}/{self.config['max_orders_per_minute']} 筆, 當日 {cnt_1d}/{self.config['max_orders_per_day']} 筆")

        # 6. 行情新鮮度與異常插針/價差檢查
        last_px = float(market.get("last") or 0.0)
        spread_bps = float(market.get("spread_bps") or 0.0)
        market_age = now - float(market.get("ts") or now)
        flash_move = abs(float(market.get("last_candle_change_pct") or 0.0))

        price_ok = last_px > 0 and market_age <= 180.0
        record("market_freshness", price_ok, f"報價 {last_px:.2f}, 延遲 {market_age:.1f}s" if price_ok else "行情價格無效或過期")

        if side == "buy":
            spread_ok = spread_bps <= self.config["max_spread_bps"]
            record("spread_guard", spread_ok, f"盤口價差 {spread_bps:.1f} bps <= {self.config['max_spread_bps']} bps")
            flash_ok = flash_move <= self.config["max_flash_move_pct"]
            record("flash_volatility_guard", flash_ok, f"近一根波動 {flash_move * 100:.2f}% <= {self.config['max_flash_move_pct'] * 100:.1f}%")

        if reasons:
            return RiskDecision(approved=False, reasons=reasons, checks=checks)

        # 7. 倉位上限與強制止損精算
        equity = float(portfolio.get("equity_usdt") or 0.0)
        cash = float(portfolio.get("cash_usdt") or 0.0)
        positions = portfolio.get("positions") or {}
        cur_pos = positions.get(inst_id) or {}
        cur_pos_val = float(cur_pos.get("qty") or 0.0) * last_px
        total_pos_val = sum(
            float(p.get("qty") or 0.0) * float(p.get("mark_px") or p.get("avg_entry_px") or 0.0)
            for p in positions.values()
        )

        if side == "buy":
            sl_pct = max(
                SAFETY_CEILINGS["min_stop_loss_pct"],
                min(SAFETY_CEILINGS["max_stop_loss_pct"], float(intent.stop_loss_pct or self.config["default_stop_loss_pct"])),
            )
            tp_pct = max(sl_pct * 1.2, min(0.25, float(intent.take_profit_pct or self.config["default_take_profit_pct"])))

            max_single = equity * self.config["max_single_order_pct"]
            # 依單筆最大風險 (例如 1% 淨值 / 2.5% 止損 = 最多 40%，再與單筆 5% 取小值)
            max_by_risk = (equity * self.config["max_risk_per_trade_pct"]) / sl_pct
            rem_symbol = max(0.0, equity * self.config["max_symbol_exposure_pct"] - cur_pos_val)
            rem_total = max(0.0, equity * self.config["max_total_exposure_pct"] - total_pos_val)
            usable_cash = max(0.0, cash * 0.995)

            allowed_notional = min(
                float(intent.requested_notional_usdt),
                max_single,
                max_by_risk,
                rem_symbol,
                rem_total,
                usable_cash,
            )
            if allowed_notional < self.config["min_order_notional_usdt"]:
                record(
                    "position_cap",
                    False,
                    f"可用安全額度 {allowed_notional:.2f} USDT 低於最小下單額 {self.config['min_order_notional_usdt']} USDT (單幣上限/總水位上限/現金保護)",
                )
                return RiskDecision(approved=False, reasons=reasons, checks=checks)

            stop_loss_px = round(last_px * (1.0 - sl_pct), 4)
            take_profit_px = round(last_px * (1.0 + tp_pct), 4)
            if stop_loss_px <= 0 or stop_loss_px >= last_px:
                record("mandatory_stop_loss", False, "強制止損價格計算異常")
                return RiskDecision(approved=False, reasons=reasons, checks=checks)

            record(
                "position_and_stop_loss",
                True,
                f"核准額度 {allowed_notional:.2f} USDT, 強制止損 {stop_loss_px:.2f} (-{sl_pct*100:.2f}%), 止盈 {take_profit_px:.2f}",
            )
            self._seen_cl_ord_ids.add(intent.cl_ord_id)
            if intent.role == "champion":
                self._recent_order_ts.append(now)
            return RiskDecision(
                approved=True,
                reasons=[],
                checks=checks,
                adjusted_notional_usdt=round(allowed_notional, 2),
                adjusted_qty=round(allowed_notional / last_px, 8),
                stop_loss_px=stop_loss_px,
                take_profit_px=take_profit_px,
            )

        else:  # sell
            held_qty = float(cur_pos.get("qty") or 0.0)
            sell_qty = min(held_qty, float(intent.qty) if intent.qty > 0 else held_qty)
            if sell_qty <= 0 or (sell_qty * last_px) < 1.0:
                record("position_exists", False, f"目前未持有足夠 {inst_id} 倉位可供賣出")
                return RiskDecision(approved=False, reasons=reasons, checks=checks)

            record("sell_validation", True, f"核准賣出 {sell_qty:.6f} {inst_id} (約 {sell_qty * last_px:.2f} USDT)")
            self._seen_cl_ord_ids.add(intent.cl_ord_id)
            if intent.role == "champion":
                self._recent_order_ts.append(now)
            return RiskDecision(
                approved=True,
                reasons=[],
                checks=checks,
                adjusted_notional_usdt=round(sell_qty * last_px, 2),
                adjusted_qty=round(sell_qty, 8),
            )

    def get_status(self) -> Dict[str, Any]:
        return {
            "config": dict(self.config),
            "safety_ceilings": dict(SAFETY_CEILINGS),
            "kill_switch_active": self.kill_switch_active,
            "kill_switch_reason": self.kill_switch_reason,
            "daily_breaker_tripped": self.daily_breaker_tripped,
            "drawdown_breaker_tripped": self.drawdown_breaker_tripped,
            "breaker_reason": self.breaker_reason,
            "live_physically_unlocked": OKXClient.is_live_physically_unlocked(),
            "orders_last_24h": len(self._recent_order_ts),
        }
