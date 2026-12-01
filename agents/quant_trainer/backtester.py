# ==============================================================================
#  Rack Quant Trainer - Purged Walk-Forward 精準回測與特徵提取引擎
#  特色：
#    - 內含雙邊 Taker 手續費 (0.10%) + 保守滑價 (3 bps)
#    - 同一根 K 線內「保守優先判定止損」，絕不灌水高估勝率
#    - 嚴格與主控 Pi 4 (quant_strategies.py) 保持完全一致的特徵與推論邏輯
# ==============================================================================

import math
import json
import hashlib
from typing import Dict, Any, List, Optional, Tuple

TAKER_FEE = 0.0010
SLIPPAGE = 0.0003

FEATURE_NAMES = [
    "ema_spread_pct",
    "trend_slope_pct",
    "rsi_norm",
    "bb_pos",
    "bb_width_pct",
    "atr_pct",
    "vol_ratio",
    "ret_1",
    "ret_4",
    "ret_16",
    "funding_bps",
]


def _ema_series(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def compute_artifact_sha256(artifact: Dict[str, Any]) -> str:
    canonical = json.dumps(artifact, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def precompute_features(candles: List[Dict[str, float]]) -> List[Dict[str, float]]:
    """一次線性掃描計算整段歷史 K 線的特徵序列 (零未來數據洩漏)"""
    n = len(candles)
    if n < 25:
        return [{} for _ in range(n)]

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    opens = [float(c["open"]) for c in candles]
    vols = [float(c.get("vol", 0.0)) for c in candles]

    ema9 = _ema_series(closes, 9)
    ema21 = _ema_series(closes, 21)
    ema50 = _ema_series(closes, 50)

    trs = [highs[0] - lows[0]]
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))

    feats: List[Dict[str, float]] = [{} for _ in range(n)]
    for i in range(25, n):
        c = closes[i]
        if c <= 0:
            continue

        # RSI 14
        gains = 0.0
        losses = 0.0
        for j in range(i - 13, i + 1):
            d = closes[j] - closes[j - 1]
            if d >= 0:
                gains += d
            else:
                losses -= d
        avg_g = gains / 14.0
        avg_l = losses / 14.0
        rsi_14 = 100.0 if (avg_l <= 1e-12 and avg_g > 0) else (50.0 if avg_l <= 1e-12 else 100.0 - 100.0 / (1.0 + avg_g / avg_l))

        # BB 20
        win = closes[i - 19 : i + 1]
        mean20 = sum(win) / 20.0
        var20 = sum((x - mean20) ** 2 for x in win) / 20.0
        std20 = math.sqrt(max(var20, 1e-12))
        bb_pos = max(-2.5, min(2.5, (c - mean20) / (2.0 * std20))) if std20 > 1e-9 else 0.0
        bb_width = (4.0 * std20) / mean20 if mean20 > 0 else 0.0

        atr_val = sum(trs[i - 13 : i + 1]) / 14.0
        atr_pct = atr_val / c

        avg_vol = sum(vols[i - 19 : i + 1]) / 20.0
        vol_ratio = min(5.0, (vols[i] / avg_vol) if avg_vol > 1e-12 else 1.0)

        ret_1 = (closes[i] - closes[i - 1]) / closes[i - 1] if closes[i - 1] > 0 else 0.0
        ret_4 = (closes[i] - closes[i - 4]) / closes[i - 4] if closes[i - 4] > 0 else 0.0
        ret_16 = (closes[i] - closes[i - 16]) / closes[i - 16] if closes[i - 16] > 0 else 0.0
        o = opens[i] or c

        feats[i] = {
            "close": c,
            "ema_spread_pct": (ema9[i] - ema21[i]) / c,
            "trend_slope_pct": (ema21[i] - ema50[i]) / c,
            "rsi_14": rsi_14,
            "rsi_norm": (rsi_14 - 50.0) / 50.0,
            "bb_pos": bb_pos,
            "bb_width_pct": bb_width,
            "atr_pct": atr_pct,
            "vol_ratio": vol_ratio,
            "ret_1": ret_1,
            "ret_4": ret_4,
            "ret_16": ret_16,
            "funding_bps": 0.5,
            "last_candle_change_pct": (c - o) / o,
        }
    return feats


def _sigmoid(x: float) -> float:
    x = max(-20.0, min(20.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def predict_meta_prob(meta_model: Optional[Dict[str, Any]], feat: Dict[str, float]) -> float:
    if not meta_model or not feat:
        return 0.56
    mtype = meta_model.get("type", "baseline")
    if mtype == "gbdt_stumps":
        score = float(meta_model.get("base_score", 0.0))
        lr = float(meta_model.get("learning_rate", 0.1))
        for t in meta_model.get("trees") or []:
            val = float(feat.get(t["feature"], 0.0))
            score += lr * (float(t["left_val"]) if val <= float(t["threshold"]) else float(t["right_val"]))
        return _sigmoid(score)
    return 0.56


def classify_regime(f: Dict[str, float], params: Dict[str, Any]) -> str:
    if f["atr_pct"] >= float(params.get("crash_atr_threshold", 0.026)) or f["ret_4"] <= float(params.get("crash_drop_4bar_threshold", -0.045)):
        return "high_vol_crash"
    th = float(params.get("trend_ema_threshold", 0.0018))
    if f["ema_spread_pct"] > th and f["trend_slope_pct"] > 0:
        return "trend_up"
    if f["ema_spread_pct"] < -th and f["trend_slope_pct"] < 0:
        return "trend_down"
    return "range"


def has_raw_buy_signal(f: Dict[str, float], params: Dict[str, Any]) -> Tuple[bool, str]:
    regime = classify_regime(f, params)
    if regime == "high_vol_crash":
        return False, regime
    if regime == "trend_up":
        if 45.0 < f["rsi_14"] < float(params.get("rsi_overbought", 68.0)) and f["ret_1"] > -0.008:
            return True, regime
    elif regime == "range":
        if f["bb_pos"] <= float(params.get("bb_buy_z", -0.82)) and f["rsi_14"] <= float(params.get("rsi_oversold", 34.0)) and f["ret_1"] >= -0.012:
            return True, regime
    return False, regime


def run_backtest_slice(
    candles_by_sym: Dict[str, List[Dict[str, float]]],
    feats_by_sym: Dict[str, List[Dict[str, float]]],
    start_idx: int,
    end_idx: int,
    params: Dict[str, Any],
    meta_model: Optional[Dict[str, Any]] = None,
    initial_cash: float = 10000.0,
) -> Dict[str, Any]:
    """在指定時間切片 [start_idx, end_idx) 上模擬真實雙邊手續費、滑價與硬止損回測"""
    cash = initial_cash
    peak_eq = initial_cash
    max_dd = 0.0
    positions: Dict[str, Dict[str, float]] = {}
    trade_pnls: List[float] = []
    eq_returns: List[float] = []
    prev_eq = initial_cash

    min_prob = float(params.get("min_win_prob", 0.52))
    sl_mult = float(params.get("sl_atr_mult", 2.2))
    tp_mult = float(params.get("tp_atr_mult", 4.2))
    base_sl = float(params.get("base_sl_pct", 0.025))
    base_tp = float(params.get("base_tp_pct", 0.05))

    symbols = list(candles_by_sym.keys())

    for i in range(max(26, start_idx), end_idx):
        for sym in symbols:
            candles = candles_by_sym[sym]
            feats = feats_by_sym[sym]
            if i >= len(candles) or not feats[i]:
                continue
            bar = candles[i]
            f = feats[i]

            # 1. 持倉止損/止盈檢查 (保守：先判止損再判止盈)
            if sym in positions:
                pos = positions[sym]
                exit_px = None
                if bar["low"] <= pos["sl"]:
                    exit_px = pos["sl"] * (1.0 - SLIPPAGE)
                elif bar["high"] >= pos["tp"]:
                    exit_px = pos["tp"] * (1.0 - SLIPPAGE)
                else:
                    regime = classify_regime(f, params)
                    pnl_pct = (bar["close"] - pos["entry"]) / pos["entry"]
                    if regime == "high_vol_crash" or (regime == "trend_down" and f["rsi_14"] < 46.0 and pnl_pct < 0.01) or (regime == "range" and f["bb_pos"] >= float(params.get("bb_sell_z", 0.85)) and pnl_pct >= 0.008):
                        exit_px = bar["close"] * (1.0 - SLIPPAGE)

                if exit_px is not None:
                    gross = pos["qty"] * exit_px
                    fee = gross * TAKER_FEE
                    cash += gross - fee
                    pnl = (exit_px - pos["entry"]) * pos["qty"] - fee - pos["entry_fee"]
                    trade_pnls.append(pnl)
                    del positions[sym]
                continue

            # 2. 空倉進場訊號檢查
            raw_ok, _ = has_raw_buy_signal(f, params)
            if not raw_ok:
                continue
            prob = predict_meta_prob(meta_model, f)
            if prob < min_prob:
                continue

            # 硬風控單筆上限 5% 與 40% 現金保護
            eq_now = cash + sum(p["qty"] * candles_by_sym[s][min(i, len(candles_by_sym[s]) - 1)]["close"] for s, p in positions.items())
            notional = min(eq_now * 0.05, cash * 0.6)
            if notional < 20.0:
                continue

            fill_px = bar["close"] * (1.0 + SLIPPAGE)
            fee = notional * TAKER_FEE
            qty = (notional - fee) / fill_px
            sl_pct = max(0.012, min(0.055, max(base_sl, f["atr_pct"] * sl_mult)))
            tp_pct = max(sl_pct * 1.6, min(0.12, max(base_tp, f["atr_pct"] * tp_mult)))
            cash -= notional
            positions[sym] = {
                "qty": qty,
                "entry": fill_px,
                "entry_fee": fee,
                "sl": fill_px * (1.0 - sl_pct),
                "tp": fill_px * (1.0 + tp_pct),
            }

        # 結算當前淨值
        eq_now = cash + sum(p["qty"] * candles_by_sym[s][min(i, len(candles_by_sym[s]) - 1)]["close"] for s, p in positions.items())
        if eq_now > peak_eq:
            peak_eq = eq_now
        dd = (peak_eq - eq_now) / peak_eq if peak_eq > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        if prev_eq > 0:
            eq_returns.append((eq_now - prev_eq) / prev_eq)
        prev_eq = eq_now

    # 結算期末殘餘持倉估值
    final_eq = prev_eq
    total_ret_pct = ((final_eq - initial_cash) / initial_cash) * 100.0
    wins = sum(1 for p in trade_pnls if p > 0)
    gross_win = sum(p for p in trade_pnls if p > 0)
    gross_loss = abs(sum(p for p in trade_pnls if p < 0))
    pf_ratio = round(gross_win / gross_loss, 2) if gross_loss > 1e-6 else (2.0 if gross_win > 0 else 1.0)

    # 年化夏普比率 (15m bar = 35040 bars/year)
    if len(eq_returns) >= 5:
        mean_r = sum(eq_returns) / len(eq_returns)
        var_r = sum((r - mean_r) ** 2 for r in eq_returns) / len(eq_returns)
        std_r = math.sqrt(max(var_r, 1e-12))
        sharpe = (mean_r / std_r) * math.sqrt(35040.0) if std_r > 1e-9 else 0.0
    else:
        sharpe = 0.0

    return {
        "oos_return_pct": round(total_ret_pct, 2),
        "oos_max_dd_pct": round(max_dd * 100.0, 2),
        "oos_sharpe": round(max(-5.0, min(10.0, sharpe)), 2),
        "oos_trades": len(trade_pnls),
        "oos_win_rate_pct": round((wins / len(trade_pnls)) * 100.0, 1) if trade_pnls else 0.0,
        "profit_factor": pf_ratio,
        "final_equity": round(final_eq, 2),
    }
