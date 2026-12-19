# ==============================================================================
#  Rack Master v2.0 - 每日國際新聞情報中心 (NewsService)
#  核心功能：
#    1. 100% 免費公開國際權威 RSS / Atom 非同步聚合 (BBC / NPR / CNBC / CoinDesk /
#       HackerNews / The Hacker News / 中央社 CNA)，免付費新聞 API Key
#    2. URL / 標題去重 + SQLite 30 天離線快取 + 分類/關鍵字搜尋 + 書籤收藏 + 自訂來源
#    3. 串接機櫃 Jetson AGX Xavier (Qwen2.5) 每日定時產出繁體中文「3 分鐘國際重點晨報」
#       (若 Xavier 處於夜間休眠，自動無縫啟用結構化頭條保底晨報)
#    4. 每日晨報自動推播至 Telegram / Discord / LINE，並支援複製交給 OpenClaw 深度追問
# ==============================================================================

import os
import re
import html
import time
import uuid
import hashlib
import asyncio
import logging
import datetime
import email.utils
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Dict, Any, List, Optional

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.News")

NEWS_CATEGORIES = {
    "world": {"label": "🌍 國際要聞", "color": "sky"},
    "finance": {"label": "💰 財經與加密", "color": "emerald"},
    "tech": {"label": "🤖 AI 與科技", "color": "indigo"},
    "security": {"label": "🛡️ 資安快報", "color": "rose"},
    "taiwan": {"label": "🇹🇼 台灣焦點", "color": "amber"},
}

BUILTIN_NEWS_SOURCES = [
    ("bbc_world", "BBC World News", "world", "https://feeds.bbci.co.uk/news/world/rss.xml", "en"),
    ("npr_world", "NPR World News", "world", "https://feeds.npr.org/1004/rss.xml", "en"),
    ("cna_world", "中央社 CNA 國際", "taiwan", "https://feeds.feedburner.com/rsscna/intworld", "zh-TW"),
    ("cna_finance", "中央社 CNA 財經", "finance", "https://feeds.feedburner.com/rsscna/finance", "zh-TW"),
    ("cna_tech", "中央社 CNA 科技", "tech", "https://feeds.feedburner.com/rsscna/technology", "zh-TW"),
    ("ithome_sec", "iThome 資安與科技", "security", "https://www.ithome.com.tw/rss", "zh-TW"),
    ("cnbc_finance", "CNBC Top Markets", "finance", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664", "en"),
    ("coindesk", "CoinDesk Crypto", "finance", "https://www.coindesk.com/arc/outboundfeeds/rss/", "en"),
    ("hn_front", "Hacker News Top", "tech", "https://hnrss.org/frontpage", "en"),
    ("ars_tech", "Ars Technica", "tech", "https://feeds.arstechnica.com/arstechnica/index", "en"),
    ("the_hacker_news", "The Hacker News 資安", "security", "https://feeds.feedburner.com/TheHackersNews", "en"),
]

RSS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux aarch64) RackMasterNews/2.0",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
}


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:280]


def _parse_pub_ts(raw_date: str) -> float:
    if not raw_date:
        return time.time()
    txt = raw_date.strip()
    try:
        dt = email.utils.parsedate_to_datetime(txt)
        return dt.timestamp()
    except Exception:
        pass
    try:
        # ISO 8601 (Atom)
        iso = txt.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(iso).timestamp()
    except Exception:
        return time.time()


def parse_rss_or_atom_xml(xml_text: str, source_id: str, source_name: str, category: str, limit: int = 12) -> List[Dict[str, Any]]:
    """純標準庫解析 RSS 2.0 與 Atom Feed，輸出統一文章格式"""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        # 嘗試去除 BOM 或前後雜訊
        idx = xml_text.find("<")
        if idx < 0:
            return []
        root = ET.fromstring(xml_text[idx:].strip())

    def _local_tag(el) -> str:
        return el.tag.split("}", 1)[-1].lower() if "}" in el.tag else el.tag.lower()

    def _child_text(parent, names: tuple) -> str:
        for ch in parent:
            if _local_tag(ch) in names and ch.text:
                return ch.text.strip()
        return ""

    articles: List[Dict[str, Any]] = []
    now = time.time()

    # RSS 2.0 <item> 或 Atom <entry>
    items = [el for el in root.iter() if _local_tag(el) in ("item", "entry")]
    for item in items[:limit]:
        title = _strip_html(_child_text(item, ("title",)))
        if not title:
            continue

        link = _child_text(item, ("link",))
        if not link:
            # Atom <link href="..."/>
            for ch in item:
                if _local_tag(ch) == "link" and ch.attrib.get("href"):
                    link = ch.attrib["href"].strip()
                    break
        if not link:
            continue

        summary = _strip_html(_child_text(item, ("description", "summary", "content")))
        pub_raw = _child_text(item, ("pubdate", "published", "updated", "date"))
        pub_ts = _parse_pub_ts(pub_raw)
        art_id = hashlib.sha256(f"{link}|{title[:60]}".encode("utf-8")).hexdigest()[:24]

        articles.append({
            "id": art_id,
            "source_id": source_id,
            "source_name": to_traditional_tw(source_name),
            "category": category,
            "title": to_traditional_tw(title)[:220],
            "link": link[:500],
            "summary": to_traditional_tw(summary),
            "published_ts": pub_ts,
            "fetched_ts": now,
        })
    return articles


class NewsService:
    """每日國際新聞聚合器 + AI 繁中晨報引擎"""

    def __init__(self, db: DatabaseManager, alert_service=None, compute_queue=None, local_models=None):
        self.db = db
        self.alerts = alert_service
        self.compute_queue = compute_queue
        self.local_models = local_models
        self.last_sync_ts: float = 0.0
        self._load_or_init_config()
        self._ensure_builtin_sources()
        self.normalize_stored_traditional()

    def normalize_stored_traditional(self) -> int:
        """將資料庫中既有新聞文章與 AI 晨報統一標準化為台灣繁體中文（冪等）"""
        updated = 0
        try:
            with self.db._lock, self.db._connect() as conn:
                for r in conn.execute("SELECT id, title, briefing_md FROM news_briefings").fetchall():
                    nt = to_traditional_tw(r["title"])
                    nb = to_traditional_tw(r["briefing_md"])
                    if nt != r["title"] or nb != r["briefing_md"]:
                        conn.execute(
                            "UPDATE news_briefings SET title = ?, briefing_md = ? WHERE id = ?",
                            (nt, nb, r["id"]),
                        )
                        updated += 1
                for r in conn.execute("SELECT id, title, summary FROM news_articles").fetchall():
                    nt = to_traditional_tw(r["title"])
                    ns = to_traditional_tw(r["summary"])
                    if nt != r["title"] or ns != r["summary"]:
                        conn.execute(
                            "UPDATE news_articles SET title = ?, summary = ? WHERE id = ?",
                            (nt, ns, r["id"]),
                        )
                        updated += 1
        except Exception as e:
            logger.warning(f"[News] 歷史繁體中文標準化略過: {e}")
        return updated

    def _default_config(self) -> Dict[str, Any]:
        return {
            "daily_briefing_enabled": True,
            "daily_briefing_time": "08:00",
            "briefing_model": "",
            "auto_sync_interval_mins": 60,
            "openclaw_url": os.environ.get("RACKMASTER_OPENCLAW_URL", "http://127.0.0.1:18789"),
            "last_briefing_date": "",
            "focus_keywords": "",
            "exclude_keywords": "",
            "custom_prompt": "",
        }

    def _load_or_init_config(self):
        stored = self.db.get_service_config("news", include_secrets=False)
        defaults = self._default_config()
        if not stored:
            self.cfg = defaults
            self.db.set_service_config("news", True, self.cfg, {})
        else:
            merged = dict(defaults)
            merged.update(stored)
            self.cfg = merged

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if "daily_briefing_enabled" in payload:
            self.cfg["daily_briefing_enabled"] = bool(payload["daily_briefing_enabled"])
        if "daily_briefing_time" in payload and payload["daily_briefing_time"]:
            self.cfg["daily_briefing_time"] = str(payload["daily_briefing_time"]).strip()[:5]
        if "briefing_model" in payload and payload["briefing_model"] is not None:
            self.cfg["briefing_model"] = str(payload["briefing_model"]).strip()[:120]
        if "auto_sync_interval_mins" in payload:
            self.cfg["auto_sync_interval_mins"] = max(15, min(720, int(payload["auto_sync_interval_mins"])))
        if "focus_keywords" in payload and payload["focus_keywords"] is not None:
            self.cfg["focus_keywords"] = str(payload["focus_keywords"]).strip()[:400]
        if "exclude_keywords" in payload and payload["exclude_keywords"] is not None:
            self.cfg["exclude_keywords"] = str(payload["exclude_keywords"]).strip()[:400]
        if "custom_prompt" in payload and payload["custom_prompt"] is not None:
            self.cfg["custom_prompt"] = str(payload["custom_prompt"]).strip()[:800]
        self.db.set_service_config("news", True, self.cfg, {})
        return self.get_overview()

    @staticmethod
    def _parse_kw_list(raw: str) -> List[str]:
        if not raw:
            return []
        parts = re.split(r"[,，、;\n]+", raw)
        return [p.strip().lower() for p in parts if p.strip()]

    def add_keyword_source(self, keyword: str, category: str = "tech", lang: str = "zh-TW") -> Dict[str, Any]:
        kw = (keyword or "").strip()
        if not kw or len(kw) > 80:
            raise ValueError("請輸入 1~80 字的追蹤關鍵字（例如：台積電、NVIDIA、台灣資安）")
        cat = category if category in NEWS_CATEGORIES else "tech"
        q = urllib.parse.quote(kw)
        if lang == "en":
            url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
            name = f"🔍 {kw} (EN)"
        else:
            url = f"https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
            name = f"🔍 {kw} (繁中)"
        return self.add_source({"name": name, "category": cat, "url": url, "lang": lang})

    def _ensure_builtin_sources(self):
        with self.db._lock, self.db._connect() as conn:
            for sid, name, cat, url, lang in BUILTIN_NEWS_SOURCES:
                conn.execute(
                    """INSERT OR IGNORE INTO news_sources (id, name, category, url, lang, enabled, builtin)
                       VALUES (?, ?, ?, ?, ?, 1, 1)""",
                    (sid, name, cat, url, lang),
                )

    # ------------------------------------------------------------------
    # Sources CRUD & Article Sync
    # ------------------------------------------------------------------
    def list_sources(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM news_sources ORDER BY builtin DESC, category ASC, name ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["enabled"] = bool(d["enabled"])
                d["builtin"] = bool(d["builtin"])
                out.append(d)
            return out

    def add_source(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        url = str(payload.get("url") or "").strip()
        category = str(payload.get("category") or "world").strip().lower()
        if category not in NEWS_CATEGORIES:
            category = "world"
        if not name or not url.startswith(("http://", "https://")):
            raise ValueError("請填寫來源名稱與合法的 http/https RSS 網址")
        sid = f"src_{uuid.uuid4().hex[:8]}"
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "INSERT INTO news_sources (id, name, category, url, lang, enabled, builtin) VALUES (?, ?, ?, ?, ?, 1, 0)",
                (sid, name, category, url, str(payload.get("lang") or "en")),
            )
        return {"status": "added", "id": sid, "sources": self.list_sources()}

    def toggle_source(self, source_id: str, enabled: bool) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            conn.execute("UPDATE news_sources SET enabled = ? WHERE id = ?", (1 if enabled else 0, source_id))
        return {"status": "updated", "sources": self.list_sources()}

    def delete_source(self, source_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            conn.execute("DELETE FROM news_sources WHERE id = ?", (source_id,))
        return {"status": "deleted", "sources": self.list_sources()}

    async def sync_all_sources(self, mock_xml_by_source: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """非同步平行抓取所有已啟用國際新聞 RSS 並去重寫入 SQLite"""
        sources = [s for s in self.list_sources() if s["enabled"]]
        fetched_total = 0
        ok_sources = 0
        errors = []

        async def _fetch_one(client: httpx.AsyncClient, src: Dict[str, Any]):
            if mock_xml_by_source and src["id"] in mock_xml_by_source:
                return src, parse_rss_or_atom_xml(mock_xml_by_source[src["id"]], src["id"], src["name"], src["category"])
            r = await client.get(src["url"], follow_redirects=True)
            r.raise_for_status()
            return src, parse_rss_or_atom_xml(r.text, src["id"], src["name"], src["category"])

        async with httpx.AsyncClient(timeout=10.0, headers=RSS_HEADERS) as client:
            tasks = [_fetch_one(client, s) for s in sources]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            for item in results:
                if isinstance(item, Exception):
                    errors.append(str(item)[:120])
                    continue
                src, arts = item
                ok_sources += 1
                for a in arts:
                    conn.execute(
                        """INSERT OR IGNORE INTO news_articles
                           (id, source_id, source_name, category, title, link, summary, published_ts, fetched_ts, bookmarked)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                        (a["id"], a["source_id"], a["source_name"], a["category"], a["title"], a["link"], a["summary"], a["published_ts"], a["fetched_ts"]),
                    )
                    fetched_total += 1
            # 清理超過 30 天未收藏舊新聞
            conn.execute("DELETE FROM news_articles WHERE bookmarked = 0 AND fetched_ts < ?", (now - 30 * 86400.0,))

        self.last_sync_ts = now
        return {
            "status": "synced",
            "sources_ok": ok_sources,
            "sources_total": len(sources),
            "articles_processed": fetched_total,
            "errors": errors[:5],
        }

    def list_articles(
        self,
        category: str = "all",
        query: str = "",
        bookmarked_only: bool = False,
        focus_only: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM news_articles WHERE 1=1"
        params: List[Any] = []
        if category and category != "all":
            sql += " AND category = ?"
            params.append(category)
        if bookmarked_only:
            sql += " AND bookmarked = 1"
        if query and query.strip():
            q = f"%{query.strip()}%"
            sql += " AND (title LIKE ? OR summary LIKE ? OR source_name LIKE ?)"
            params.extend([q, q, q])
        sql += " ORDER BY published_ts DESC LIMIT ?"
        fetch_limit = max(1, min(200, int(limit) * 2))
        params.append(fetch_limit)

        focus_kws = self._parse_kw_list(self.cfg.get("focus_keywords", ""))
        exclude_kws = self._parse_kw_list(self.cfg.get("exclude_keywords", ""))

        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["title"] = to_traditional_tw(d.get("title", ""))
                d["summary"] = to_traditional_tw(d.get("summary", ""))
                d["title_zh"] = to_traditional_tw(d.get("title_zh", "") or "")
                d["summary_zh"] = to_traditional_tw(d.get("summary_zh", "") or "")
                d["bookmarked"] = bool(d["bookmarked"])
                hay = f"{d['title']} {d['summary']} {d['title_zh']} {d['source_name']}".lower()
                if exclude_kws and not d["bookmarked"] and any(ek in hay for ek in exclude_kws):
                    continue
                matched = [fk for fk in focus_kws if fk in hay]
                d["matched_focus"] = matched
                if focus_only and not matched:
                    continue
                out.append(d)
                if len(out) >= max(1, min(120, int(limit))):
                    break
            return out

    def toggle_bookmark(self, article_id: str) -> Dict[str, Any]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT bookmarked FROM news_articles WHERE id = ?", (article_id,)).fetchone()
            if not row:
                raise KeyError("找不到該篇新聞")
            new_val = 0 if int(row["bookmarked"]) else 1
            conn.execute("UPDATE news_articles SET bookmarked = ? WHERE id = ?", (new_val, article_id))
        return {"id": article_id, "bookmarked": bool(new_val)}

    async def translate_article(self, article_id: str, model_override: Optional[str] = None, force_mock: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """將單篇英文國際新聞透過 Jetson AGX Xavier GPU 翻譯為台灣繁體中文並快取於 SQLite"""
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute("SELECT * FROM news_articles WHERE id = ?", (article_id,)).fetchone()
            if not row:
                raise KeyError("找不到該篇新聞")
            art = dict(row)

        if art.get("title_zh") and not force_mock:
            return {
                "id": article_id,
                "title_zh": to_traditional_tw(art["title_zh"]),
                "summary_zh": to_traditional_tw(art.get("summary_zh") or ""),
                "cached": True,
            }

        title_zh = ""
        summary_zh = ""
        if force_mock:
            title_zh = to_traditional_tw(force_mock.get("title_zh", ""))
            summary_zh = to_traditional_tw(force_mock.get("summary_zh", ""))
        else:
            model_sel = (model_override if model_override is not None else self.cfg.get("briefing_model") or "").strip()
            prompt = (
                "你是專業台灣新聞編譯。請將以下英文新聞標題與摘要精準翻譯為【台灣繁體中文】，嚴禁任何簡體字。\n"
                "請嚴格依以下兩行格式輸出，不要加任何多餘說明：\n"
                "TITLE: <繁中標題>\n"
                "SUMMARY: <繁中摘要>\n\n"
                f"Original Title: {art.get('title', '')}\n"
                f"Original Summary: {art.get('summary', '')}"
            )
            if self.local_models is not None:
                res_gen = await self.local_models.generate_text(
                    prompt, selection=model_sel, num_predict=260, num_ctx=2048, temperature=0.2, timeout=60.0
                )
                raw_txt = res_gen["text"]
            else:
                xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
                xavier_ip = xavier_dev.get("ip") or os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1")
                model_name = model_sel or "qwen2.5:7b"
                async with httpx.AsyncClient(timeout=60.0) as client:
                    r = await client.post(
                        f"http://{xavier_ip}:11435/api/generate",
                        json={
                            "model": model_name,
                            "prompt": prompt,
                            "stream": False,
                            "options": {"temperature": 0.2, "num_predict": 240, "num_ctx": 1024},
                        },
                    )
                    r.raise_for_status()
                    raw_txt = (r.json().get("response") or "").strip()
            for line in raw_txt.splitlines():
                s = line.strip()
                if s.upper().startswith("TITLE:"):
                    title_zh = s.split(":", 1)[1].strip()
                elif s.upper().startswith("SUMMARY:"):
                    summary_zh = s.split(":", 1)[1].strip()
            if not title_zh:
                title_zh = raw_txt.splitlines()[0].strip()[:200] if raw_txt else art.get("title", "")
            title_zh = to_traditional_tw(title_zh)
            summary_zh = to_traditional_tw(summary_zh)

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                "UPDATE news_articles SET title_zh = ?, summary_zh = ? WHERE id = ?",
                (title_zh, summary_zh, article_id),
            )
        return {"id": article_id, "title_zh": title_zh, "summary_zh": summary_zh, "cached": False}

    # ------------------------------------------------------------------
    # Daily AI Morning Briefing (Jetson Xavier Qwen2.5 + Graceful Fallback)
    # ------------------------------------------------------------------
    @staticmethod
    def _build_fallback_briefing(articles: List[Dict[str, Any]], date_str: str) -> str:
        by_cat: Dict[str, List[Dict[str, Any]]] = {}
        for a in articles:
            by_cat.setdefault(a["category"], []).append(a)

        sections = [f"### 🌍 {date_str} 國際焦點精選晨報（結構化摘要版）\n"]
        for cat_key, meta in NEWS_CATEGORIES.items():
            items = by_cat.get(cat_key) or []
            if not items:
                continue
            sections.append(f"#### {meta['label']}")
            for art in items[:3]:
                sections.append(f"- **[{art['source_name']}]** {art['title']}")
            sections.append("")
        return "\n".join(sections).strip()

    async def generate_daily_briefing(
        self,
        sync_first: bool = True,
        push_alert: bool = True,
        model_override: Optional[str] = None,
        force_fallback: bool = False,
    ) -> Dict[str, Any]:
        """彙整各分類最新國際頭條並由 Jetson Xavier Qwen2.5 翻譯整理為繁體中文 3 分鐘晨報"""
        if sync_first:
            try:
                await self.sync_all_sources()
            except Exception as e:
                logger.warning(f"[News] 晨報前同步 RSS 失敗: {e}")

        # 優先納入符合使用者「自訂關注關鍵字」之新聞，再補齊各分類最新頭條
        selected: List[Dict[str, Any]] = []
        seen_ids = set()
        if self._parse_kw_list(self.cfg.get("focus_keywords", "")):
            for a in self.list_articles(focus_only=True, limit=8):
                if a["id"] not in seen_ids:
                    seen_ids.add(a["id"])
                    selected.append(a)
        for cat_key in NEWS_CATEGORIES.keys():
            for a in self.list_articles(category=cat_key, limit=3):
                if a["id"] not in seen_ids:
                    seen_ids.add(a["id"])
                    selected.append(a)
        if not selected:
            selected = self.list_articles(limit=12)

        date_str = datetime.date.today().isoformat()
        headlines_text = "\n".join(
            f"[{a['category']}|{a['source_name']}{'|★關注' if a.get('matched_focus') else ''}] {a['title']}"
            for a in selected[:16]
        )

        custom_prompt = (self.cfg.get("custom_prompt") or "").strip()
        focus_str = (self.cfg.get("focus_keywords") or "").strip()
        extra_inst = ""
        if focus_str:
            extra_inst += f"\n- 使用者特別關注主題：{focus_str}（請優先剖析相關動態）。"
        if custom_prompt:
            extra_inst += f"\n- 使用者自訂晨報需求（請務必優先滿足）：{custom_prompt}"

        prompt = (
            f"你是專業台灣國際新聞編輯。今天日期是 {date_str}。"
            "請嚴格使用【台灣繁體中文（正體中文）】將以下最新國際頭條翻譯並整理為一份精煉的每日國際晨報（約300～420字），"
            "嚴禁出現任何簡體字，也禁止捏造未提供之日期或事件。\n"
            "請分點整理：1.🌍全球頭條 2.💰財經與加密風向 3.🤖AI與科技動態 4.🛡️資安提醒（若有自訂關注主題請單獨強調）。"
            f"{extra_inst}\n"
            f"頭條清單：\n{headlines_text}"
        )

        briefing_md = ""
        engine_used = "rule_fallback"
        model_name = (model_override if model_override is not None else self.cfg.get("briefing_model") or "").strip()
        used_model = "structured-headlines"

        if not force_fallback and selected:
            async def _invoke_ollama():
                nonlocal briefing_md, engine_used, used_model, model_name
                if self.local_models is not None:
                    res_gen = await self.local_models.generate_text(
                        prompt, selection=model_name, num_predict=560, num_ctx=3072, temperature=0.25, timeout=95.0
                    )
                    txt = (res_gen.get("text") or "").strip()
                    if len(txt) >= 40:
                        briefing_md = txt
                        engine_used = "openclaw_ollama"
                        used_model = f"{res_gen['model']} ({res_gen['node_name']})"
                    return

                xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
                xavier_ip = xavier_dev.get("ip") or os.environ.get("RACKMASTER_OLLAMA_HOST", "127.0.0.1")
                async with httpx.AsyncClient(timeout=90.0) as client:
                    tags_r = await client.get(f"http://{xavier_ip}:11435/api/tags", timeout=3.0)
                    if tags_r.status_code == 200:
                        avail = [m.get("name") for m in (tags_r.json().get("models") or []) if m.get("name")]
                        if avail and model_name not in avail:
                            model_name = avail[0]
                    gen_r = await client.post(
                        f"http://{xavier_ip}:11435/api/generate",
                        json={
                            "model": model_name or "qwen2.5:7b",
                            "prompt": prompt,
                            "stream": False,
                            "options": {"temperature": 0.25, "num_predict": 420, "num_ctx": 2048},
                        },
                    )
                    if gen_r.status_code == 200:
                        txt = (gen_r.json().get("response") or "").strip()
                        if len(txt) >= 40:
                            briefing_md = txt
                            engine_used = "openclaw_ollama"
                            used_model = model_name or "qwen2.5:7b"

            try:
                if self.compute_queue:
                    async with self.compute_queue.acquire(
                        kind="news_briefing",
                        title="國際新聞 AI 晨報摘要",
                        stage=f"使用 {model_name} 翻譯整理 {len(selected)} 則頭條",
                        target_tab="news",
                        progress_pct=35,
                    ) as cq_handle:
                        await _invoke_ollama()
                        cq_handle.update(progress_pct=95, stage="晨報生成完成，準備寫入資料庫")
                else:
                    await _invoke_ollama()
            except Exception as e:
                logger.info(f"[News] Xavier Ollama 未回應，啟用結構化頭條保底晨報: {e}")

        if not briefing_md:
            briefing_md = self._build_fallback_briefing(selected, date_str)
        briefing_md = to_traditional_tw(briefing_md)

        now = time.time()
        title = to_traditional_tw(f"🌍 {date_str} 每日國際重點晨報 ({len(selected)} 則精選)")
        pushed = 0
        if push_alert and self.alerts:
            try:
                for ch in self.alerts.list_channels(include_secrets=True):
                    if ch.get("enabled"):
                        self.alerts.send_via_channel(ch, title, briefing_md[:800])
                        pushed = 1
            except Exception:
                pass

        with self.db._lock, self.db._connect() as conn:
            cur = conn.execute(
                """INSERT INTO news_briefings (date_str, ts, engine, model_name, title, briefing_md, article_count, pushed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (date_str, now, engine_used, used_model, title, briefing_md, len(selected), pushed),
            )
            bid = cur.lastrowid
            conn.execute("DELETE FROM news_briefings WHERE id NOT IN (SELECT id FROM news_briefings ORDER BY ts DESC LIMIT 30)")

        return {
            "id": bid,
            "date_str": date_str,
            "ts": now,
            "engine": engine_used,
            "model_name": used_model,
            "title": title,
            "briefing_md": briefing_md,
            "article_count": len(selected),
            "pushed": bool(pushed),
        }

    def list_briefings(self, limit: int = 8) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM news_briefings ORDER BY ts DESC LIMIT ?", (max(1, min(30, int(limit))),)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["title"] = to_traditional_tw(d.get("title", ""))
                d["briefing_md"] = to_traditional_tw(d.get("briefing_md", ""))
                d["pushed"] = bool(d["pushed"])
                out.append(d)
            return out

    async def check_schedule(self, now_dt: Optional[datetime.datetime] = None) -> Dict[str, Any]:
        """由背景輪詢呼叫：定時同步 RSS 並於每日設定時間自動生成國際晨報"""
        now = now_dt or datetime.datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        triggered = []

        # 1. 定時自動同步新聞 (預設每 60 分鐘)
        interval_secs = int(self.cfg.get("auto_sync_interval_mins", 60)) * 60
        if now_dt is None and (time.time() - self.last_sync_ts >= interval_secs):
            self.last_sync_ts = time.time()
            asyncio.create_task(self.sync_all_sources())
            triggered.append("rss_sync")

        # 2. 每日國際晨報排程
        if self.cfg.get("daily_briefing_enabled", True):
            target_hm = str(self.cfg.get("daily_briefing_time", "08:00")).strip()
            if hhmm == target_hm and self.cfg.get("last_briefing_date") != today_str:
                self.cfg["last_briefing_date"] = today_str
                self.db.set_service_config("news", True, self.cfg, {})
                if now_dt is None:
                    asyncio.create_task(self.generate_daily_briefing(sync_first=True, push_alert=True))
                triggered.append("daily_briefing")

        return {"checked_at": f"{today_str} {hhmm}", "triggered": triggered}

    def get_overview(
        self,
        category: str = "all",
        query: str = "",
        bookmarked_only: bool = False,
        focus_only: bool = False,
    ) -> Dict[str, Any]:
        return {
            "settings": dict(self.cfg),
            "categories": NEWS_CATEGORIES,
            "last_sync_ts": self.last_sync_ts,
            "sources": self.list_sources(),
            "briefings": self.list_briefings(8),
            "articles": self.list_articles(
                category=category,
                query=query,
                bookmarked_only=bookmarked_only,
                focus_only=focus_only,
                limit=60,
            ),
        }
