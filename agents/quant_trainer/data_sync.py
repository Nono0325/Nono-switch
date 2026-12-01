# ==============================================================================
#  Rack Quant Trainer - OKX 歷史 K 線增量同步器 (相容 Python 3.8+ / Jetson Xavier)
# ==============================================================================

import os
import json
import time
import urllib.request
import urllib.parse
from typing import Dict, List

OKX_BASE = "https://www.okx.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux aarch64) RackQuantTrainer/1.0",
    "Accept": "application/json",
}


def _http_get_json(path: str, params: Dict[str, str], timeout: float = 10.0) -> dict:
    qs = urllib.parse.urlencode(params)
    url = f"{OKX_BASE}{path}?{qs}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_okx_candles(inst_id: str, bar: str = "15m", total_bars: int = 400, cache_dir: str = "./data") -> List[Dict[str, float]]:
    """從 OKX 公開 API 分頁抓取歷史 K 線並快取於本地 NVMe / 磁碟"""
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"{inst_id}_{bar}.json")

    by_ts: Dict[int, Dict[str, float]] = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                for row in json.load(f):
                    by_ts[int(row["ts"] * 1000)] = row
        except Exception:
            pass

    collected = 0
    after_ts = None
    max_pages = max(2, (total_bars // 100) + 2)

    for page in range(max_pages):
        path = "/api/v5/market/candles" if page == 0 else "/api/v5/market/history-candles"
        params = {"instId": inst_id, "bar": bar, "limit": "100"}
        if after_ts is not None:
            params["after"] = str(after_ts)

        try:
            data = _http_get_json(path, params)
            rows = data.get("data") or []
            if not rows:
                break
            for r in rows:
                if len(r) < 6:
                    continue
                ts_ms = int(r[0])
                by_ts[ts_ms] = {
                    "ts": ts_ms / 1000.0,
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "vol": float(r[5]),
                }
            after_ts = int(rows[-1][0])
            collected += len(rows)
            if len(by_ts) >= total_bars and collected >= 100:
                break
            time.sleep(0.18)
        except Exception as e:
            print(f"[DataSync] 警告: 抓取 {inst_id} 第 {page+1} 頁失敗: {e}")
            break

    ordered = [by_ts[k] for k in sorted(by_ts.keys())][-total_bars:]
    if ordered:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(ordered, f)
    return ordered
