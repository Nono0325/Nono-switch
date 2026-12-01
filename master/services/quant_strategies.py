# ==============================================================================
#  Rack Quant v1.0 - 市場狀態識別、經典策略庫與零依賴 ML Meta-Labeling 推論引擎
#  設計特色：
#    - 100% 純 Python 實現 (零 numpy/lightgbm 依賴)，在樹莓派 4 上推論延遲 < 1ms
#    - 與 Jetson AGX Xavier 訓練器共享完全一致的特徵定義與 JSON 模型格式
#    - 具備市場狀態分類 (趨勢 / 震盪 / 極端黑天鵝防禦空倉) 與 SHA256 模型完整性校驗
# ==============================================================================

import math
import json
import hashlib
from typing import Dict, Any, List, Optional, Tuple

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


def _rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(len(closes) - period, len(closes)):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(-diff)
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss <= 1e-12:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(candles: List[Dict[str, float]], period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    trs = []
    start = max(1, len(candles) - period)
    for i in range(start, len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        pc = candles[i - 1]["close"]
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(tr)
    return sum(trs) / len(trs) if trs else 0.0


def extract_features(candles: List[Dict[str, float]], funding_rate: Optional[float] = None) -> Dict[str, float]:
    """從標準 OHLCV K 線 (由舊到新) 提取量化特徵字典"""
    if not candles or len(candles) < 25:
        return {}

    closes = [float(c["close"]) for c in candles]
    vols = [float(c.get("vol", 0.0)) for c in candles]
    last_c = closes[-1]
    if last_c <= 0:
        return {}

    ema9 = _ema_series(closes, 9)[-1]
    ema21 = _ema_series(closes, 21)[-1]
    ema50 = _ema_series(closes, min(50, len(closes)))[-1]

    ema_spread_pct = (ema9 - ema21) / last_c
    trend_slope_pct = (ema21 - ema50) / last_c
    rsi_14 = _rsi(closes, 14)
    rsi_norm = (rsi_14 - 50.0) / 50.0  # [-1, +1]

    # Bollinger Bands (20)
    win20 = closes[-20:]
    mean20 = sum(win20) / len(win20)
    var20 = sum((x - mean20) ** 2 for x in win20) / len(win20)
    std20 = math.sqrt(max(var20, 1e-12))
    bb_upper = mean20 + 2.0 * std20
    bb_lower = mean20 - 2.0 * std20
    bb_pos = (last_c - mean20) / (2.0 * std20) if std20 > 1e-9 else 0.0
    bb_width_pct = (bb_upper - bb_lower) / mean20 if mean20 > 0 else 0.0

    atr_val = _atr(candles, 14)
    atr_pct = atr_val / last_c

    vol_win = vols[-20:]
    avg_vol = sum(vol_win) / len(vol_win) if vol_win else 1.0
    vol_ratio = (vols[-1] / avg_vol) if avg_vol > 1e-12 else 1.0

    ret_1 = (closes[-1] - closes[-2]) / closes[-2] if len(closes) >= 2 and closes[-2] > 0 else 0.0
    ret_4 = (closes[-1] - closes[-5]) / closes[-5] if len(closes) >= 5 and closes[-5] > 0 else 0.0
    ret_16 = (closes[-1] - closes[-17]) / closes[-17] if len(closes) >= 17 and closes[-17] > 0 else 0.0

    last_open = float(candles[-1]["open"]) or last_c
    last_candle_change_pct = (last_c - last_open) / last_open

    funding_bps = float(funding_rate or 0.0) * 10000.0

    return {
        "close": last_c,
        "ema9": ema9,
        "ema21": ema21,
        "ema50": ema50,
        "ema_spread_pct": ema_spread_pct,
        "trend_slope_pct": trend_slope_pct,
        "rsi_14": rsi_14,
        "rsi_norm": rsi_norm,
        "bb_pos": max(-2.5, min(2.5, bb_pos)),
        "bb_width_pct": bb_width_pct,
        "atr_pct": atr_pct,
        "vol_ratio": min(5.0, vol_ratio),
        "ret_1": ret_1,
        "ret_4": ret_4,
        "ret_16": ret_16,
        "funding_bps": funding_bps,
        "last_candle_change_pct": last_candle_change_pct,
    }


def classify_regime(features: Dict[str, float], params: Dict[str, Any]) -> str:
    """識別當前市場狀態：趨勢多頭 / 趨勢空頭 / 區間震盪 / 極端波動防禦空倉"""
    if not features:
        return "unknown"
    crash_atr = float(params.get("crash_atr_threshold", 0.025))
    crash_drop = float(params.get("crash_drop_4bar_threshold", -0.045))
    trend_th = float(params.get("trend_ema_threshold", 0.0018))

    if features["atr_pct"] >= crash_atr or features["ret_4"] <= crash_drop:
        return "high_vol_crash"
    if features["ema_spread_pct"] > trend_th and features["trend_slope_pct"] > 0:
        return "trend_up"
    if features["ema_spread_pct"] < -trend_th and features["trend_slope_pct"] < 0:
        return "trend_down"
    return "range"


def _sigmoid(x: float) -> float:
    x = max(-20.0, min(20.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def predict_meta_win_prob(meta_model: Optional[Dict[str, Any]], features: Dict[str, float]) -> float:
    """零依賴推論：支援 GBDT 決策樹群 (gbdt_stumps) 與標準化邏輯回歸 (logistic)"""
    if not meta_model or not features:
        return 0.56  # 基線預設中性偏正勝率

    mtype = meta_model.get("type", "baseline")
    if mtype == "gbdt_stumps":
        score = float(meta_model.get("base_score", 0.0))
        lr = float(meta_model.get("learning_rate", 0.1))
        for tree in meta_model.get("trees") or []:
            fname = tree.get("feature")
            val = float(features.get(fname, 0.0))
            if val <= float(tree.get("threshold", 0.0)):
                score += lr * float(tree.get("left_val", 0.0))
            else:
                score += lr * float(tree.get("right_val", 0.0))
        return round(_sigmoid(score), 4)

    if mtype == "logistic":
        weights = meta_model.get("weights") or {}
        means = meta_model.get("means") or {}
        stds = meta_model.get("stds") or {}
        z = float(meta_model.get("bias", 0.0))
        for fname, w in weights.items():
            raw = float(features.get(fname, 0.0))
            mu = float(means.get(fname, 0.0))
            sd = float(stds.get(fname, 1.0)) or 1.0
            z += float(w) * ((raw - mu) / sd)
        return round(_sigmoid(z), 4)

    return 0.56


def compute_artifact_sha256(artifact: Dict[str, Any]) -> str:
    canonical = json.dumps(artifact, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_baseline_model_artifact() -> Dict[str, Any]:
    """內建安全基線模型 (Champion v1.0.0)：雙均線趨勢 + 布林均值回歸 + 波動率空倉防禦"""
    return {
        "model_id": "baseline_v1_0_0",
        "version": "1.0.0-baseline",
        "description": "多狀態自適應安全基線策略 (趨勢動量 + 區間均值回歸 + 黑天鵝防禦空倉)",
        "params": {
            "trend_ema_threshold": 0.0018,
            "crash_atr_threshold": 0.026,
            "crash_drop_4bar_threshold": -0.045,
            "rsi_oversold": 34.0,
            "rsi_overbought": 68.0,
            "bb_buy_z": -0.82,
            "bb_sell_z": 0.85,
            "min_win_prob": 0.52,
            "sl_atr_mult": 2.2,
            "tp_atr_mult": 4.2,
            "base_sl_pct": 0.025,
            "base_tp_pct": 0.050,
            "max_funding_bps_for_buy": 4.0,
        },
        "meta_model": {
            "type": "logistic",
            "bias": 0.15,
            "means": {
                "ema_spread_pct": 0.0,
                "trend_slope_pct": 0.0,
                "rsi_norm": 0.0,
                "bb_pos": 0.0,
                "vol_ratio": 1.0,
                "funding_bps": 1.0,
            },
            "stds": {
                "ema_spread_pct": 0.005,
                "trend_slope_pct": 0.01,
                "rsi_norm": 0.35,
                "bb_pos": 0.6,
                "vol_ratio": 0.8,
                "funding_bps": 2.0,
            },
            "weights": {
                "ema_spread_pct": 0.35,
                "trend_slope_pct": 0.25,
                "rsi_norm": -0.18,
                "bb_pos": -0.22,
                "vol_ratio": 0.12,
                "funding_bps": -0.10,
            },
        },
    }


def evaluate_signal(
    artifact: Dict[str, Any],
    candles: List[Dict[str, float]],
    has_position: bool,
    entry_px: float = 0.0,
    funding_rate: Optional[float] = None,
) -> Dict[str, Any]:
    """
    評估單一交易對的即時交易建議 (僅回傳建議，須經 QuantRiskFirewall 審核才能執行)
    回傳: action ('buy'|'sell'|'hold'), confidence, regime, stop_loss_pct, take_profit_pct, reason, features
    """
    features = extract_features(candles, funding_rate=funding_rate)
    if not features:
        return {"action": "hold", "regime": "unknown", "confidence": 0.0, "reason": "K 線資料不足", "features": {}}

    params = artifact.get("params") or make_baseline_model_artifact()["params"]
    regime = classify_regime(features, params)
    win_prob = predict_meta_win_prob(artifact.get("meta_model"), features)

    atr_pct = features["atr_pct"]
    sl_pct = max(0.012, min(0.055, max(float(params.get("base_sl_pct", 0.025)), atr_pct * float(params.get("sl_atr_mult", 2.2)))))
    tp_pct = max(sl_pct * 1.6, min(0.12, max(float(params.get("base_tp_pct", 0.05)), atr_pct * float(params.get("tp_atr_mult", 4.2)))))

    # 1. 若已持倉：檢查策略止盈/趨勢轉弱保護離場 (硬止損另由引擎每個 tick 即時強制觸發)
    if has_position:
        pnl_pct = ((features["close"] - entry_px) / entry_px) if entry_px > 0 else 0.0
        if regime == "high_vol_crash":
            return {
                "action": "sell",
                "regime": regime,
                "confidence": 0.95,
                "is_risk_reducing": True,
                "stop_loss_pct": sl_pct,
                "take_profit_pct": tp_pct,
                "reason": f"偵測極端波動防禦信號 (ATR={atr_pct*100:.2f}%, 1h={features['ret_4']*100:.2f}%)，主動避險減倉",
                "features": features,
            }
        if regime == "trend_down" and features["rsi_14"] < 46.0 and pnl_pct < 0.01:
            return {
                "action": "sell",
                "regime": regime,
                "confidence": 0.78,
                "is_risk_reducing": True,
                "stop_loss_pct": sl_pct,
                "take_profit_pct": tp_pct,
                "reason": f"趨勢轉空保護離場 (EMA價差={features['ema_spread_pct']*100:.2f}%, RSI={features['rsi_14']:.1f})",
                "features": features,
            }
        if regime == "range" and features["bb_pos"] >= float(params.get("bb_sell_z", 0.85)) and pnl_pct >= 0.008:
            return {
                "action": "sell",
                "regime": regime,
                "confidence": 0.80,
                "is_risk_reducing": True,
                "stop_loss_pct": sl_pct,
                "take_profit_pct": tp_pct,
                "reason": f"震盪區間觸及布林上軌鎖利 (BB位置={features['bb_pos']:.2f}, 浮盈={pnl_pct*100:.2f}%)",
                "features": features,
            }
        return {
            "action": "hold",
            "regime": regime,
            "confidence": win_prob,
            "stop_loss_pct": sl_pct,
            "take_profit_pct": tp_pct,
            "reason": f"持倉續抱監控中 ({regime}, 浮盈={pnl_pct*100:.2f}%)",
            "features": features,
        }

    # 2. 空倉狀態：嚴格避開黑天鵝與下跌趨勢
    if regime == "high_vol_crash":
        return {
            "action": "hold",
            "regime": regime,
            "confidence": 0.0,
            "reason": "極端波動防禦狀態，暫停一切開倉",
            "features": features,
        }

    if features["funding_bps"] > float(params.get("max_funding_bps_for_buy", 4.0)):
        return {
            "action": "hold",
            "regime": regime,
            "confidence": win_prob,
            "reason": f"合約資金費率過熱 ({features['funding_bps']:.2f} bps)，避免追高",
            "features": features,
        }

    raw_buy_reason = ""
    if regime == "trend_up":
        if (
            features["rsi_14"] < float(params.get("rsi_overbought", 68.0))
            and features["rsi_14"] > 45.0
            and features["ret_1"] > -0.008
        ):
            raw_buy_reason = f"順勢多頭動量進場 (EMA價差={features['ema_spread_pct']*100:.2f}%, RSI={features['rsi_14']:.1f})"
    elif regime == "range":
        if (
            features["bb_pos"] <= float(params.get("bb_buy_z", -0.82))
            and features["rsi_14"] <= float(params.get("rsi_oversold", 34.0))
            and features["ret_1"] >= -0.012
        ):
            raw_buy_reason = f"震盪超賣反彈進場 (BB={features['bb_pos']:.2f}, RSI={features['rsi_14']:.1f})"

    if not raw_buy_reason:
        return {
            "action": "hold",
            "regime": regime,
            "confidence": win_prob,
            "stop_loss_pct": sl_pct,
            "take_profit_pct": tp_pct,
            "reason": f"觀望等待高勝率結構 ({regime}, RSI={features['rsi_14']:.1f}, BB={features['bb_pos']:.2f})",
            "features": features,
        }

    min_prob = float(params.get("min_win_prob", 0.52))
    if win_prob < min_prob:
        return {
            "action": "hold",
            "regime": regime,
            "confidence": win_prob,
            "stop_loss_pct": sl_pct,
            "take_profit_pct": tp_pct,
            "reason": f"AI Meta-Labeler 濾網攔截低勝率訊號 (預測勝率 {win_prob*100:.1f}% < 門檻 {min_prob*100:.1f}%)",
            "features": features,
        }

    # 半凱利動態倉位縮放係數 [0.45, 1.0]
    edge = max(0.0, win_prob - 0.5)
    size_scale = max(0.45, min(1.0, 0.45 + edge * 3.5))

    return {
        "action": "buy",
        "regime": regime,
        "confidence": win_prob,
        "size_scale": round(size_scale, 3),
        "stop_loss_pct": sl_pct,
        "take_profit_pct": tp_pct,
        "reason": f"{raw_buy_reason} · ML勝率={win_prob*100:.1f}%",
        "features": features,
    }
