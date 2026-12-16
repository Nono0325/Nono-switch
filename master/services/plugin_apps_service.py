# ==============================================================================
#  Rack Master v11.1 - 原生輕量插件引擎 (P1 語音筆記 / P2 訂閱保固 / P3 網頁剪藏 / P4 網路診斷)
#  核心特性：
#    - 零額外容器常駐記憶體，直接以 SQLite WAL + 本地 Ollama 運行於 Pi 4 Master
#    - P1: 語音/逐字稿本地 AI 摘要 + 待辦提取 + 一鍵歸檔至課程講義庫
#    - P2: 個人訂閱/帳單/硬體保固管家 + 月/年支出統計 + 到期前 3 天自動告警推播
#    - P3: SSRF 防護網頁全文離線存檔 + 本地 AI 三句重點與自動標籤
#    - P4: 嚴格輸入白名單網路診斷 (Ping / DNS vs AdGuard / TCP Port / Traceroute / WoL)
# ==============================================================================

import os
import re
import html
import json
import time
import uuid
import socket
import shutil
import ipaddress
import platform
import asyncio
import logging
import subprocess
import urllib.parse
from datetime import datetime, date
from typing import Dict, Any, List, Optional, Tuple

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.PluginApps")

HOST_SAFE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


def _is_public_http_url(url: str) -> Tuple[bool, str]:
    """嚴格 SSRF 防護：僅允許公開網際網路 http/https 網址，阻擋內網/環回/Link-Local"""
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False, "網址格式無效"
    if parsed.scheme not in ("http", "https"):
        return False, "僅支援 http:// 或 https:// 網址"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain"):
        return False, "基於 SSRF 安全防護，禁止抓取本機位址"
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except Exception:
        return False, f"無法解析網域：{host}"
    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
                or ip_obj.is_unspecified
            ):
                return False, f"基於 SSRF 安全防護，禁止抓取私有或保留 IP ({ip_str})"
        except Exception:
            return False, "無效目標 IP"
    return True, ""


def _extract_readable_html(raw_html: str) -> Tuple[str, str]:
    """純標準庫輕量 HTML 正文提取（零額外依賴，快速乾淨）"""
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe|nav|footer|header)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<(br|p|div|li|h[1-6]|tr)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 2]
    text = "\n".join(lines)
    return title[:160], text[:45000]


def _send_wol(mac: str) -> bool:
    clean = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if len(clean) != 12:
        return False
    pkt = bytes.fromhex("FF" * 6 + clean * 16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(pkt, ("255.255.255.255", 9))
    return True


class PluginAppsService:
    """整合 P1 語音筆記、P2 訂閱保固管家、P3 AI 網頁剪藏與 P4 網路診斷四大原生插件"""

    def __init__(
        self,
        db: DatabaseManager,
        local_models=None,
        alert_service=None,
        courses_service=None,
        data_dir: Optional[str] = None,
    ):
        self.db = db
        self.local_models = local_models
        self.alerts = alert_service
        self.courses = courses_service
        self.data_dir = data_dir or getattr(db, "data_dir", os.path.join(os.path.dirname(__file__), "..", "data"))
        self.voice_dir = os.path.join(self.data_dir, "voice_notes")
        os.makedirs(self.voice_dir, exist_ok=True)
        self._last_sub_alert_day: str = ""
        self._ensure_tables()

    def _ensure_tables(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS plugin_voice_notes (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_filename TEXT DEFAULT '',
                    duration_hint TEXT DEFAULT '',
                    transcript TEXT DEFAULT '',
                    summary_md TEXT DEFAULT '',
                    todos_json TEXT DEFAULT '[]',
                    tags_json TEXT DEFAULT '[]',
                    ai_model TEXT DEFAULT '',
                    whisper_engine TEXT DEFAULT 'manual',
                    archived_course INTEGER DEFAULT 0,
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plugin_subscriptions (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'subscription',
                    category TEXT DEFAULT '軟體服務',
                    amount REAL NOT NULL DEFAULT 0.0,
                    currency TEXT DEFAULT 'TWD',
                    billing_cycle TEXT DEFAULT 'monthly',
                    next_due_date TEXT DEFAULT '',
                    remind_days INTEGER DEFAULT 3,
                    vendor TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    active INTEGER DEFAULT 1,
                    last_reminded_date TEXT DEFAULT '',
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plugin_web_clips (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    domain TEXT DEFAULT '',
                    title TEXT NOT NULL,
                    summary_md TEXT DEFAULT '',
                    content_text TEXT DEFAULT '',
                    tags_json TEXT DEFAULT '[]',
                    ai_model TEXT DEFAULT '',
                    is_read INTEGER DEFAULT 0,
                    is_favorite INTEGER DEFAULT 0,
                    created_ts REAL NOT NULL,
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plugin_wol_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    target_name TEXT DEFAULT '',
                    mac TEXT NOT NULL,
                    ok INTEGER DEFAULT 1
                );
                """
            )

    # ==========================================================================
    #  P1. 本地語音轉文字 & 上課／會議 AI 筆記
    # ==========================================================================
    def _try_transcribe_local_whisper(self, audio_path: str) -> Tuple[str, str]:
        """優先嘗試本機 faster-whisper / whisper CLI，無安裝時回傳提示讓使用者可直接貼逐字稿或補裝"""
        # 1. 嘗試 faster-whisper Python 套件
        try:
            from faster_whisper import WhisperModel  # type: ignore
            model = WhisperModel("small", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(audio_path, language="zh")
            text = "\n".join(s.text.strip() for s in segments if s.text and s.text.strip())
            if text.strip():
                return to_traditional_tw(text.strip()), "faster-whisper(small)"
        except Exception:
            pass

        # 2. 嘗試系統 whisper CLI
        whisper_bin = shutil.which("whisper")
        if whisper_bin:
            try:
                out_dir = os.path.dirname(audio_path)
                p = subprocess.run(
                    [whisper_bin, audio_path, "--model", "small", "--language", "Chinese", "--output_format", "txt", "--output_dir", out_dir],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=240,
                )
                txt_path = os.path.splitext(audio_path)[0] + ".txt"
                if p.returncode == 0 and os.path.exists(txt_path):
                    with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read().strip()
                    if txt:
                        return to_traditional_tw(txt), "whisper-cli(small)"
            except Exception:
                pass

        return "", "unavailable"

    async def _summarize_transcript_ai(self, title: str, transcript: str, model_selection: str = "") -> Dict[str, Any]:
        clean_t = (transcript or "").strip()
        if not clean_t:
            return {
                "summary_md": "尚未提供逐字稿內容，請編輯貼上或上傳音檔進行轉錄。",
                "todos": [],
                "tags": ["語音筆記"],
                "ai_model": "rule-fallback",
            }
        prompt = (
            "你是專業的繁體中文會議與課堂筆記整理專家。請將以下逐字稿整理成結構化筆記，並嚴格輸出 JSON：\n"
            '{"summary_md": "Markdown 格式重點整理（含核心結論、3-5 條條列重點）", "todos": ["待辦1", "待辦2"], "tags": ["標籤1", "標籤2"]}\n\n'
            f"標題：{title}\n逐字稿：\n{clean_t[:10000]}"
        )
        if self.local_models is not None:
            try:
                res = await self.local_models.generate_text(
                    prompt, selection=model_selection or "auto:fast", num_predict=700, num_ctx=4096, temperature=0.25, timeout=90.0
                )
                txt = res.get("text") or ""
                m = re.search(r"\{[\s\S]*\}", txt)
                if m:
                    obj = json.loads(m.group(0))
                    return {
                        "summary_md": to_traditional_tw(str(obj.get("summary_md") or txt)),
                        "todos": [to_traditional_tw(str(x)) for x in (obj.get("todos") or []) if str(x).strip()][:10],
                        "tags": [to_traditional_tw(str(x)) for x in (obj.get("tags") or []) if str(x).strip()][:6] or ["語音筆記"],
                        "ai_model": f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip(),
                    }
                if txt.strip():
                    return {
                        "summary_md": to_traditional_tw(txt.strip()),
                        "todos": [],
                        "tags": ["語音筆記"],
                        "ai_model": f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip(),
                    }
            except Exception as e:
                logger.debug(f"[P1 VoiceNotes] 本地 AI 摘要略過: {e}")

        # 離線保底結構化摘要
        preview = clean_t[:360] + ("..." if len(clean_t) > 360 else "")
        return {
            "summary_md": f"### 📝 {title} 逐字稿摘錄\n- 字數：約 {len(clean_t)} 字\n- 內容節錄：{preview}",
            "todos": [],
            "tags": ["語音筆記"],
            "ai_model": "rule-fallback",
        }

    def list_voice_notes(self, query: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        with self.db._lock, self.db._connect() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """SELECT * FROM plugin_voice_notes
                       WHERE title LIKE ? OR transcript LIKE ? OR summary_md LIKE ? OR tags_json LIKE ?
                       ORDER BY created_ts DESC LIMIT ?""",
                    (like, like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM plugin_voice_notes ORDER BY created_ts DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["todos"] = json.loads(d.pop("todos_json", "[]") or "[]")
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            d["archived_course"] = bool(d.get("archived_course"))
            out.append(d)
        return out

    async def create_voice_note(
        self,
        title: str,
        transcript: str = "",
        audio_bytes: Optional[bytes] = None,
        filename: str = "",
        model_selection: str = "",
    ) -> Dict[str, Any]:
        clean_title = (title or "").strip() or (os.path.splitext(filename)[0] if filename else f"語音筆記 {datetime.now().strftime('%m/%d %H:%M')}")
        nid = f"vn_{uuid.uuid4().hex[:10]}"
        engine = "manual"
        final_transcript = (transcript or "").strip()

        if audio_bytes:
            ext = os.path.splitext(filename or "audio.wav")[1].lower()
            if ext not in (".mp3", ".wav", ".m4a", ".ogg", ".webm", ".mp4", ".flac"):
                ext = ".wav"
            save_path = os.path.join(self.voice_dir, f"{nid}{ext}")
            with open(save_path, "wb") as f:
                f.write(audio_bytes)
            if not final_transcript:
                loop = asyncio.get_running_loop()
                tr_txt, engine = await loop.run_in_executor(None, self._try_transcribe_local_whisper, save_path)
                if tr_txt:
                    final_transcript = tr_txt
                else:
                    final_transcript = (
                        f"（音檔 `{filename}` 已安全存檔，主控目前未安裝本地 faster-whisper 套件；"
                        "您可直接貼入逐字稿點擊「AI 重新整理」，或在 AGX 安裝 faster-whisper 啟用全自動語音轉錄）"
                    )

        ai_res = await self._summarize_transcript_ai(clean_title, final_transcript, model_selection=model_selection)
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO plugin_voice_notes
                   (id, title, source_filename, transcript, summary_md, todos_json, tags_json, ai_model, whisper_engine, archived_course, created_ts, updated_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                (
                    nid, clean_title[:120], filename[:120], final_transcript,
                    ai_res["summary_md"], json.dumps(ai_res["todos"], ensure_ascii=False),
                    json.dumps(ai_res["tags"], ensure_ascii=False), ai_res["ai_model"],
                    engine, now, now,
                ),
            )
        return self.get_voice_note(nid)

    def get_voice_note(self, note_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM plugin_voice_notes WHERE id = ?", (note_id,)).fetchone()
        if not row:
            raise KeyError(f"找不到語音筆記：{note_id}")
        d = dict(row)
        d["todos"] = json.loads(d.pop("todos_json", "[]") or "[]")
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["archived_course"] = bool(d.get("archived_course"))
        return d

    async def resummarize_voice_note(self, note_id: str, transcript: Optional[str] = None, title: Optional[str] = None, model_selection: str = "") -> Dict[str, Any]:
        cur = self.get_voice_note(note_id)
        new_title = (title or cur["title"]).strip()
        new_tr = cur["transcript"] if transcript is None else transcript.strip()
        ai_res = await self._summarize_transcript_ai(new_title, new_tr, model_selection=model_selection)
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """UPDATE plugin_voice_notes
                   SET title = ?, transcript = ?, summary_md = ?, todos_json = ?, tags_json = ?, ai_model = ?, updated_ts = ?
                   WHERE id = ?""",
                (
                    new_title, new_tr, ai_res["summary_md"],
                    json.dumps(ai_res["todos"], ensure_ascii=False),
                    json.dumps(ai_res["tags"], ensure_ascii=False),
                    ai_res["ai_model"], time.time(), note_id,
                ),
            )
        return self.get_voice_note(note_id)

    def delete_voice_note(self, note_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute("DELETE FROM plugin_voice_notes WHERE id = ?", (note_id,))
        if cur.rowcount == 0:
            raise KeyError(f"找不到語音筆記：{note_id}")
        return {"status": "deleted", "id": note_id}

    # ==========================================================================
    #  P2. 個人訂閱、帳單與硬體保固管家
    # ==========================================================================
    def _calc_monthly_twd(self, amount: float, currency: str, cycle: str) -> float:
        fx = {"TWD": 1.0, "USD": 32.5, "JPY": 0.22, "EUR": 35.0}.get((currency or "TWD").upper(), 1.0)
        twd = float(amount or 0.0) * fx
        c = (cycle or "monthly").lower()
        if c == "yearly":
            return twd / 12.0
        if c == "quarterly":
            return twd / 3.0
        if c == "one_time":
            return 0.0
        return twd

    def _days_until(self, due_str: str) -> Optional[int]:
        if not due_str:
            return None
        try:
            d = datetime.strptime(due_str.strip()[:10], "%Y-%m-%d").date()
            return (d - date.today()).days
        except Exception:
            return None

    def list_subscriptions(self) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM plugin_subscriptions ORDER BY active DESC, next_due_date ASC, created_ts DESC").fetchall()
        items = []
        monthly_twd = 0.0
        upcoming_cnt = 0
        for r in rows:
            d = dict(r)
            d["active"] = bool(d.get("active"))
            days_left = self._days_until(d.get("next_due_date", ""))
            d["days_left"] = days_left
            d["monthly_twd"] = round(self._calc_monthly_twd(d["amount"], d["currency"], d["billing_cycle"]), 1)
            if d["active"]:
                if d["kind"] == "subscription":
                    monthly_twd += d["monthly_twd"]
                if days_left is not None and days_left <= int(d.get("remind_days") or 3):
                    upcoming_cnt += 1
            items.append(d)
        return {
            "items": items,
            "summary": {
                "total_count": len(items),
                "active_subscriptions": sum(1 for i in items if i["active"] and i["kind"] == "subscription"),
                "warranties": sum(1 for i in items if i["kind"] == "warranty"),
                "monthly_twd": round(monthly_twd, 0),
                "yearly_twd": round(monthly_twd * 12.0, 0),
                "upcoming_due_count": upcoming_cnt,
            },
        }

    def upsert_subscription(self, payload: Dict[str, Any], item_id: Optional[str] = None) -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("請填寫項目名稱")
        kind = str(payload.get("kind") or "subscription").strip().lower()
        if kind not in ("subscription", "warranty"):
            kind = "subscription"
        cycle = str(payload.get("billing_cycle") or ("one_time" if kind == "warranty" else "monthly")).strip().lower()
        if cycle not in ("monthly", "quarterly", "yearly", "one_time"):
            cycle = "monthly"
        due = str(payload.get("next_due_date") or "").strip()[:10]
        if due and not re.match(r"^\d{4}-\d{2}-\d{2}$", due):
            raise ValueError("日期格式需為 YYYY-MM-DD")
        now = time.time()
        sid = item_id or f"sub_{uuid.uuid4().hex[:10]}"
        with self.db._lock, self.db._connect() as conn:
            exists = conn.execute("SELECT id FROM plugin_subscriptions WHERE id = ?", (sid,)).fetchone()
            if exists:
                conn.execute(
                    """UPDATE plugin_subscriptions
                       SET name=?, kind=?, category=?, amount=?, currency=?, billing_cycle=?,
                           next_due_date=?, remind_days=?, vendor=?, notes=?, active=?, updated_ts=?
                       WHERE id=?""",
                    (
                        name[:80], kind, str(payload.get("category") or "軟體服務")[:40],
                        float(payload.get("amount") or 0.0), str(payload.get("currency") or "TWD").upper()[:6],
                        cycle, due, max(0, min(90, int(payload.get("remind_days") if payload.get("remind_days") is not None else 3))),
                        str(payload.get("vendor") or "")[:60], str(payload.get("notes") or "")[:300],
                        1 if payload.get("active", True) else 0, now, sid,
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO plugin_subscriptions
                       (id, name, kind, category, amount, currency, billing_cycle, next_due_date, remind_days, vendor, notes, active, created_ts, updated_ts)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        sid, name[:80], kind, str(payload.get("category") or "軟體服務")[:40],
                        float(payload.get("amount") or 0.0), str(payload.get("currency") or "TWD").upper()[:6],
                        cycle, due, max(0, min(90, int(payload.get("remind_days") if payload.get("remind_days") is not None else 3))),
                        str(payload.get("vendor") or "")[:60], str(payload.get("notes") or "")[:300],
                        1 if payload.get("active", True) else 0, now, now,
                    ),
                )
        return self.list_subscriptions()

    def delete_subscription(self, item_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute("DELETE FROM plugin_subscriptions WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise KeyError("找不到該筆訂閱或保固紀錄")
        return self.list_subscriptions()

    def check_subscription_reminders(self) -> int:
        """每日自動檢查即將到期之訂閱或硬體保固，透過 AlertService 推播提醒"""
        today = date.today().isoformat()
        if self._last_sub_alert_day == today:
            return 0
        self._last_sub_alert_day = today
        data = self.list_subscriptions()
        sent = 0
        for it in data["items"]:
            if not it["active"]:
                continue
            dl = it.get("days_left")
            if dl is None or dl < 0 or dl > int(it.get("remind_days") or 3):
                continue
            if it.get("last_reminded_date") == today:
                continue
            label = "硬體保固到期" if it["kind"] == "warranty" else "訂閱即將扣款"
            msg = f"{it['name']} 將於 {it['next_due_date']}（剩 {dl} 天）到期／扣款，金額 {it['amount']} {it['currency']}。"
            if self.alerts:
                try:
                    for ch in self.alerts.list_channels(include_secrets=True):
                        if ch.get("enabled"):
                            self.alerts.send_via_channel(ch, f"📦 {label}提醒：{it['name']}", msg)
                except Exception:
                    pass
            with self.db._lock, self.db._connect() as conn:
                conn.execute("UPDATE plugin_subscriptions SET last_reminded_date = ? WHERE id = ?", (today, it["id"]))
            sent += 1
        return sent

    # ==========================================================================
    #  P3. AI 網頁剪藏與稍後閱讀知識庫 (SSRF 防護)
    # ==========================================================================
    def list_web_clips(self, query: str = "", tag: str = "", only_unread: bool = False, only_fav: bool = False) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if query.strip():
            like = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR summary_md LIKE ? OR content_text LIKE ? OR tags_json LIKE ?)")
            params.extend([like, like, like, like])
        if tag.strip():
            clauses.append("tags_json LIKE ?")
            params.append(f"%{tag.strip()}%")
        if only_unread:
            clauses.append("is_read = 0")
        if only_fav:
            clauses.append("is_favorite = 1")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM plugin_web_clips {where} ORDER BY is_favorite DESC, created_ts DESC LIMIT 100",
                params,
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            d["is_read"] = bool(d.get("is_read"))
            d["is_favorite"] = bool(d.get("is_favorite"))
            out.append(d)
        return out

    async def clip_url(self, url: str, custom_title: str = "", model_selection: str = "") -> Dict[str, Any]:
        clean_url = (url or "").strip()
        ok, err = _is_public_http_url(clean_url)
        if not ok:
            raise ValueError(err)

        parsed = urllib.parse.urlparse(clean_url)
        domain = (parsed.hostname or "").lower()

        headers = {"User-Agent": "Mozilla/5.0 (compatible; RackMasterClipper/11.1)"}
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, max_redirects=4) as client:
            resp = await client.get(clean_url, headers=headers)
            resp.raise_for_status()
            # 重導向後再次驗證最終落地 URL 防 SSRF 繞過
            ok2, err2 = _is_public_http_url(str(resp.url))
            if not ok2:
                raise ValueError(err2)
            raw_html = resp.text[:400000]

        parsed_title, text_body = _extract_readable_html(raw_html)
        final_title = (custom_title or parsed_title or domain or clean_url)[:160]

        summary_md = ""
        tags: List[str] = [domain.split(".")[0] if domain else "網頁"]
        ai_model = "rule-fallback"

        if self.local_models is not None and text_body:
            prompt = (
                "請閱讀以下網頁文章內容，並用【台灣繁體中文】嚴格輸出 JSON：\n"
                '{"summary_md": "3 句精煉核心重點（條列）", "tags": ["標籤1", "標籤2", "標籤3"]}\n\n'
                f"標題：{final_title}\n網址：{clean_url}\n內文：\n{text_body[:8000]}"
            )
            try:
                res = await self.local_models.generate_text(
                    prompt, selection=model_selection or "auto:fast", num_predict=450, num_ctx=4096, temperature=0.2, timeout=75.0
                )
                raw_ai = res.get("text") or ""
                m = re.search(r"\{[\s\S]*\}", raw_ai)
                if m:
                    obj = json.loads(m.group(0))
                    summary_md = to_traditional_tw(str(obj.get("summary_md") or ""))
                    ai_tags = [to_traditional_tw(str(x)) for x in (obj.get("tags") or []) if str(x).strip()]
                    if ai_tags:
                        tags = ai_tags[:5]
                    ai_model = f"{res.get('model', 'local')} ({res.get('node_name', '')})".strip()
            except Exception as e:
                logger.debug(f"[P3 WebClipper] AI 摘要略過: {e}")

        if not summary_md:
            snippet = text_body[:320] + ("..." if len(text_body) > 320 else "")
            summary_md = f"- 來源網域：`{domain}`\n- 離線存檔字數：{len(text_body)} 字\n- 摘錄：{snippet}"

        cid = f"clip_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO plugin_web_clips
                   (id, url, domain, title, summary_md, content_text, tags_json, ai_model, is_read, is_favorite, created_ts, updated_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)""",
                (cid, clean_url, domain, final_title, summary_md, text_body, json.dumps(tags, ensure_ascii=False), ai_model, now, now),
            )
        return self.get_web_clip(cid)

    def get_web_clip(self, clip_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM plugin_web_clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise KeyError("找不到該篇剪藏文章")
        d = dict(row)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["is_read"] = bool(d.get("is_read"))
        d["is_favorite"] = bool(d.get("is_favorite"))
        return d

    def update_web_clip(self, clip_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        cur = self.get_web_clip(clip_id)
        is_read = cur["is_read"] if "is_read" not in patch else bool(patch["is_read"])
        is_fav = cur["is_favorite"] if "is_favorite" not in patch else bool(patch["is_favorite"])
        title = str(patch.get("title") or cur["title"]).strip()[:160]
        tags = patch.get("tags", cur["tags"])
        if not isinstance(tags, list):
            tags = cur["tags"]
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "UPDATE plugin_web_clips SET title=?, tags_json=?, is_read=?, is_favorite=?, updated_ts=? WHERE id=?",
                (title, json.dumps(tags, ensure_ascii=False), 1 if is_read else 0, 1 if is_fav else 0, time.time(), clip_id),
            )
        return self.get_web_clip(clip_id)

    def delete_web_clip(self, clip_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute("DELETE FROM plugin_web_clips WHERE id = ?", (clip_id,))
        if cur.rowcount == 0:
            raise KeyError("找不到該篇剪藏文章")
        return {"status": "deleted", "id": clip_id}

    # ==========================================================================
    #  P4. 全屋網路診斷與區網測速工具箱 (嚴格參數驗證，零指令注入)
    # ==========================================================================
    def _validate_host(self, host: str) -> str:
        clean = (host or "").strip()
        if not clean or not HOST_SAFE_RE.match(clean):
            raise ValueError("目標主機格式不合法（僅允許 IP 或合法網域）")
        return clean

    def run_ping(self, host: str, count: int = 4) -> Dict[str, Any]:
        target = self._validate_host(host)
        cnt = max(1, min(8, int(count or 4)))
        is_win = platform.system().lower() == "windows"
        cmd = ["ping", "-n" if is_win else "-c", str(cnt), target]
        t0 = time.perf_counter()
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=15)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        out = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
        return {"ok": p.returncode == 0, "host": target, "count": cnt, "elapsed_ms": elapsed_ms, "output": out.strip()[:3000]}

    def run_port_scan(self, host: str, ports: List[int]) -> Dict[str, Any]:
        target = self._validate_host(host)
        clean_ports = sorted({max(1, min(65535, int(p))) for p in (ports or [22, 80, 443, 3000, 8080, 8123])})[:20]
        results = []
        for port in clean_ports:
            t0 = time.perf_counter()
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.0)
            try:
                rc = s.connect_ex((target, port))
                lat = round((time.perf_counter() - t0) * 1000.0, 1)
                results.append({"port": port, "open": rc == 0, "latency_ms": lat})
            except Exception as e:
                results.append({"port": port, "open": False, "error": str(e)})
            finally:
                s.close()
        return {"host": target, "results": results, "open_count": sum(1 for r in results if r.get("open"))}

    def run_dns_check(self, domain: str, dns_server: str = "") -> Dict[str, Any]:
        target = self._validate_host(domain)
        t0 = time.perf_counter()
        try:
            ips = sorted({info[4][0] for info in socket.getaddrinfo(target, None)})
            ok = True
            err = ""
        except Exception as e:
            ips = []
            ok = False
            err = str(e)
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        adguard_note = ""
        if dns_server:
            srv = self._validate_host(dns_server)
            ns_bin = shutil.which("nslookup") or shutil.which("dig")
            if ns_bin:
                try:
                    cmd = [ns_bin, target, srv] if "nslookup" in ns_bin else [ns_bin, f"@{srv}", "+short", target]
                    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=6)
                    adguard_note = (p.stdout or p.stderr or "").strip()[:800]
                except Exception as e:
                    adguard_note = str(e)
        ad_blocked = any(ip in ("0.0.0.0", "::") for ip in ips) or ("0.0.0.0" in adguard_note)
        return {
            "ok": ok,
            "domain": target,
            "resolved_ips": ips,
            "latency_ms": lat_ms,
            "ad_blocked": ad_blocked,
            "dns_server_output": adguard_note,
            "error": err,
        }

    def send_wol_and_log(self, mac: str, target_name: str = "") -> Dict[str, Any]:
        clean_mac = (mac or "").strip().upper()
        if not MAC_RE.match(clean_mac):
            raise ValueError("MAC 位址格式無效（範例：AA:BB:CC:DD:EE:FF）")
        ok = _send_wol(clean_mac)
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "INSERT INTO plugin_wol_logs (ts, target_name, mac, ok) VALUES (?, ?, ?, ?)",
                (time.time(), (target_name or clean_mac)[:60], clean_mac, 1 if ok else 0),
            )
            conn.execute("DELETE FROM plugin_wol_logs WHERE id NOT IN (SELECT id FROM plugin_wol_logs ORDER BY ts DESC LIMIT 30)")
        return {"ok": ok, "mac": clean_mac, "target_name": target_name or clean_mac, "logs": self.list_wol_logs()}

    def list_wol_logs(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM plugin_wol_logs ORDER BY ts DESC LIMIT 20").fetchall()
        return [dict(r) for r in rows]
