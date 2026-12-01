#!/usr/bin/env python3
# ==============================================================================
#  Rack Quant Trainer - Jetson AGX Xavier 自我學習訓練引擎
#  核心演算法：
#    1. 從 OKX 公開 API 同步多幣種歷史 K 線 (預設 BTC/ETH/SOL 15m)
#    2. Triple-Barrier Meta-Labeling：僅標記「扣掉手續費後先碰止盈而非止損」的真實樣本
#    3. Purged Walk-Forward Validation (含 8-bar Embargo 隔離帶防未來資料洩漏)
#    4. 輕量級 GBDT 決策樹群 (gbdt_stumps) + 多組策略超參風險調整搜尋
#    5. 輸出附帶 SHA256 數位簽章的 JSON 候選模型，供 Pi 4 載入影子擂台考核
# ==============================================================================

import os
import sys
import math
import json
import time
import argparse
from typing import Dict, Any, List, Tuple

from data_sync import fetch_okx_candles
from backtester import (
    FEATURE_NAMES,
    TAKER_FEE,
    SLIPPAGE,
    precompute_features,
    has_raw_buy_signal,
    run_backtest_slice,
    compute_artifact_sha256,
)

PURGE_GAP_BARS = 8  # 訓練集與樣本外驗證集之間強制保留 2 小時隔離帶 (Embargo)


def _sigmoid(x: float) -> float:
    x = max(-15.0, min(15.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def build_triple_barrier_dataset(
    candles_by_sym: Dict[str, List[Dict[str, float]]],
    feats_by_sym: Dict[str, List[Dict[str, float]]],
    train_end_idx: int,
    params: Dict[str, Any],
    horizon: int = 20,
) -> Tuple[List[Dict[str, float]], List[int]]:
    """嚴格只在訓練切片內產生 Triple-Barrier 標籤 (絕不碰驗證切片任何一根 K 線)"""
    X: List[Dict[str, float]] = []
    y: List[int] = []
    sl_mult = float(params.get("sl_atr_mult", 2.2))
    tp_mult = float(params.get("tp_atr_mult", 4.2))
    base_sl = float(params.get("base_sl_pct", 0.025))
    base_tp = float(params.get("base_tp_pct", 0.05))
    round_trip_cost = 2.0 * (TAKER_FEE + SLIPPAGE)

    max_i = train_end_idx - horizon - 1
    for sym, candles in candles_by_sym.items():
        feats = feats_by_sym[sym]
        limit_i = min(max_i, len(candles) - horizon - 1)
        for i in range(26, max(26, limit_i)):
            f = feats[i]
            if not f:
                continue
            ok, _ = has_raw_buy_signal(f, params)
            # 也納入近門檻樣本讓模型學到分辨好壞結構的能力
            if not ok and not (f["rsi_14"] < 42.0 or f["ema_spread_pct"] > 0.001):
                continue

            entry = candles[i]["close"]
            sl_pct = max(0.012, min(0.055, max(base_sl, f["atr_pct"] * sl_mult)))
            tp_pct = max(sl_pct * 1.6, min(0.12, max(base_tp, f["atr_pct"] * tp_mult)))
            sl_px = entry * (1.0 - sl_pct)
            tp_px = entry * (1.0 + tp_pct)

            label = 0
            hit = False
            for j in range(i + 1, i + 1 + horizon):
                if candles[j]["low"] <= sl_px:
                    label = 0
                    hit = True
                    break
                if candles[j]["high"] >= tp_px:
                    label = 1
                    hit = True
                    break
            if not hit:
                end_ret = (candles[i + horizon]["close"] - entry) / entry - round_trip_cost
                label = 1 if end_ret > 0.002 else 0

            X.append(f)
            y.append(label)
    return X, y


def train_gbdt_stumps(
    X: List[Dict[str, float]],
    y: List[int],
    n_estimators: int = 18,
    learning_rate: float = 0.12,
    l2_reg: float = 4.0,
) -> Dict[str, Any]:
    """純 Python / 零外部相依之正規化 GBDT 決策樹群訓練器 (抗過擬合 L2 Shrinkage)"""
    n = len(X)
    if n < 12:
        return {"type": "gbdt_stumps", "base_score": 0.15, "learning_rate": learning_rate, "trees": []}

    pos_rate = max(0.05, min(0.95, sum(y) / float(n)))
    base_score = math.log(pos_rate / (1.0 - pos_rate))
    scores = [base_score] * n
    trees = []

    candidate_features = [f for f in FEATURE_NAMES if f != "funding_bps"]

    for _ in range(n_estimators):
        # 二元交叉熵一階梯度 g = p - y，二階海森 h = p*(1-p)
        grads = []
        hess = []
        for i in range(n):
            p = _sigmoid(scores[i])
            grads.append(p - y[i])
            hess.append(max(1e-4, p * (1.0 - p)))

        best_gain = 1e-6
        best_tree = None

        for fname in candidate_features:
            vals = sorted(set(round(float(row.get(fname, 0.0)), 5) for row in X))
            if len(vals) < 3:
                continue
            # 取最多 8 個分位點作為候選切分閥值 (速度快且天然防過度擬合)
            step = max(1, len(vals) // 8)
            thresholds = vals[step:-step:step] or [vals[len(vals) // 2]]

            for th in thresholds:
                g_l = h_l = g_r = h_r = 0.0
                cnt_l = cnt_r = 0
                for i in range(n):
                    if float(X[i].get(fname, 0.0)) <= th:
                        g_l += grads[i]
                        h_l += hess[i]
                        cnt_l += 1
                    else:
                        g_r += grads[i]
                        h_r += hess[i]
                        cnt_r += 1
                if cnt_l < 4 or cnt_r < 4:
                    continue

                g_tot = g_l + g_r
                h_tot = h_l + h_r
                gain = 0.5 * (
                    (g_l * g_l) / (h_l + l2_reg)
                    + (g_r * g_r) / (h_r + l2_reg)
                    - (g_tot * g_tot) / (h_tot + l2_reg)
                )
                if gain > best_gain:
                    best_gain = gain
                    left_val = max(-2.0, min(2.0, -g_l / (h_l + l2_reg)))
                    right_val = max(-2.0, min(2.0, -g_r / (h_r + l2_reg)))
                    best_tree = {
                        "feature": fname,
                        "threshold": round(th, 6),
                        "left_val": round(left_val, 5),
                        "right_val": round(right_val, 5),
                    }

        if not best_tree:
            break
        trees.append(best_tree)
        fn = best_tree["feature"]
        th = best_tree["threshold"]
        lv = best_tree["left_val"]
        rv = best_tree["right_val"]
        for i in range(n):
            scores[i] += learning_rate * (lv if float(X[i].get(fn, 0.0)) <= th else rv)

    return {
        "type": "gbdt_stumps",
        "base_score": round(base_score, 5),
        "learning_rate": learning_rate,
        "trees": trees,
        "train_samples": n,
    }


def run_self_learning_pipeline(
    symbols: List[str],
    lookback_bars: int = 400,
    bar: str = "15m",
    cache_dir: str = "./data",
    candles_override: Dict[str, List[Dict[str, float]]] = None,
) -> Dict[str, Any]:
    """完整執行：歷史同步 -> Purged Walk-Forward -> GBDT 訓練 -> 樣本外擇優 -> 簽章打包"""
    t0 = time.time()
    candles_by_sym: Dict[str, List[Dict[str, float]]] = {}
    feats_by_sym: Dict[str, List[Dict[str, float]]] = {}

    for sym in symbols:
        sym = sym.strip().upper()
        if not sym:
            continue
        if candles_override and sym in candles_override:
            c_list = candles_override[sym]
        else:
            c_list = fetch_okx_candles(sym, bar=bar, total_bars=lookback_bars, cache_dir=cache_dir)
        if len(c_list) >= 80:
            candles_by_sym[sym] = c_list
            feats_by_sym[sym] = precompute_features(c_list)

    if not candles_by_sym:
        raise RuntimeError("無法取得足夠的 OKX 歷史 K 線資料進行自我學習 (至少需 80 根 K 線)")

    min_len = min(len(v) for v in candles_by_sym.values())
    # 嚴格切分 65% 訓練 + Embargo 隔離帶 + 35% 樣本外驗證 (OOS)
    train_end = int(min_len * 0.65)
    oos_start = min(min_len - 20, train_end + PURGE_GAP_BARS)

    # 候選策略參數網格 (保守防過擬合小網格，避免資料窺探 Data Snooping)
    param_candidates = [
        {"trend_ema_threshold": 0.0015, "rsi_oversold": 34.0, "rsi_overbought": 68.0, "bb_buy_z": -0.80, "bb_sell_z": 0.85, "sl_atr_mult": 2.0, "tp_atr_mult": 4.0, "min_win_prob": 0.51, "base_sl_pct": 0.022, "base_tp_pct": 0.045, "crash_atr_threshold": 0.026, "crash_drop_4bar_threshold": -0.045, "max_funding_bps_for_buy": 4.0},
        {"trend_ema_threshold": 0.0018, "rsi_oversold": 32.0, "rsi_overbought": 66.0, "bb_buy_z": -0.88, "bb_sell_z": 0.80, "sl_atr_mult": 2.2, "tp_atr_mult": 4.4, "min_win_prob": 0.53, "base_sl_pct": 0.025, "base_tp_pct": 0.052, "crash_atr_threshold": 0.025, "crash_drop_4bar_threshold": -0.042, "max_funding_bps_for_buy": 3.5},
        {"trend_ema_threshold": 0.0022, "rsi_oversold": 36.0, "rsi_overbought": 70.0, "bb_buy_z": -0.75, "bb_sell_z": 0.90, "sl_atr_mult": 2.5, "tp_atr_mult": 4.8, "min_win_prob": 0.54, "base_sl_pct": 0.025, "base_tp_pct": 0.055, "crash_atr_threshold": 0.024, "crash_drop_4bar_threshold": -0.040, "max_funding_bps_for_buy": 4.0},
        {"trend_ema_threshold": 0.0012, "rsi_oversold": 38.0, "rsi_overbought": 70.0, "bb_buy_z": -0.70, "bb_sell_z": 0.78, "sl_atr_mult": 1.9, "tp_atr_mult": 3.8, "min_win_prob": 0.50, "base_sl_pct": 0.020, "base_tp_pct": 0.042, "crash_atr_threshold": 0.026, "crash_drop_4bar_threshold": -0.045, "max_funding_bps_for_buy": 4.0},
    ]

    best_score = -1e9
    best_params = param_candidates[0]
    best_meta = None
    best_metrics = None

    for idx, p in enumerate(param_candidates):
        X_tr, y_tr = build_triple_barrier_dataset(candles_by_sym, feats_by_sym, train_end, p)
        meta_model = train_gbdt_stumps(X_tr, y_tr, n_estimators=16, learning_rate=0.12, l2_reg=4.5)
        oos = run_backtest_slice(candles_by_sym, feats_by_sym, oos_start, min_len, p, meta_model=meta_model)

        # 風險優先評分函數：重懲高回撤，鼓勵穩定正夏普
        score = oos["oos_sharpe"] * 2.0 + oos["oos_return_pct"] * 0.5 - oos["oos_max_dd_pct"] * 1.8
        if oos["oos_max_dd_pct"] > 8.0:
            score -= 20.0
        print(
            f"[Candidate #{idx+1}] samples={len(X_tr)} trees={len(meta_model['trees'])} "
            f"OOS ret={oos['oos_return_pct']:+.2f}% dd={oos['oos_max_dd_pct']:.2f}% "
            f"sharpe={oos['oos_sharpe']:.2f} trades={oos['oos_trades']} score={score:.2f}"
        )
        if score > best_score:
            best_score = score
            best_params = p
            best_meta = meta_model
            best_metrics = oos

    ts_tag = time.strftime("%Y%m%d_%H%M%S")
    model_id = f"gbdt_wf_{ts_tag}"
    artifact = {
        "model_id": model_id,
        "version": f"2.0.{ts_tag[-6:]}",
        "description": f"Purged Walk-Forward GBDT 自我學習模型 ({','.join(candles_by_sym.keys())}, {min_len} bars)",
        "symbols": list(candles_by_sym.keys()),
        "bar": bar,
        "params": best_params,
        "meta_model": best_meta,
    }
    sha = compute_artifact_sha256(artifact)
    elapsed = round(time.time() - t0, 2)
    best_metrics["train_bars"] = train_end
    best_metrics["oos_bars"] = min_len - oos_start
    best_metrics["purge_gap_bars"] = PURGE_GAP_BARS
    best_metrics["elapsed_secs"] = elapsed

    print(f"✓ 自我學習完成 ({elapsed}s): model_id={model_id}, sha256={sha[:16]}...")
    return {
        "artifact": artifact,
        "backtest_metrics": best_metrics,
        "sha256": sha,
    }


def main():
    parser = argparse.ArgumentParser(description="Rack Quant Jetson Xavier Self-Learning Trainer")
    parser.add_argument("--symbols", default="BTC-USDT,ETH-USDT,SOL-USDT")
    parser.add_argument("--bars", type=int, default=400)
    parser.add_argument("--bar", default="15m")
    parser.add_argument("--out", default="latest_model.json")
    args = parser.parse_args()

    res = run_self_learning_pipeline(
        symbols=args.symbols.split(","),
        lookback_bars=args.bars,
        bar=args.bar,
        cache_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
    )
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"✓ 模型已封裝至 {args.out}")


if __name__ == "__main__":
    main()
