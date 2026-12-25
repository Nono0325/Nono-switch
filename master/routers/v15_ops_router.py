# ==============================================================================
#  Rack Master v15 - AIOps 主動告警與自癒、AirPlay 延遲微調、跨裝置剪貼簿、
#                    本地文件 RAG 知識庫與 OKX 量化風控回測模組
# ==============================================================================

import asyncio
import json
import math
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

ALERTS_CFG_KEY = "rack_v15_alerts_cfg_v1"
ALERTS_LOG_KEY = "rack_v15_alerts_log_v1"
CLIPBOARD_KEY = "rack_v15_clipboard_v1"
RAG_DOCS_KEY = "rack_v15_rag_docs_v1"
QUANT_GUARD_KEY = "rack_v15_quant_guard_v1"

DEFAULT_ALERTS_CFG = {
    "discord_webhook": "",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "nest_mini_tts": True,
    "gpu_temp_threshold": 85,
    "disk_pct_threshold": 90,
    "auto_heal_aircast": True,
    "auto_heal_discord_bot": True,
}

DEFAULT_QUANT_GUARD = {
    "enabled": True,
    "daily_max_loss_pct": 3.0,
    "auto_pause_on_breach": True,
    "daily_report_hour": "08:30",
    "last_breach_ts": 0,
}


def _load_json_meta(db, key: str, default: Any):
    raw = db.get_meta(key)
    if not raw:
        return json.loads(json.dumps(default))
    try:
        val = json.loads(raw)
        if isinstance(default, dict) and isinstance(val, dict):
            merged = dict(default)
            merged.update(val)
            return merged
        if isinstance(default, list) and isinstance(val, list):
            return val
        return val
    except Exception:
        return json.loads(json.dumps(default))


def _save_json_meta(db, key: str, value: Any):
    db.set_meta(key, json.dumps(value, ensure_ascii=False))


def _http_post_json(url: str, payload: dict, timeout: int = 8) -> tuple:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "RackMaster-v15/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")[:200]
    except Exception as e:
        return 0, str(e)


def _dispatch_alert_sync(listener, title: str, message: str, level: str = "info") -> Dict[str, Any]:
    cfg = _load_json_meta(listener.db, ALERTS_CFG_KEY, DEFAULT_ALERTS_CFG)
    channels: Dict[str, str] = {}

    # 1. Discord Webhook
    wh = str(cfg.get("discord_webhook") or "").strip()
    if wh.startswith("https://discord.com/api/webhooks/") or wh.startswith("https://discordapp.com/api/webhooks/"):
        tag = {"crit": "[緊急]", "warn": "[警告]", "ok": "[恢復]"}.get(level, "[通知]")
        st, _ = _http_post_json(wh, {"content": f"**{tag} {title}**\n{message}"})
        channels["discord"] = "ok" if 200 <= st < 300 else f"err:{st}"

    # 2. Telegram Bot
    tg_tok = str(cfg.get("telegram_bot_token") or "").strip()
    tg_chat = str(cfg.get("telegram_chat_id") or "").strip()
    if tg_tok and tg_chat:
        tg_url = f"https://api.telegram.org/bot{tg_tok}/sendMessage"
        st, _ = _http_post_json(tg_url, {"chat_id": tg_chat, "text": f"[{title}]\n{message}"})
        channels["telegram"] = "ok" if 200 <= st < 300 else f"err:{st}"

    # 3. Nest Mini TTS (local Cast announcer if available)
    if cfg.get("nest_mini_tts") and hasattr(listener, "speaker_bridge"):
        try:
            listener.speaker_bridge.announce_tts(f"{title}。{message[:80]}")
            channels["nest_mini"] = "ok"
        except Exception as e:
            channels["nest_mini"] = f"skip:{str(e)[:40]}"

    logs = _load_json_meta(listener.db, ALERTS_LOG_KEY, [])
    entry = {
        "id": uuid.uuid4().hex[:8],
        "ts": int(time.time()),
        "level": level,
        "title": title[:80],
        "message": message[:300],
        "channels": channels,
    }
    logs.insert(0, entry)
    _save_json_meta(listener.db, ALERTS_LOG_KEY, logs[:60])
    return entry


def _read_aircast_state() -> Dict[str, Any]:
    xml_path = "/etc/aircast.xml"
    state = {
        "available": os.path.isfile(xml_path),
        "codec": "wav",
        "rtp_ms": 250,
        "http_ms": 750,
        "drift": True,
        "service_active": False,
    }
    if os.name != "nt":
        try:
            r = subprocess.run(["systemctl", "is-active", "aircast.service"], capture_output=True, text=True, timeout=3)
            state["service_active"] = (r.stdout.strip() == "active")
        except Exception:
            pass
    if os.path.isfile(xml_path):
        try:
            tree = ET.parse(xml_path)
            common = tree.getroot().find("common")
            if common is not None:
                c = common.findtext("codec")
                if c:
                    state["codec"] = c.strip()
                lat = (common.findtext("latency") or "").strip()
                if ":" in lat:
                    parts = lat.split(":")
                    if parts[0].isdigit():
                        state["rtp_ms"] = int(parts[0])
                    if parts[1].isdigit():
                        state["http_ms"] = int(parts[1])
                dr = (common.findtext("drift") or "").strip()
                if dr in ("0", "1"):
                    state["drift"] = (dr == "1")
        except Exception:
            pass
    return state


def _chunk_text(text: str, size: int = 420, overlap: int = 60) -> List[str]:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return []
    chunks = []
    pos = 0
    while pos < len(clean):
        chunks.append(clean[pos:pos + size])
        if pos + size >= len(clean):
            break
        pos += max(1, size - overlap)
    return chunks[:40]


def _score_chunk(query: str, chunk: str) -> float:
    q = query.lower().strip()
    c = chunk.lower()
    if not q or not c:
        return 0.0
    # Bilingual token matching (English words + CJK bigrams)
    words = [w for w in re.findall(r"[a-z0-9_]{2,}", q)]
    cjk = re.findall(r"[\u4e00-\u9fff]", q)
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)] if len(cjk) >= 2 else cjk
    terms = list(dict.fromkeys(words + bigrams))
    if not terms:
        return 1.0 if q in c else 0.0
    hits = sum(1 for t in terms if t in c)
    return hits / len(terms)


def _run_okx_grid_backtest(symbol: str, days: int, grids: int, range_pct: float, capital_usdt: float) -> Dict[str, Any]:
    inst = re.sub(r"[^A-Z0-9\-]", "", (symbol or "BTC-USDT").upper())
    if "-" not in inst:
        inst = f"{inst}-USDT"
    limit = max(48, min(300, int(days) * 24))
    url = f"https://www.okx.com/api/v5/market/candles?instId={urllib.parse.quote(inst)}&bar=1H&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "RackMaster-v15/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    rows = raw.get("data") or []
    if len(rows) < 24:
        raise ValueError(f"OKX 無法取得足夠的 {inst} 歷史 K 線資料")
    # OKX returns newest first; reverse to chronological order
    closes = [float(r[4]) for r in reversed(rows)]
    start_p = closes[0]
    end_p = closes[-1]
    lower = start_p * (1.0 - range_pct / 100.0)
    upper = start_p * (1.0 + range_pct / 100.0)
    step = (upper - lower) / max(2, grids)
    fee = 0.001  # 0.1% spot taker/maker conservative estimate

    # Deterministic grid simulation
    cash = capital_usdt * 0.5
    coin = (capital_usdt * 0.5) / start_p
    last_lvl = int((start_p - lower) / step)
    trades = 0
    peak_eq = capital_usdt
    max_dd = 0.0
    order_usdt = (capital_usdt * 0.5) / max(2, grids // 2)

    for p in closes[1:]:
        eq = cash + coin * p
        if eq > peak_eq:
            peak_eq = eq
        dd = (peak_eq - eq) / peak_eq * 100.0 if peak_eq > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

        if p < lower or p > upper:
            continue
        lvl = int((p - lower) / step)
        if lvl < last_lvl:
            steps_down = min(last_lvl - lvl, 3)
            for _ in range(steps_down):
                if cash >= order_usdt:
                    cash -= order_usdt
                    coin += (order_usdt * (1.0 - fee)) / p
                    trades += 1
            last_lvl = lvl
        elif lvl > last_lvl:
            steps_up = min(lvl - last_lvl, 3)
            for _ in range(steps_up):
                sell_coin = order_usdt / p
                if coin >= sell_coin:
                    coin -= sell_coin
                    cash += order_usdt * (1.0 - fee)
                    trades += 1
            last_lvl = lvl

    final_eq = cash + coin * end_p
    ret_pct = (final_eq - capital_usdt) / capital_usdt * 100.0
    actual_days = max(1.0, len(closes) / 24.0)
    apr_pct = ret_pct * (365.0 / actual_days)
    bh_pct = (end_p - start_p) / start_p * 100.0

    return {
        "symbol": inst,
        "candles": len(closes),
        "days": round(actual_days, 1),
        "start_price": round(start_p, 4),
        "end_price": round(end_p, 4),
        "lower_bound": round(lower, 4),
        "upper_bound": round(upper, 4),
        "grids": grids,
        "capital_usdt": round(capital_usdt, 2),
        "final_equity_usdt": round(final_eq, 2),
        "return_pct": round(ret_pct, 2),
        "annualized_pct": round(apr_pct, 1),
        "max_drawdown_pct": round(max_dd, 2),
        "buy_hold_pct": round(bh_pct, 2),
        "grid_trades": trades,
    }


def create_v15_ops_router(listener) -> APIRouter:
    router = APIRouter(tags=["V15OpsHub"])

    # ── 1. AIOps 主動告警與自癒 ──────────────────────────────────────────────
    @router.get("/api/v15/alerts/config")
    def get_alerts_config():
        cfg = _load_json_meta(listener.db, ALERTS_CFG_KEY, DEFAULT_ALERTS_CFG)
        masked = dict(cfg)
        if masked.get("telegram_bot_token"):
            masked["telegram_bot_token_set"] = True
            masked["telegram_bot_token"] = "***" + str(masked["telegram_bot_token"])[-6:]
        else:
            masked["telegram_bot_token_set"] = False
        return masked

    @router.post("/api/v15/alerts/config")
    def save_alerts_config(payload: dict = None):
        p = payload or {}
        cur = _load_json_meta(listener.db, ALERTS_CFG_KEY, DEFAULT_ALERTS_CFG)
        if "discord_webhook" in p:
            cur["discord_webhook"] = str(p.get("discord_webhook") or "").strip()[:300]
        if "telegram_bot_token" in p and not str(p.get("telegram_bot_token") or "").startswith("***"):
            cur["telegram_bot_token"] = str(p.get("telegram_bot_token") or "").strip()[:120]
        if "telegram_chat_id" in p:
            cur["telegram_chat_id"] = str(p.get("telegram_chat_id") or "").strip()[:64]
        if "nest_mini_tts" in p:
            cur["nest_mini_tts"] = bool(p.get("nest_mini_tts"))
        if "gpu_temp_threshold" in p:
            cur["gpu_temp_threshold"] = max(60, min(98, int(p.get("gpu_temp_threshold") or 85)))
        if "disk_pct_threshold" in p:
            cur["disk_pct_threshold"] = max(70, min(98, int(p.get("disk_pct_threshold") or 90)))
        if "auto_heal_aircast" in p:
            cur["auto_heal_aircast"] = bool(p.get("auto_heal_aircast"))
        if "auto_heal_discord_bot" in p:
            cur["auto_heal_discord_bot"] = bool(p.get("auto_heal_discord_bot"))
        _save_json_meta(listener.db, ALERTS_CFG_KEY, cur)
        return {"status": "ok"}

    @router.get("/api/v15/alerts/history")
    def get_alerts_history():
        return {"items": _load_json_meta(listener.db, ALERTS_LOG_KEY, [])}

    @router.post("/api/v15/alerts/test")
    async def test_alert_dispatch():
        entry = await asyncio.to_thread(
            _dispatch_alert_sync,
            listener,
            "Rack Master v15 告警測試",
            "多通道主動推播與自癒巡檢引擎連線正常。",
            "info",
        )
        return {"status": "ok", "entry": entry}

    @router.post("/api/v15/auto-heal/run")
    async def run_auto_heal_now():
        cfg = _load_json_meta(listener.db, ALERTS_CFG_KEY, DEFAULT_ALERTS_CFG)
        actions: List[str] = []
        issues: List[str] = []

        # Check local snapshot (GPU temp & Disk usage)
        snap = await listener.get_latest_snapshot()
        nodes = (snap or {}).get("nodes") or {}
        gpu_th = int(cfg.get("gpu_temp_threshold") or 85)
        disk_th = int(cfg.get("disk_pct_threshold") or 90)
        for nid, nd in nodes.items():
            if not isinstance(nd, dict):
                continue
            gpu_t = nd.get("gpu_temp") or (nd.get("gpu") or {}).get("temp") or 0
            if isinstance(gpu_t, (int, float)) and gpu_t >= gpu_th:
                issues.append(f"{nid} GPU 溫度過高 ({gpu_t:.0f}°C >= {gpu_th}°C)")
            disk_p = nd.get("disk_percent") or (nd.get("disk") or {}).get("percent") or 0
            if isinstance(disk_p, (int, float)) and disk_p >= disk_th:
                issues.append(f"{nid} 磁碟空間不足 ({disk_p:.0f}% >= {disk_th}%)")

        # Check & auto-heal AirPlay aircast.service on Linux master
        if cfg.get("auto_heal_aircast") and os.name != "nt" and os.path.isfile("/etc/systemd/system/aircast.service"):
            st = _read_aircast_state()
            if not st["service_active"]:
                try:
                    r = subprocess.run(["sudo", "-n", "systemctl", "restart", "aircast.service"], capture_output=True, text=True, timeout=8)
                    if r.returncode == 0:
                        actions.append("偵測到 AirPlay (aircast) 停止，已自動重啟恢復")
                    else:
                        issues.append(f"AirPlay (aircast) 停止且自動重啟失敗：{r.stderr.strip()[:60]}")
                except Exception as e:
                    issues.append(f"AirPlay 自動重啟異常：{e}")

        if issues or actions:
            summary = "；".join(actions + issues)
            lvl = "warn" if issues else "ok"
            await asyncio.to_thread(_dispatch_alert_sync, listener, "AIOps 自動巡檢報告", summary, lvl)

        return {"status": "ok", "checked_nodes": len(nodes), "actions": actions, "issues": issues}

    # ── 2. AirPlay 延遲與編碼即時微調 ────────────────────────────────────────
    @router.get("/api/v15/airplay/latency")
    def get_airplay_latency():
        return _read_aircast_state()

    @router.post("/api/v15/airplay/latency")
    def update_airplay_latency(payload: dict = None):
        p = payload or {}
        codec = str(p.get("codec") or "wav").strip().lower()
        if codec not in ("wav", "mp3:320", "flac"):
            raise HTTPException(status_code=400, detail="不支援的編碼格式（僅支援 wav / mp3:320 / flac）")
        rtp_ms = max(100, min(1000, int(p.get("rtp_ms") or 250)))
        http_ms = max(200, min(2500, int(p.get("http_ms") or 750)))
        drift = "1" if p.get("drift", True) else "0"

        helper = "/usr/local/sbin/rack-aircast-tune.sh"
        if os.name == "nt" or not os.path.isfile(helper):
            raise HTTPException(status_code=501, detail="目前主機未安裝 Pi 4 AirPlay 調校工具 (/usr/local/sbin/rack-aircast-tune.sh)")

        r = subprocess.run(
            ["sudo", "-n", helper, codec, str(rtp_ms), str(http_ms), drift],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if r.returncode != 0:
            raise HTTPException(status_code=500, detail=f"套用失敗：{r.stderr.strip() or r.stdout.strip()}")
        return {"status": "ok", **_read_aircast_state()}

    # ── 3. 跨裝置剪貼簿與快傳區 ──────────────────────────────────────────────
    @router.get("/api/v15/clipboard")
    def list_clipboard():
        return {"items": _load_json_meta(listener.db, CLIPBOARD_KEY, [])}

    @router.post("/api/v15/clipboard")
    def add_clipboard_item(payload: dict = None):
        p = payload or {}
        text = str(p.get("text") or "").strip()
        file_name = str(p.get("file_name") or "").strip()[:120]
        file_b64 = str(p.get("file_b64") or "").strip()
        file_mime = str(p.get("file_mime") or "application/octet-stream").strip()[:80]
        device = str(p.get("device") or "網頁端").strip()[:40]

        if not text and not file_b64:
            raise HTTPException(status_code=400, detail="請輸入文字內容或選擇檔案")
        if len(text) > 50000:
            raise HTTPException(status_code=400, detail="文字內容不可超過 50,000 字元")
        if len(file_b64) > 5_500_000:
            raise HTTPException(status_code=400, detail="單檔快傳上限為 4 MB")

        item = {
            "id": uuid.uuid4().hex[:10],
            "ts": int(time.time()),
            "device": device,
            "kind": "file" if file_b64 else "text",
            "text": text,
            "file_name": file_name,
            "file_mime": file_mime,
            "file_b64": file_b64,
        }
        items = _load_json_meta(listener.db, CLIPBOARD_KEY, [])
        items.insert(0, item)
        _save_json_meta(listener.db, CLIPBOARD_KEY, items[:25])
        return {"status": "ok", "item": item}

    @router.delete("/api/v15/clipboard/{item_id}")
    def delete_clipboard_item(item_id: str):
        items = _load_json_meta(listener.db, CLIPBOARD_KEY, [])
        new_items = [x for x in items if x.get("id") != item_id]
        _save_json_meta(listener.db, CLIPBOARD_KEY, new_items)
        return {"status": "ok", "count": len(new_items)}

    # ── 4. 本地文件 RAG 輕量知識庫 ───────────────────────────────────────────
    @router.get("/api/v15/rag/docs")
    def list_rag_docs():
        docs = _load_json_meta(listener.db, RAG_DOCS_KEY, [])
        return {
            "docs": [
                {
                    "id": d.get("id"),
                    "title": d.get("title"),
                    "chunks": len(d.get("chunks") or []),
                    "chars": d.get("chars", 0),
                    "ts": d.get("ts", 0),
                }
                for d in docs
            ]
        }

    @router.post("/api/v15/rag/docs")
    def add_rag_doc(payload: dict = None):
        p = payload or {}
        title = str(p.get("title") or "未命名文件").strip()[:100]
        content = str(p.get("content") or "").strip()
        if len(content) < 10:
            raise HTTPException(status_code=400, detail="文件內容至少需要 10 個字元")
        if len(content) > 200_000:
            content = content[:200_000]
        chunks = _chunk_text(content)
        doc = {
            "id": uuid.uuid4().hex[:10],
            "title": title,
            "chars": len(content),
            "chunks": chunks,
            "ts": int(time.time()),
        }
        docs = _load_json_meta(listener.db, RAG_DOCS_KEY, [])
        docs.insert(0, doc)
        _save_json_meta(listener.db, RAG_DOCS_KEY, docs[:40])
        return {"status": "ok", "id": doc["id"], "chunks": len(chunks)}

    @router.delete("/api/v15/rag/docs/{doc_id}")
    def delete_rag_doc(doc_id: str):
        docs = _load_json_meta(listener.db, RAG_DOCS_KEY, [])
        docs = [d for d in docs if d.get("id") != doc_id]
        _save_json_meta(listener.db, RAG_DOCS_KEY, docs)
        return {"status": "ok"}

    @router.post("/api/v15/rag/ask")
    async def ask_rag(payload: dict = None):
        p = payload or {}
        question = str(p.get("question") or "").strip()
        model = str(p.get("model") or "").strip()
        if not question:
            raise HTTPException(status_code=400, detail="請輸入問題")

        docs = _load_json_meta(listener.db, RAG_DOCS_KEY, [])
        scored = []
        for d in docs:
            for ch in (d.get("chunks") or []):
                sc = _score_chunk(question, ch)
                if sc > 0:
                    scored.append((sc, d.get("title", "文件"), ch))
        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:4]

        if not top:
            return {
                "answer": "目前知識庫中找不到與此問題相關的段落，請先匯入筆記或文件。",
                "sources": [],
                "used_model": "retrieval-only",
            }

        context_str = "\n\n".join(f"【來源：{t}】\n{c}" for _, t, c in top)
        sources = [{"title": t, "score": round(s, 2), "excerpt": c[:140]} for s, t, c in top]

        # Try answering via local Ollama Compute Pool if available
        answer = ""
        used_model = "local-extract"
        if hasattr(listener, "compute_pool") and listener.compute_pool:
            try:
                prompt = (
                    "請根據以下本地知識庫節錄，以精簡繁體中文直接回答問題；若資料不足請明確說明。\n\n"
                    f"{context_str}\n\n問題：{question}"
                )
                pool_res = await listener.compute_pool.generate_chat(
                    messages=[{"role": "user", "content": prompt}],
                    model=model or None,
                )
                if isinstance(pool_res, dict) and pool_res.get("content"):
                    answer = str(pool_res["content"]).strip()
                    used_model = str(pool_res.get("model") or model or "ollama-pool")
            except Exception:
                pass

        if not answer:
            answer = "已從本地知識庫檢索到最相關的段落（未指定或未連線本地模型，直接顯示原文重點）：\n\n" + context_str

        return {"answer": answer, "sources": sources, "used_model": used_model}

    # ── 5. OKX 量化風控熔斷與 30 天網格回測 ──────────────────────────────────
    @router.get("/api/v15/quant/risk-guard")
    def get_quant_risk_guard():
        return _load_json_meta(listener.db, QUANT_GUARD_KEY, DEFAULT_QUANT_GUARD)

    @router.post("/api/v15/quant/risk-guard")
    def save_quant_risk_guard(payload: dict = None):
        p = payload or {}
        cur = _load_json_meta(listener.db, QUANT_GUARD_KEY, DEFAULT_QUANT_GUARD)
        if "enabled" in p:
            cur["enabled"] = bool(p.get("enabled"))
        if "daily_max_loss_pct" in p:
            cur["daily_max_loss_pct"] = max(0.5, min(25.0, round(float(p.get("daily_max_loss_pct") or 3.0), 1)))
        if "auto_pause_on_breach" in p:
            cur["auto_pause_on_breach"] = bool(p.get("auto_pause_on_breach"))
        if "daily_report_hour" in p:
            cur["daily_report_hour"] = str(p.get("daily_report_hour") or "08:30")[:8]
        _save_json_meta(listener.db, QUANT_GUARD_KEY, cur)
        return {"status": "ok", **cur}

    @router.post("/api/v15/quant/backtest")
    async def run_quant_backtest(payload: dict = None):
        p = payload or {}
        symbol = str(p.get("symbol") or "BTC-USDT")
        days = max(3, min(12, int(p.get("days") or 10)))
        grids = max(4, min(60, int(p.get("grids") or 16)))
        range_pct = max(2.0, min(40.0, float(p.get("range_pct") or 10.0)))
        capital = max(50.0, min(1_000_000.0, float(p.get("capital_usdt") or 1000.0)))
        try:
            res = await asyncio.to_thread(_run_okx_grid_backtest, symbol, days, grids, range_pct, capital)
            return {"status": "ok", **res}
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"回測失敗：{e}")

    return router
