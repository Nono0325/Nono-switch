# ==============================================================================
#  Rack Master v8.6 - GitHub 本週熱門專案雷達 (GithubTrendingService)
#  核心架構：
#    1. 雙引擎零斷線抓取：
#       - 主引擎：官方 github.com/trending（真實本週/今日/本月新增 Star 排行，免 API Key）
#       - 備援/新秀引擎：api.github.com/search/repositories（近 7 天新建爆紅專案 + 詳情/README）
#    2. SQLite 離線快取、個人收藏書籤與歷史 AI 週報
#    3. 串接機櫃 AGX Xavier / 彈性算力池 Ollama：單一專案 README 繁中速讀 & 本週技術趨勢週報
#    4. 嚴格 SSRF 域名白名單 + 正規表達式驗證 owner/repo，零 shell 呼叫、零未淨化 HTML
# ==============================================================================

import asyncio
import datetime
import html as html_lib
import json
import logging
import os
import re
import time
import urllib.parse
import uuid
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

import httpx

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw

logger = logging.getLogger("RackMaster.GitHubTrending")

ALLOWED_HOSTS = {"github.com", "api.github.com", "raw.githubusercontent.com"}
ALLOWED_PERIODS = ("weekly", "daily", "monthly", "new_repos")
SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
SAFE_LANG_RE = re.compile(r"^[A-Za-z0-9_+#.-]{0,40}$")

POPULAR_LANGUAGES = [
    {"id": "", "label": "全部語言", "color": "#38bdf8"},
    {"id": "python", "label": "Python", "color": "#3572A5"},
    {"id": "typescript", "label": "TypeScript", "color": "#3178C6"},
    {"id": "javascript", "label": "JavaScript", "color": "#F1E05A"},
    {"id": "rust", "label": "Rust", "color": "#DEA584"},
    {"id": "go", "label": "Go", "color": "#00ADD8"},
    {"id": "c++", "label": "C++", "color": "#F34B7D"},
    {"id": "vue", "label": "Vue", "color": "#41B883"},
    {"id": "jupyter-notebook", "label": "Jupyter", "color": "#DA5B0B"},
    {"id": "shell", "label": "Shell", "color": "#89E051"},
    {"id": "java", "label": "Java", "color": "#B07219"},
    {"id": "c", "label": "C", "color": "#555555"},
    {"id": "c#", "label": "C#", "color": "#178600"},
    {"id": "swift", "label": "Swift", "color": "#F05138"},
    {"id": "kotlin", "label": "Kotlin", "color": "#A97BFF"},
    {"id": "dockerfile", "label": "Dockerfile", "color": "#384D54"},
]

LANGUAGE_COLORS = {
    "python": "#3572A5",
    "typescript": "#3178C6",
    "javascript": "#F1E05A",
    "rust": "#DEA584",
    "go": "#00ADD8",
    "c++": "#F34B7D",
    "c": "#555555",
    "c#": "#178600",
    "vue": "#41B883",
    "jupyter notebook": "#DA5B0B",
    "jupyter-notebook": "#DA5B0B",
    "shell": "#89E051",
    "java": "#B07219",
    "swift": "#F05138",
    "kotlin": "#A97BFF",
    "html": "#E34C26",
    "css": "#563D7C",
    "scss": "#C6538C",
    "php": "#4F5D95",
    "ruby": "#701516",
    "dart": "#00B4AB",
    "zig": "#EC915C",
    "lua": "#000080",
    "cuda": "#3A4E3A",
    "dockerfile": "#384D54",
    "mdx": "#FCB32C",
    "svelte": "#FF3E00",
    "astro": "#FF5A03",
    "elixir": "#6E4A7E",
    "scala": "#C22D40",
}

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 RackMaster/8.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def validate_repo_parts(owner: str, repo: str) -> Tuple[str, str]:
    o = (owner or "").strip()
    r = (repo or "").strip()
    if not SAFE_SEGMENT_RE.match(o) or not SAFE_SEGMENT_RE.match(r):
        raise ValueError("非法的 GitHub 專案路徑格式")
    if o in (".", "..") or r in (".", "..") or ".." in o or ".." in r:
        raise ValueError("非法的 GitHub 專案名稱")
    return o, r


def validate_language_slug(lang: str) -> str:
    raw = (lang or "").strip().lower()
    if not raw or raw == "all":
        return ""
    if not SAFE_LANG_RE.match(raw):
        raise ValueError("不支援的程式語言參數")
    return raw


def _ensure_allowed_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise ValueError(f"SSRF 防護已攔截未授權主機: {parsed.hostname}")
    return url


def _parse_int_str(raw: str) -> int:
    if not raw:
        return 0
    m = re.search(r"[\d,]+", raw)
    if not m:
        return 0
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return 0


def _strip_think_tags(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    return cleaned.strip()


def _clean_readme_for_llm(raw_md: str, max_chars: int = 4800) -> str:
    if not raw_md:
        return ""
    txt = re.sub(r"<!--[\s\S]*?-->", " ", raw_md)
    txt = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", txt)
    txt = re.sub(r"<img\b[^>]*>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<svg[\s\S]*?</svg>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    return txt.strip()[:max_chars]


def _lang_color(lang: str) -> str:
    if not lang:
        return "#94a3b8"
    return LANGUAGE_COLORS.get(lang.strip().lower(), "#38bdf8")


class _GitHubTrendingHTMLParser(HTMLParser):
    """純標準庫解析 github.com/trending 的 <article class="Box-row"> 項目"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: List[Dict[str, Any]] = []
        self._in_article = False
        self._article_depth = 0
        self._cur: Optional[Dict[str, Any]] = None

        self._in_h2 = False
        self._in_repo_link = False
        self._in_desc_p = False
        self._in_lang_span = False
        self._in_stars_a = False
        self._in_forks_a = False
        self._in_period_span = False
        self._span_depth_period = 0

        self._buf_desc: List[str] = []
        self._buf_lang: List[str] = []
        self._buf_stars: List[str] = []
        self._buf_forks: List[str] = []
        self._buf_period: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        attr_map = {k: (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        cls_tokens = set(cls.split())

        if tag == "article" and "Box-row" in cls_tokens:
            self._in_article = True
            self._article_depth = 1
            self._cur = {
                "full_name": "",
                "owner": "",
                "repo": "",
                "url": "",
                "description": "",
                "language": "",
                "stars": 0,
                "forks": 0,
                "stars_period": 0,
                "stars_period_text": "",
                "built_by": [],
            }
            self._buf_desc, self._buf_lang, self._buf_stars, self._buf_forks, self._buf_period = [], [], [], [], []
            return

        if not self._in_article or self._cur is None:
            return

        if tag == "article":
            self._article_depth += 1

        if tag == "h2":
            self._in_h2 = True
        elif tag == "a":
            href = attr_map.get("href", "").strip()
            if self._in_h2 and not self._cur["full_name"]:
                parts = [p for p in href.strip("/").split("/") if p]
                if len(parts) == 2 and SAFE_SEGMENT_RE.match(parts[0]) and SAFE_SEGMENT_RE.match(parts[1]):
                    self._cur["owner"] = parts[0]
                    self._cur["repo"] = parts[1]
                    self._cur["full_name"] = f"{parts[0]}/{parts[1]}"
                    self._cur["url"] = f"https://github.com/{parts[0]}/{parts[1]}"
                    self._in_repo_link = True
            elif href.endswith("/stargazers"):
                self._in_stars_a = True
            elif href.endswith("/forks"):
                self._in_forks_a = True
        elif tag == "p" and not self._cur["description"] and not self._in_h2:
            self._in_desc_p = True
        elif tag == "span":
            if attr_map.get("itemprop") == "programmingLanguage":
                self._in_lang_span = True
            elif "float-sm-right" in cls_tokens:
                self._in_period_span = True
                self._span_depth_period = 1
            elif self._in_period_span:
                self._span_depth_period += 1
        elif tag == "img" and "avatar" in cls_tokens:
            alt = (attr_map.get("alt") or "").lstrip("@").strip()
            src = (attr_map.get("src") or "").strip()
            if alt and src.startswith("https://") and len(self._cur["built_by"]) < 5:
                self._cur["built_by"].append({"username": alt, "avatar": src})

    def handle_endtag(self, tag: str):
        if not self._in_article or self._cur is None:
            return

        if tag == "h2":
            self._in_h2 = False
            self._in_repo_link = False
        elif tag == "a":
            self._in_repo_link = False
            if self._in_stars_a:
                self._cur["stars"] = _parse_int_str("".join(self._buf_stars))
                self._in_stars_a = False
            if self._in_forks_a:
                self._cur["forks"] = _parse_int_str("".join(self._buf_forks))
                self._in_forks_a = False
        elif tag == "p" and self._in_desc_p:
            self._cur["description"] = re.sub(r"\s+", " ", "".join(self._buf_desc)).strip()
            self._in_desc_p = False
        elif tag == "span":
            if self._in_lang_span:
                self._cur["language"] = re.sub(r"\s+", " ", "".join(self._buf_lang)).strip()
                self._in_lang_span = False
            elif self._in_period_span:
                self._span_depth_period -= 1
                if self._span_depth_period <= 0:
                    ptxt = re.sub(r"\s+", " ", "".join(self._buf_period)).strip()
                    self._cur["stars_period_text"] = ptxt
                    self._cur["stars_period"] = _parse_int_str(ptxt)
                    self._in_period_span = False
        elif tag == "article":
            self._article_depth -= 1
            if self._article_depth <= 0:
                if self._cur["full_name"]:
                    self.items.append(self._cur)
                self._cur = None
                self._in_article = False

    def handle_data(self, data: str):
        if not self._in_article or not data:
            return
        if self._in_desc_p:
            self._buf_desc.append(data)
        if self._in_lang_span:
            self._buf_lang.append(data)
        if self._in_stars_a:
            self._buf_stars.append(data)
        if self._in_forks_a:
            self._buf_forks.append(data)
        if self._in_period_span:
            self._buf_period.append(data)


def parse_github_trending_html(html_text: str, period: str = "weekly") -> List[Dict[str, Any]]:
    """將 github.com/trending HTML 解析為標準化專案列表"""
    if not html_text or not html_text.strip():
        return []
    parser = _GitHubTrendingHTMLParser()
    parser.feed(html_text)
    parser.close()

    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(parser.items, start=1):
        lang = item.get("language") or ""
        out.append({
            "rank": idx,
            "full_name": item["full_name"],
            "owner": item["owner"],
            "repo": item["repo"],
            "url": item["url"],
            "description": item.get("description") or "",
            "language": lang,
            "language_color": _lang_color(lang),
            "stars": int(item.get("stars") or 0),
            "forks": int(item.get("forks") or 0),
            "stars_period": int(item.get("stars_period") or 0),
            "period": period,
            "topics": [],
            "built_by": item.get("built_by") or [],
            "created_at": "",
            "source_engine": "trending_html",
        })
    return out


class GithubTrendingService:
    """GitHub 本週熱門專案抓取、快取、書籤、README 預覽與 AGX AI 速讀中樞"""

    CACHE_TTL_SEC = 6 * 3600  # 預設 6 小時自動刷新快取
    SUMMARY_TTL_SEC = 7 * 86400  # AI 繁中速讀快取 7 天

    def __init__(self, db: DatabaseManager, compute_pool=None, compute_queue=None, alert_service=None, local_models=None):
        self.db = db
        self.compute_pool = compute_pool
        self.compute_queue = compute_queue
        self.alerts = alert_service
        self.local_models = local_models
        self._last_schedule_check = 0.0
        self._bg_sync_running = False
        self._ensure_tables()
        self._load_settings()

    def _ensure_tables(self):
        with self.db._lock, self.db._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS github_trending_cache (
                    cache_key TEXT PRIMARY KEY,
                    period TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT '',
                    source_engine TEXT NOT NULL DEFAULT 'trending_html',
                    repos_json TEXT NOT NULL,
                    fetched_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS github_repo_summaries (
                    full_name TEXT PRIMARY KEY,
                    summary_md TEXT NOT NULL,
                    model_name TEXT NOT NULL DEFAULT '',
                    engine TEXT NOT NULL DEFAULT 'ollama',
                    readme_excerpt TEXT NOT NULL DEFAULT '',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    updated_ts REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS github_bookmarks (
                    full_name TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    url TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT '',
                    stars INTEGER NOT NULL DEFAULT 0,
                    stars_period INTEGER NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS github_weekly_digests (
                    id TEXT PRIMARY KEY,
                    week_key TEXT NOT NULL,
                    period TEXT NOT NULL DEFAULT 'weekly',
                    language TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    digest_md TEXT NOT NULL,
                    model_name TEXT NOT NULL DEFAULT '',
                    engine TEXT NOT NULL DEFAULT 'ollama',
                    repo_count INTEGER NOT NULL DEFAULT 0,
                    created_ts REAL NOT NULL
                );
                """
            )

    def _load_settings(self):
        defaults = {
            "auto_sync_hours": 6,
            "ai_model": "",
            "weekly_digest_enabled": False,
            "weekly_digest_day": 6,  # 0=Mon ... 6=Sun
            "weekly_digest_time": "20:00",
            "last_digest_week": "",
        }
        rec = self.db.get_service_config("github_trending", include_secrets=True) or {}
        stored = rec.get("config") or {}
        secrets = rec.get("secrets") or {}
        merged = dict(defaults)
        merged.update(stored)
        self.cfg = merged
        self._github_token = str(secrets.get("github_token") or "").strip()
        if not stored:
            self.db.set_service_config("github_trending", True, self.cfg, secrets)

    def get_settings(self) -> Dict[str, Any]:
        return {
            **self.cfg,
            "has_github_token": bool(self._github_token),
        }

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if "auto_sync_hours" in payload:
            self.cfg["auto_sync_hours"] = max(1, min(48, int(payload["auto_sync_hours"] or 6)))
        if "ai_model" in payload:
            self.cfg["ai_model"] = str(payload.get("ai_model") or "").strip()[:80]
        if "weekly_digest_enabled" in payload:
            self.cfg["weekly_digest_enabled"] = bool(payload["weekly_digest_enabled"])
        if "weekly_digest_day" in payload:
            self.cfg["weekly_digest_day"] = max(0, min(6, int(payload["weekly_digest_day"])))
        if "weekly_digest_time" in payload and payload["weekly_digest_time"]:
            t_str = str(payload["weekly_digest_time"]).strip()[:5]
            if re.match(r"^\d{2}:\d{2}$", t_str):
                self.cfg["weekly_digest_time"] = t_str

        secrets = {"github_token": self._github_token} if self._github_token else {}
        if "github_token" in payload:
            tok = str(payload.get("github_token") or "").strip()
            self._github_token = tok
            secrets = {"github_token": tok} if tok else {}
        elif payload.get("clear_github_token"):
            self._github_token = ""
            secrets = {}

        self.db.set_service_config("github_trending", True, self.cfg, secrets)
        return self.get_settings()

    def _api_headers(self, raw_readme: bool = False) -> Dict[str, str]:
        headers = {
            "User-Agent": "RackMaster-GitHubTrending/8.6",
            "Accept": "application/vnd.github.raw+json" if raw_readme else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._github_token:
            headers["Authorization"] = f"Bearer {self._github_token}"
        return headers

    # ------------------------------------------------------------------
    #  雙引擎抓取核心（Official Trending HTML + Search REST API 備援/新秀）
    # ------------------------------------------------------------------
    async def _fetch_trending_html(self, period: str, language: str) -> List[Dict[str, Any]]:
        since = period if period in ("daily", "weekly", "monthly") else "weekly"
        lang_part = f"/{urllib.parse.quote(language)}" if language else ""
        url = _ensure_allowed_url(f"https://github.com/trending{lang_part}?since={since}")
        async with httpx.AsyncClient(timeout=15.0, headers=WEB_HEADERS, follow_redirects=False) as client:
            r = await client.get(url)
            if r.status_code in (301, 302, 307, 308):
                loc = r.headers.get("location") or ""
                if loc.startswith("/"):
                    loc = f"https://github.com{loc}"
                _ensure_allowed_url(loc)
                r = await client.get(loc)
            r.raise_for_status()
            return parse_github_trending_html(r.text, period=since)

    async def _fetch_search_api(self, period: str, language: str) -> List[Dict[str, Any]]:
        days_map = {"daily": 1, "weekly": 7, "monthly": 30, "new_repos": 7}
        days = days_map.get(period, 7)
        cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
        if period == "new_repos":
            q_parts = [f"created:>={cutoff}"]
        else:
            q_parts = [f"pushed:>={cutoff}", "stars:>50"]
        if language:
            lang_q = language.replace("-", " ") if language == "jupyter-notebook" else language
            q_parts.append(f'language:"{lang_q}"' if " " in lang_q else f"language:{lang_q}")
        q = " ".join(q_parts)
        url = _ensure_allowed_url("https://api.github.com/search/repositories")
        async with httpx.AsyncClient(timeout=15.0, headers=self._api_headers()) as client:
            r = await client.get(url, params={"q": q, "sort": "stars", "order": "desc", "per_page": 25})
            r.raise_for_status()
            data = r.json()

        items = data.get("items") or []
        out: List[Dict[str, Any]] = []
        for idx, it in enumerate(items, start=1):
            full_name = str(it.get("full_name") or "")
            if "/" not in full_name:
                continue
            owner, repo = full_name.split("/", 1)
            lang = str(it.get("language") or "")
            stars = int(it.get("stargazers_count") or 0)
            out.append({
                "rank": idx,
                "full_name": full_name,
                "owner": owner,
                "repo": repo,
                "url": str(it.get("html_url") or f"https://github.com/{full_name}"),
                "description": str(it.get("description") or "").strip(),
                "language": lang,
                "language_color": _lang_color(lang),
                "stars": stars,
                "forks": int(it.get("forks_count") or 0),
                "stars_period": stars if period == "new_repos" else 0,
                "period": period,
                "topics": list(it.get("topics") or [])[:6],
                "built_by": (
                    [{"username": (it.get("owner") or {}).get("login", owner), "avatar": (it.get("owner") or {}).get("avatar_url", "")}]
                    if (it.get("owner") or {}).get("avatar_url")
                    else []
                ),
                "created_at": str(it.get("created_at") or ""),
                "source_engine": "search_api",
            })
        return out

    async def sync_repos(
        self,
        period: str = "weekly",
        language: str = "",
        mock_html: Optional[str] = None,
        mock_api_items: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        p = period if period in ALLOWED_PERIODS else "weekly"
        lang = validate_language_slug(language)
        cache_key = f"{p}:{lang}"

        repos: List[Dict[str, Any]] = []
        source_engine = "trending_html"
        warning = ""

        if mock_html is not None:
            repos = parse_github_trending_html(mock_html, period=p)
            source_engine = "trending_html"
        elif mock_api_items is not None:
            repos = mock_api_items
            source_engine = "search_api"
        elif p == "new_repos":
            repos = await self._fetch_search_api(p, lang)
            source_engine = "search_api"
        else:
            try:
                repos = await self._fetch_trending_html(p, lang)
                source_engine = "trending_html"
            except Exception as e:
                warning = f"官方 Trending 抓取失敗，已自動切換 Search API 備援 ({str(e)[:80]})"
                logger.warning(f"[GitHubTrending] {warning}")
            if not repos:
                try:
                    repos = await self._fetch_search_api(p, lang)
                    source_engine = "search_api"
                    if not warning:
                        warning = "官方 Trending 本區間暫無資料，已切換 Search API 顯示熱門專案"
                except Exception as e2:
                    logger.error(f"[GitHubTrending] 雙引擎皆失敗: {e2}")
                    raise RuntimeError(f"GitHub 抓取失敗: {e2}") from e2

        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO github_trending_cache (cache_key, period, language, source_engine, repos_json, fetched_ts)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(cache_key) DO UPDATE SET
                     source_engine=excluded.source_engine,
                     repos_json=excluded.repos_json,
                     fetched_ts=excluded.fetched_ts""",
                (cache_key, p, lang, source_engine, json.dumps(repos, ensure_ascii=False), now),
            )

        return {
            "status": "synced",
            "period": p,
            "language": lang,
            "source_engine": source_engine,
            "count": len(repos),
            "fetched_ts": now,
            "warning": warning,
            "repos": repos,
        }

    def _get_cached_entry(self, period: str, language: str) -> Optional[Dict[str, Any]]:
        cache_key = f"{period}:{language}"
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM github_trending_cache WHERE cache_key = ?", (cache_key,)
            ).fetchone()
        if not row:
            return None
        try:
            repos = json.loads(row["repos_json"] or "[]")
        except Exception:
            repos = []
        return {
            "period": row["period"],
            "language": row["language"],
            "source_engine": row["source_engine"],
            "repos": repos,
            "fetched_ts": float(row["fetched_ts"] or 0),
        }

    def _load_bookmark_map(self) -> Dict[str, Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM github_bookmarks ORDER BY created_at DESC").fetchall()
        return {r["full_name"]: dict(r) for r in rows}

    def _load_summary_set(self) -> set:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT full_name FROM github_repo_summaries").fetchall()
        return {r["full_name"] for r in rows}

    async def get_repos(
        self,
        period: str = "weekly",
        language: str = "",
        q: str = "",
        sort: str = "trending",
        bookmarked_only: bool = False,
        force: bool = False,
    ) -> Dict[str, Any]:
        p = period if period in ALLOWED_PERIODS else "weekly"
        lang = validate_language_slug(language)
        ttl_sec = max(3600, int(self.cfg.get("auto_sync_hours", 6)) * 3600)

        bm_map = self._load_bookmark_map()
        summary_set = self._load_summary_set()

        warning = ""
        cached = self._get_cached_entry(p, lang)
        now = time.time()

        if bookmarked_only:
            repos = []
            for idx, b in enumerate(bm_map.values(), start=1):
                if lang and (b.get("language") or "").lower() != lang.replace("-", " "):
                    continue
                repos.append({
                    "rank": idx,
                    "full_name": b["full_name"],
                    "owner": b["owner"],
                    "repo": b["repo"],
                    "url": b["url"],
                    "description": b.get("description") or "",
                    "language": b.get("language") or "",
                    "language_color": _lang_color(b.get("language") or ""),
                    "stars": int(b.get("stars") or 0),
                    "forks": 0,
                    "stars_period": int(b.get("stars_period") or 0),
                    "period": p,
                    "topics": [t.strip() for t in (b.get("tags") or "").split(",") if t.strip()],
                    "built_by": [],
                    "created_at": "",
                    "source_engine": "bookmarks",
                })
            fetched_ts = now
            source_engine = "bookmarks"
        else:
            need_sync = force or (cached is None) or (now - cached["fetched_ts"] > ttl_sec) or (not cached["repos"])
            if need_sync:
                try:
                    sync_res = await self.sync_repos(period=p, language=lang)
                    repos = sync_res["repos"]
                    fetched_ts = sync_res["fetched_ts"]
                    source_engine = sync_res["source_engine"]
                    warning = sync_res.get("warning") or ""
                except Exception as e:
                    if cached and cached["repos"]:
                        repos = cached["repos"]
                        fetched_ts = cached["fetched_ts"]
                        source_engine = cached["source_engine"]
                        warning = f"即時更新失敗，顯示離線快取資料 ({str(e)[:80]})"
                    else:
                        repos = []
                        fetched_ts = 0.0
                        source_engine = "error"
                        warning = str(e)
            else:
                repos = cached["repos"]
                fetched_ts = cached["fetched_ts"]
                source_engine = cached["source_engine"]

        # 合併收藏與 AI 速讀快取標記
        enriched: List[Dict[str, Any]] = []
        q_low = (q or "").strip().lower()
        for item in repos:
            fn = item["full_name"]
            bm = bm_map.get(fn)
            row = {
                **item,
                "bookmarked": bm is not None,
                "bookmark_note": bm.get("note", "") if bm else "",
                "bookmark_tags": bm.get("tags", "") if bm else "",
                "has_ai_summary": fn in summary_set,
            }
            if q_low:
                hay = " ".join([
                    row.get("full_name", ""),
                    row.get("description", ""),
                    row.get("language", ""),
                    " ".join(row.get("topics") or []),
                    row.get("bookmark_note", ""),
                ]).lower()
                if q_low not in hay:
                    continue
            enriched.append(row)

        # 排序
        if sort == "stars":
            enriched.sort(key=lambda x: (-int(x.get("stars") or 0), x.get("rank", 999)))
        elif sort == "forks":
            enriched.sort(key=lambda x: (-int(x.get("forks") or 0), x.get("rank", 999)))
        elif sort == "stars_period":
            enriched.sort(key=lambda x: (-int(x.get("stars_period") or 0), -int(x.get("stars") or 0)))
        else:
            enriched.sort(key=lambda x: x.get("rank", 999))

        return {
            "period": p,
            "language": lang,
            "source_engine": source_engine,
            "fetched_ts": fetched_ts,
            "total": len(enriched),
            "bookmark_count": len(bm_map),
            "warning": warning,
            "languages": POPULAR_LANGUAGES,
            "repos": enriched,
            "digests": self.list_digests(limit=6),
            "settings": self.get_settings(),
        }

    # ------------------------------------------------------------------
    #  單一專案詳情 & README 安全擷取
    # ------------------------------------------------------------------
    async def get_repo_detail(self, owner: str, repo: str) -> Dict[str, Any]:
        o, r = validate_repo_parts(owner, repo)
        full_name = f"{o}/{r}"

        meta_url = _ensure_allowed_url(f"https://api.github.com/repos/{o}/{r}")
        readme_url = _ensure_allowed_url(f"https://api.github.com/repos/{o}/{r}/readme")
        rel_url = _ensure_allowed_url(f"https://api.github.com/repos/{o}/{r}/releases/latest")

        meta: Dict[str, Any] = {}
        readme_md = ""
        latest_release = None
        api_error = ""

        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                mr = await client.get(meta_url, headers=self._api_headers(raw_readme=False))
                if mr.status_code == 200:
                    meta = mr.json()
                else:
                    api_error = f"GitHub API HTTP {mr.status_code}"
            except Exception as e:
                api_error = str(e)[:120]

            try:
                rr = await client.get(readme_url, headers=self._api_headers(raw_readme=True))
                if rr.status_code == 200:
                    readme_md = rr.text[:40000]
            except Exception:
                pass

            if not readme_md:
                # 備援：嘗試 raw.githubusercontent.com HEAD/main/master
                default_branch = (meta.get("default_branch") or "main").strip()
                if SAFE_SEGMENT_RE.match(default_branch):
                    for candidate in ("README.md", "readme.md", "README.rst"):
                        try:
                            raw_u = _ensure_allowed_url(
                                f"https://raw.githubusercontent.com/{o}/{r}/{default_branch}/{candidate}"
                            )
                            raw_r = await client.get(raw_u, headers=WEB_HEADERS)
                            if raw_r.status_code == 200 and raw_r.text.strip():
                                readme_md = raw_r.text[:40000]
                                break
                        except Exception:
                            continue

            try:
                lr = await client.get(rel_url, headers=self._api_headers(raw_readme=False))
                if lr.status_code == 200:
                    lj = lr.json()
                    latest_release = {
                        "tag_name": lj.get("tag_name") or "",
                        "name": lj.get("name") or lj.get("tag_name") or "",
                        "published_at": lj.get("published_at") or "",
                        "html_url": lj.get("html_url") or "",
                    }
            except Exception:
                pass

        cached_summary = self.get_cached_summary(full_name)
        bm_map = self._load_bookmark_map()
        bm = bm_map.get(full_name)

        lic = meta.get("license") or {}
        return {
            "full_name": full_name,
            "owner": o,
            "repo": r,
            "html_url": meta.get("html_url") or f"https://github.com/{full_name}",
            "homepage": meta.get("homepage") or "",
            "clone_url": meta.get("clone_url") or f"https://github.com/{full_name}.git",
            "description": meta.get("description") or (bm.get("description") if bm else "") or "",
            "language": meta.get("language") or (bm.get("language") if bm else "") or "",
            "language_color": _lang_color(meta.get("language") or ""),
            "stars": int(meta.get("stargazers_count") or (bm.get("stars") if bm else 0) or 0),
            "forks": int(meta.get("forks_count") or 0),
            "open_issues": int(meta.get("open_issues_count") or 0),
            "watchers": int(meta.get("subscribers_count") or 0),
            "default_branch": meta.get("default_branch") or "main",
            "license": lic.get("spdx_id") or lic.get("name") or "",
            "topics": list(meta.get("topics") or [])[:12],
            "created_at": meta.get("created_at") or "",
            "pushed_at": meta.get("pushed_at") or "",
            "latest_release": latest_release,
            "readme_md": readme_md,
            "ai_summary": cached_summary,
            "bookmarked": bm is not None,
            "bookmark_note": bm.get("note", "") if bm else "",
            "api_error": api_error,
        }

    def get_cached_summary(self, full_name: str) -> Optional[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            row = conn.execute(
                "SELECT * FROM github_repo_summaries WHERE full_name = ?", (full_name,)
            ).fetchone()
        if not row:
            return None
        return {
            "full_name": row["full_name"],
            "summary_md": row["summary_md"],
            "model_name": row["model_name"],
            "engine": row["engine"],
            "updated_ts": float(row["updated_ts"] or 0),
        }

    # ------------------------------------------------------------------
    #  機櫃本地 Ollama AI 推論（AGX Xavier / 彈性算力池）
    # ------------------------------------------------------------------
    async def _pick_ollama_endpoint(self, requested_model: str = "") -> Tuple[str, str]:
        xavier_dev = self.db.get_device("jetson_agx", include_secrets=False) or {}
        if xavier_dev.get("ip"):
            base = f"http://{xavier_dev['ip']}:{int(xavier_dev.get('ollama_port') or 11435)}"
        else:
            base = os.environ.get("RACKMASTER_BASE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        if self.compute_pool is not None:
            try:
                ep = self.compute_pool.get_active_ollama_url()
                if ep:
                    base = ep.rstrip("/")
            except Exception:
                pass

        model = (requested_model or self.cfg.get("ai_model") or "").strip()
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                r = await client.get(f"{base}/api/tags")
                if r.status_code == 200:
                    models = [m.get("name") for m in (r.json().get("models") or []) if m.get("name")]
                    if model and model in models:
                        return base, model
                    for pref in ("qwen3", "qwen2.5", "gemma3", "gemma2", "llama3"):
                        hit = next((m for m in models if pref in m.lower()), None)
                        if hit:
                            return base, hit
                    if models:
                        return base, models[0]
        except Exception:
            pass
        return base, (model or "qwen2.5:7b")

    async def _call_ollama(self, prompt: str, model_override: Optional[str] = None, num_predict: int = 620) -> Tuple[str, str, str]:
        if self.local_models is not None:
            sel = (model_override if model_override is not None else self.cfg.get("ai_model") or "").strip()
            res = await self.local_models.generate_text(
                prompt, selection=sel, num_predict=num_predict, num_ctx=4096, temperature=0.25, timeout=110.0
            )
            if len(res["text"]) < 25:
                raise RuntimeError("Ollama 回傳內容過短")
            return res["text"], f"{res['model']} ({res['node_name']})", "ollama"

        base, model = await self._pick_ollama_endpoint(model_override or "")
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.25, "num_predict": num_predict, "num_ctx": 4096},
        }
        async with httpx.AsyncClient(timeout=110.0) as client:
            r = await client.post(f"{base}/api/generate", json=payload)
            if r.status_code != 200:
                # 舊版 Ollama 若不支援 think 參數則移除後重試
                payload.pop("think", None)
                r = await client.post(f"{base}/api/generate", json=payload)
            r.raise_for_status()
            txt = _strip_think_tags(str(r.json().get("response") or ""))
            if len(txt) < 25:
                raise RuntimeError("Ollama 回傳內容過短")
            return to_traditional_tw(txt), model, "ollama"

    @staticmethod
    def _fallback_repo_summary(detail: Dict[str, Any]) -> str:
        topics_str = "、".join(detail.get("topics") or []) or "未標記"
        lic = detail.get("license") or "未標示"
        desc = detail.get("description") or "無專案簡介"
        excerpt = _clean_readme_for_llm(detail.get("readme_md") or "", max_chars=420)
        lines = [
            f"### 🎯 專案定位（結構化離線速讀）",
            f"- **專案**：`{detail['full_name']}`（語言：{detail.get('language') or '未知'} · 授權：{lic}）",
            f"- **簡介**：{desc}",
            f"- **關鍵主題**：{topics_str}",
            f"- **熱度指標**：⭐ {detail.get('stars', 0):,} Stars · 🍴 {detail.get('forks', 0):,} Forks",
            "",
            "### ⚡ 快速取得程式碼",
            f"```bash\ngit clone {detail.get('clone_url')}\n```",
        ]
        if excerpt:
            lines.extend(["", "### 📖 README 節錄", excerpt])
        return "\n".join(lines)

    async def summarize_repo_with_ai(
        self,
        owner: str,
        repo: str,
        force: bool = False,
        model_override: Optional[str] = None,
        force_fallback: bool = False,
    ) -> Dict[str, Any]:
        o, r = validate_repo_parts(owner, repo)
        full_name = f"{o}/{r}"

        if not force:
            cached = self.get_cached_summary(full_name)
            if cached and (time.time() - cached["updated_ts"] < self.SUMMARY_TTL_SEC):
                return {**cached, "cached": True}

        detail = await self.get_repo_detail(o, r)
        readme_clean = _clean_readme_for_llm(detail.get("readme_md") or "", max_chars=4500)
        prompt = (
            "你是資深台灣軟體架構師與開源技術編輯。請嚴格使用【台灣繁體中文（正體中文）】，禁止出現簡體字與捏造未提及的功能。\n"
            f"請幫我 30 秒速讀 GitHub 開源專案 `{full_name}`：\n"
            f"- 簡介：{detail.get('description') or '無'}\n"
            f"- 主要語言：{detail.get('language') or '未知'} | Stars：{detail.get('stars', 0)} | 授權：{detail.get('license') or '未標示'}\n"
            f"- 主題標籤：{', '.join(detail.get('topics') or []) or '無'}\n"
            f"- README 摘錄：\n{readme_clean or '(無 README 內容，請根據簡介整理)'}\n\n"
            "請嚴格依以下 4 個標題輸出精煉 Markdown（總字數約 250～380 字）：\n"
            "### 🎯 一句話定位\n"
            "### ✨ 三大核心亮點\n"
            "### 👤 適合誰與使用場景\n"
            "### ⚡ 快速安裝／上手指令\n"
        )

        summary_md = ""
        model_name = "structured-fallback"
        engine = "fallback"

        if not force_fallback:
            try:
                if self.compute_queue:
                    async with self.compute_queue.acquire(
                        kind="github_repo_summary",
                        title=f"GitHub AI 速讀：{full_name}",
                        stage="AGX 本地 AI 正在閱讀 README 並整理繁中重點",
                        target_tab="github_trending",
                        progress_pct=40,
                    ) as h:
                        summary_md, model_name, engine = await self._call_ollama(prompt, model_override=model_override, num_predict=650)
                        h.update(progress_pct=95, stage="繁中速讀完成，寫入快取")
                else:
                    summary_md, model_name, engine = await self._call_ollama(prompt, model_override=model_override, num_predict=650)
            except Exception as e:
                logger.warning(f"[GitHubTrending] AI 速讀失敗，切換結構化保底 ({full_name}): {e}")

        if not summary_md:
            summary_md = self._fallback_repo_summary(detail)
            model_name = "structured-fallback"
            engine = "fallback"

        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO github_repo_summaries (full_name, summary_md, model_name, engine, readme_excerpt, meta_json, updated_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(full_name) DO UPDATE SET
                     summary_md=excluded.summary_md,
                     model_name=excluded.model_name,
                     engine=excluded.engine,
                     readme_excerpt=excluded.readme_excerpt,
                     meta_json=excluded.meta_json,
                     updated_ts=excluded.updated_ts""",
                (
                    full_name,
                    summary_md,
                    model_name,
                    engine,
                    readme_clean[:600],
                    json.dumps({"stars": detail.get("stars", 0), "language": detail.get("language", "")}, ensure_ascii=False),
                    now,
                ),
            )

        return {
            "full_name": full_name,
            "summary_md": summary_md,
            "model_name": model_name,
            "engine": engine,
            "updated_ts": now,
            "cached": False,
        }

    # ------------------------------------------------------------------
    #  本週 GitHub 趨勢 AI 繁中週報
    # ------------------------------------------------------------------
    def list_digests(self, limit: int = 8) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM github_weekly_digests ORDER BY created_ts DESC LIMIT ?",
                (max(1, min(30, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _fallback_weekly_digest(repos: List[Dict[str, Any]], week_key: str, period: str, language: str) -> str:
        lang_tag = f" · {language}" if language else ""
        lines = [f"### 🏆 {week_key} GitHub 熱門專案精選榜（結構化週報{lang_tag}）", ""]
        for it in repos[:10]:
            delta = f" (+{it['stars_period']:,})" if it.get("stars_period") else ""
            lang = f" `{it['language']}`" if it.get("language") else ""
            lines.append(
                f"{it['rank']}. **{it['full_name']}**{lang} — ⭐ {it.get('stars', 0):,}{delta}：{it.get('description') or '無簡介'}"
            )
        return "\n".join(lines)

    async def generate_weekly_digest(
        self,
        period: str = "weekly",
        language: str = "",
        model_override: Optional[str] = None,
        force_fallback: bool = False,
    ) -> Dict[str, Any]:
        p = period if period in ALLOWED_PERIODS else "weekly"
        lang = validate_language_slug(language)
        data = await self.get_repos(period=p, language=lang, force=False)
        repos = (data.get("repos") or [])[:15]
        if not repos:
            raise RuntimeError("目前尚無可彙整的熱門專案清單，請先執行同步")

        today = datetime.date.today()
        iso_year, iso_week, _ = today.isocalendar()
        week_key = f"{iso_year}-W{iso_week:02d}"
        period_label = {"weekly": "本週", "daily": "今日", "monthly": "本月", "new_repos": "本週新秀"}.get(p, "本週")
        lang_label = f" ({lang})" if lang else ""
        title = f"🐙 {week_key} GitHub {period_label}開源趨勢週報{lang_label}"

        repo_lines = "\n".join(
            f"{it['rank']}. {it['full_name']} | 語言:{it.get('language') or '未知'} | "
            f"總星:{it.get('stars', 0)} | 區間新增:+{it.get('stars_period', 0)} | 簡介:{(it.get('description') or '')[:140]}"
            for it in repos
        )
        prompt = (
            f"你是專業台灣開源技術主編。今天是 {today.isoformat()}（{week_key}）。\n"
            "請嚴格使用【台灣繁體中文（正體中文）】，禁止出現簡體字，根據以下真實 GitHub 熱門專案榜單撰寫一份精煉的開源趨勢週報（約 350～480 字）：\n"
            "請包含 3 個段落：\n"
            "### 📈 本週開源三大技術風向\n"
            "### 🏆 Top 5 必看亮點專案白話點評\n"
            "### 🚀 最值得關注的黑馬與自託管應用推薦\n\n"
            f"榜單資料：\n{repo_lines}"
        )

        digest_md = ""
        model_name = "structured-digest"
        engine = "fallback"

        if not force_fallback:
            try:
                if self.compute_queue:
                    async with self.compute_queue.acquire(
                        kind="github_weekly_digest",
                        title=f"GitHub {period_label}趨勢 AI 週報",
                        stage=f"分析 Top {len(repos)} 熱門開源專案",
                        target_tab="github_trending",
                        progress_pct=35,
                    ) as h:
                        digest_md, model_name, engine = await self._call_ollama(prompt, model_override=model_override, num_predict=780)
                        h.update(progress_pct=95, stage="趨勢週報完成")
                else:
                    digest_md, model_name, engine = await self._call_ollama(prompt, model_override=model_override, num_predict=780)
            except Exception as e:
                logger.warning(f"[GitHubTrending] AI 週報生成失敗，使用結構化保底: {e}")

        if not digest_md:
            digest_md = self._fallback_weekly_digest(repos, week_key, p, lang)

        did = f"ghd_{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO github_weekly_digests
                   (id, week_key, period, language, title, digest_md, model_name, engine, repo_count, created_ts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (did, week_key, p, lang, title, digest_md, model_name, engine, len(repos), now),
            )
            conn.execute(
                "DELETE FROM github_weekly_digests WHERE id NOT IN (SELECT id FROM github_weekly_digests ORDER BY created_ts DESC LIMIT 20)"
            )

        self.cfg["last_digest_week"] = week_key
        secrets = {"github_token": self._github_token} if self._github_token else {}
        self.db.set_service_config("github_trending", True, self.cfg, secrets)

        return {
            "id": did,
            "week_key": week_key,
            "period": p,
            "language": lang,
            "title": title,
            "digest_md": digest_md,
            "model_name": model_name,
            "engine": engine,
            "repo_count": len(repos),
            "created_ts": now,
        }

    # ------------------------------------------------------------------
    #  書籤收藏 CRUD
    # ------------------------------------------------------------------
    def list_bookmarks(self) -> List[Dict[str, Any]]:
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute("SELECT * FROM github_bookmarks ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def upsert_bookmark(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        full_name = str(payload.get("full_name") or "").strip()
        if "/" not in full_name:
            owner = str(payload.get("owner") or "").strip()
            repo = str(payload.get("repo") or "").strip()
        else:
            owner, repo = full_name.split("/", 1)
        o, r = validate_repo_parts(owner, repo)
        fn = f"{o}/{r}"
        url = f"https://github.com/{fn}"
        desc = str(payload.get("description") or "").strip()[:500]
        lang = str(payload.get("language") or "").strip()[:50]
        stars = max(0, int(payload.get("stars") or 0))
        stars_period = max(0, int(payload.get("stars_period") or 0))
        note = str(payload.get("note") or "").strip()[:400]
        tags = str(payload.get("tags") or "").strip()[:160]
        now = time.time()

        with self.db._lock, self.db._connect() as conn:
            conn.execute(
                """INSERT INTO github_bookmarks
                   (full_name, owner, repo, url, description, language, stars, stars_period, note, tags, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(full_name) DO UPDATE SET
                     description=CASE WHEN excluded.description != '' THEN excluded.description ELSE github_bookmarks.description END,
                     language=CASE WHEN excluded.language != '' THEN excluded.language ELSE github_bookmarks.language END,
                     stars=CASE WHEN excluded.stars > 0 THEN excluded.stars ELSE github_bookmarks.stars END,
                     stars_period=excluded.stars_period,
                     note=excluded.note,
                     tags=excluded.tags""",
                (fn, o, r, url, desc, lang, stars, stars_period, note, tags, now),
            )
        return {"status": "saved", "full_name": fn, "bookmarks": self.list_bookmarks()}

    def delete_bookmark(self, owner: str, repo: str) -> Dict[str, Any]:
        o, r = validate_repo_parts(owner, repo)
        fn = f"{o}/{r}"
        with self.db._lock, self.db._connect() as conn:
            conn.execute("DELETE FROM github_bookmarks WHERE full_name = ?", (fn,))
        return {"status": "deleted", "full_name": fn, "bookmarks": self.list_bookmarks()}

    # ------------------------------------------------------------------
    #  背景自動排程（每 6 小時刷新本週榜 + 可選每週定時生成 AI 週報）
    # ------------------------------------------------------------------
    async def check_schedule(self):
        now = time.time()
        if now - self._last_schedule_check < 300:  # 每 5 分鐘才檢查一次，避免輪詢負擔
            return
        self._last_schedule_check = now
        if self._bg_sync_running:
            return

        ttl_sec = max(3600, int(self.cfg.get("auto_sync_hours", 6)) * 3600)
        cached = self._get_cached_entry("weekly", "")
        need_sync = cached is None or (now - cached["fetched_ts"] >= ttl_sec)

        need_digest = False
        if self.cfg.get("weekly_digest_enabled"):
            dt = datetime.datetime.now()
            iso_year, iso_week, _ = dt.isocalendar()
            week_key = f"{iso_year}-W{iso_week:02d}"
            target_day = int(self.cfg.get("weekly_digest_day", 6))
            target_hhmm = str(self.cfg.get("weekly_digest_time") or "20:00")
            if (
                dt.weekday() == target_day
                and dt.strftime("%H:%M") >= target_hhmm
                and self.cfg.get("last_digest_week") != week_key
            ):
                need_digest = True

        if not need_sync and not need_digest:
            return

        async def _bg_job():
            self._bg_sync_running = True
            try:
                if need_sync:
                    await self.sync_repos(period="weekly", language="")
                if need_digest:
                    await self.generate_weekly_digest(period="weekly", language="")
            except Exception as e:
                logger.debug(f"[GitHubTrending] 背景自動同步略過: {e}")
            finally:
                self._bg_sync_running = False

        asyncio.create_task(_bg_job())
