# ==============================================================================
#  Rack Master v14.2 - iOS 12 機櫃點歌台 (YouTube / YouTube Music 音訊串流服務)
#  核心設計：
#    1. 由主控 Pi 4 執行 yt-dlp 解析歌名搜尋、YouTube / YouTube Music 單曲與歌單
#    2. 下載/快取為 iOS 12 Safari 原生硬解的 M4A (AAC) 並以 FileResponse 支援 HTTP 206 Range
#       -> 徹底繞過 iOS 12 WebKit 無法開啟 music.youtube.com 問題，且支援鎖屏背景播放與拖曳進度
#    3. 串流端點採單曲時效 HMAC-SHA256 防盜鏈簽章（免將 JWT 曝露於 URL，兼顧 <audio> 原生相容性）
#    4. 自動 LRU 快取瘦身（上限 60 首）與 SQLite 永久收藏歌單
# ==============================================================================

import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlparse
import urllib.request

logger = logging.getLogger("RackMaster.KioskMusic")

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
ALLOWED_YT_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
FAVS_META_KEY = "rack_kiosk_music_favs_v1"
YTM_AUTH_META_KEY = "rack_kiosk_ytm_auth_v1"
YTM_OAUTH_CLIENT_META_KEY = "rack_kiosk_ytm_oauth_client_v1"
YTM_CACHE_META_KEY = "rack_kiosk_ytm_cache_v1"
MAX_CACHE_FILES = 60
PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,80}$")


def parse_ytm_browser_input(raw_input: str) -> str:
    """彈性解析使用者貼上的 cURL (bash/cmd)、Raw Request Headers 或純 Cookie 字串，產出標準 headers_raw"""
    text = (raw_input or "").strip()
    if not text:
        raise ValueError("請貼上從 music.youtube.com 複製的 cURL 或 Request Headers")

    headers: Dict[str, str] = {}

    # 1. 支援 Chrome / Edge 「複製為 cURL (bash / cmd)」格式（含 -H / --header / -b / --cookie）
    if text.lower().startswith("curl "):
        # 處理 Windows cmd 的 ^ 換行與跳脫字元（^", ^%, ^&, ^(, ^), ^{, ^}, ^\^"）與 bash 的 \ 換行
        cleaned = text.replace("^\r\n", " ").replace("^\n", " ").replace("\\\r\n", " ").replace("\\\n", " ")
        cleaned = cleaned.replace('^\\^"', "'")
        for src, dst in (('^"', '"'), ("^%", "%"), ("^&", "&"), ("^(", "("), ("^)", ")"), ("^{", "{"), ("^}", "}"), ("^[", "["), ("^]", "]")):
            cleaned = cleaned.replace(src, dst)
        # 抓取 -H '...' / -H "..." / --header ...
        for m in re.finditer(r"""(?:-H|--header)\s+(?:'([^']+)'|"([^"]+)")""", cleaned):
            hdr = (m.group(1) or m.group(2) or "").strip()
            if ":" in hdr:
                k, v = hdr.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        # 抓取 -b '...' / --cookie '...'
        for m in re.finditer(r"""(?:-b|--cookie)\s+(?:'([^']+)'|"([^"]+)")""", cleaned):
            ck = (m.group(1) or m.group(2) or "").strip()
            if ck:
                headers["cookie"] = ck
    else:
        # 2. Raw Request Headers（每行 key: value）或純 Cookie 字串
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        parsed_any = False
        for ln in lines:
            if ln.startswith(":"):  # HTTP/2 pseudo-headers (:authority, :method)
                continue
            if ":" in ln:
                k, v = ln.split(":", 1)
                kl = k.strip().lower()
                if kl and " " not in kl and len(kl) <= 40:
                    headers[kl] = v.strip()
                    parsed_any = True
        if not parsed_any and ("SAPISID=" in text or "__Secure-3PAPISID=" in text or "SID=" in text):
            headers["cookie"] = text

    cookie = headers.get("cookie", "").strip()
    if not cookie or ("SAPISID" not in cookie and "SID=" not in cookie):
        raise ValueError("未偵測到有效的 YouTube Music 登入 Cookie（請確認已登入 music.youtube.com 並複製 browse 請求的 cURL 或 Request Headers）")

    # 強制使用桌面版 Chrome User-Agent（避免使用者開著 DevTools 手機模擬器導致 YTM 回傳 Mobile 格式失敗）
    raw_ua = headers.get("user-agent") or ""
    if not raw_ua or "Mobile" in raw_ua or "Android" in raw_ua:
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        )
    else:
        ua = raw_ua
    authuser = headers.get("x-goog-authuser") or "0"
    accept_lang = headers.get("accept-language") or "zh-TW,zh;q=0.9,en;q=0.8"

    out_lines = [
        "accept: */*",
        f"accept-language: {accept_lang}",
        "content-type: application/json",
        f"cookie: {cookie}",
        "origin: https://music.youtube.com",
        "referer: https://music.youtube.com/",
        f"user-agent: {ua}",
        f"x-goog-authuser: {authuser}",
        "x-origin: https://music.youtube.com",
    ]
    if headers.get("authorization"):
        out_lines.append(f"authorization: {headers['authorization']}")
    if headers.get("x-goog-visitor-id"):
        out_lines.append(f"x-goog-visitor-id: {headers['x-goog-visitor-id']}")
    return "\n".join(out_lines)


LRC_LINE_RE = re.compile(r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]")


def parse_lrc_lyrics(lrc_text: str) -> List[Dict[str, Any]]:
    """將標準 LRC ([mm:ss.xx] 歌詞) 解析為按秒數排序之同步歌詞陣列"""
    rows: List[Dict[str, Any]] = []
    for raw_line in (lrc_text or "").splitlines():
        matches = list(LRC_LINE_RE.finditer(raw_line))
        if not matches:
            continue
        text = LRC_LINE_RE.sub("", raw_line).strip()
        if not text:
            continue
        for m in matches:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac = m.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3])
            t_sec = round(mins * 60.0 + secs + ms / 1000.0, 2)
            rows.append({"time": t_sec, "text": text})
    rows.sort(key=lambda x: x["time"])
    return rows


def clean_track_query(title: str, artist: str = "") -> tuple:
    """清除 YouTube 標題常見雜訊 ((Official MV), 【...】, ｜...) 提升 LRCLIB 同步歌詞命中率"""
    t = str(title or "").strip()
    a = str(artist or "").strip()
    # 移除括號內常見 MV / Audio / Lyrics 雜訊
    t = re.sub(r"[\(\[【（][^)\]】）]*(official|mv|music\s*video|lyric|audio|hd|4k|hq|live|ver\.?|feat\.?|ft\.?|pv)[^)\]】）]*[\)\]】）]", " ", t, flags=re.I)
    # 移除「| 官方MV」後綴
    t = re.split(r"\s*[|｜]\s*", t)[0]
    # 若標題本身是 "歌手 - 歌名" 且 artist 未切乾淨，優先切分
    if " - " in t:
        left, right = t.split(" - ", 1)
        if not a or a.lower() in ("youtube music", "various artists") or left.lower() in a.lower():
            a = left.strip() or a
            t = right.strip()
    # 若日文括號「歌名」保留內容
    jp_m = re.search(r"「([^」]{1,60})」", t)
    if jp_m:
        t = jp_m.group(1).strip()
    a = re.sub(r"\s*-\s*Topic$", "", a, flags=re.I)
    a = re.split(r"[,、&/]", a)[0].strip()
    t = re.sub(r"\s+", " ", t).strip()
    return t, a


def _pick_thumb(item: Dict[str, Any], video_id: str = "") -> str:
    thumbs = item.get("thumbnails") or []
    if isinstance(thumbs, list) and thumbs:
        # 選中等大小（約 120-320px）最省 iPhone 6 記憶體又清晰
        best = thumbs[min(len(thumbs) - 1, 1)] if len(thumbs) > 1 else thumbs[0]
        if isinstance(best, dict) and best.get("url"):
            u = str(best["url"]).strip()
            if u.startswith(("https://", "http://")):
                return u
    if video_id and VIDEO_ID_RE.match(video_id):
        return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"
    return ""


def format_duration(secs: Any) -> str:
    try:
        total = int(float(secs))
        if total <= 0:
            return ""
        m, s = divmod(total, 60)
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    except Exception:
        return ""


class KioskMusicService:
    """為 iPhone 6 (iOS 12) /kiosk 副屏提供 YouTube / YouTube Music 搜尋、歌單與 M4A 串流快取"""

    def __init__(self, db, data_dir: Optional[str] = None):
        self.db = db
        base_dir = data_dir or getattr(db, "data_dir", None) or "/tmp"
        self.cache_dir = os.path.join(base_dir, "kiosk_music_cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        self._ytm_home_cache: Optional[Dict[str, Any]] = None
        self._ytm_home_ts: float = 0.0
        self._lyrics_cache: Dict[str, Dict[str, Any]] = {}
        self._locks_guard = threading.Lock()
        self._prepare_locks: Dict[str, threading.Lock] = {}
        self._oauth_sessions: Dict[str, Dict[str, Any]] = {}

    def _get_video_lock(self, video_id: str) -> threading.Lock:
        with self._locks_guard:
            lk = self._prepare_locks.get(video_id)
            if lk is None:
                lk = threading.Lock()
                self._prepare_locks[video_id] = lk
            return lk

    @staticmethod
    def _js_runtime_args() -> List[str]:
        """自動偵測本機 Deno / Node.js 供 yt-dlp 2026+ EJS 解析 YouTube 音訊格式"""
        deno_bin = shutil.which("deno")
        if deno_bin:
            return ["--js-runtimes", f"deno:{deno_bin}"]
        node_bin = shutil.which("node") or shutil.which("nodejs")
        if node_bin:
            return ["--js-runtimes", f"node:{node_bin}"]
        return []

    @staticmethod
    def _ytdlp_cmd() -> List[str]:
        venv_bin = os.path.join(os.path.dirname(sys.executable), "yt-dlp")
        if os.path.exists(venv_bin):
            return [venv_bin]
        found = shutil.which("yt-dlp")
        if found:
            return [found]
        return [sys.executable, "-m", "yt_dlp"]

    @staticmethod
    def validate_video_id(video_id: str) -> str:
        vid = (video_id or "").strip()
        if not VIDEO_ID_RE.match(vid):
            raise ValueError("無效的 YouTube 影片 ID")
        return vid

    @staticmethod
    def is_youtube_url(text: str) -> bool:
        t = (text or "").strip()
        if not t.startswith(("http://", "https://")):
            return False
        host = (urlparse(t).hostname or "").lower()
        return host in ALLOWED_YT_HOSTS

    # ------------------------------------------------------------------
    #  單曲時效 HMAC-SHA256 串流簽章（專供 HTML5 <audio> 標籤使用）
    # ------------------------------------------------------------------
    def sign_stream_url(self, video_id: str, ttl_secs: int = 21600) -> str:
        vid = self.validate_video_id(video_id)
        exp = int(time.time()) + int(ttl_secs)
        msg = f"kiosk_music:{vid}:{exp}".encode("ascii")
        sig = hmac.new(self.db.security.raw_key, msg, hashlib.sha256).hexdigest()[:32]
        return f"/api/kiosk/music/stream/{vid}?exp={exp}&sig={sig}"

    def sign_video_url(self, video_id: str, ttl_secs: int = 21600) -> str:
        vid = self.validate_video_id(video_id)
        exp = int(time.time()) + int(ttl_secs)
        msg = f"kiosk_music:{vid}:{exp}".encode("ascii")
        sig = hmac.new(self.db.security.raw_key, msg, hashlib.sha256).hexdigest()[:32]
        return f"/api/kiosk/music/video/{vid}?exp={exp}&sig={sig}"

    def verify_stream_signature(self, video_id: str, exp: int, sig: str) -> bool:
        try:
            vid = self.validate_video_id(video_id)
            exp_i = int(exp)
        except Exception:
            return False
        if exp_i < int(time.time()) or not sig:
            return False
        msg = f"kiosk_music:{vid}:{exp_i}".encode("ascii")
        expected = hmac.new(self.db.security.raw_key, msg, hashlib.sha256).hexdigest()[:32]
        return hmac.compare_digest(str(sig).strip(), expected)

    # ------------------------------------------------------------------
    #  搜尋歌名或解析 YouTube / YouTube Music 單曲與播放清單網址
    # ------------------------------------------------------------------
    def search_or_resolve(self, query: str, limit: int = 8) -> Dict[str, Any]:
        q = (query or "").strip()
        if not q:
            raise ValueError("請輸入歌名、歌手或 YouTube / YouTube Music 連結")
        if len(q) > 240:
            raise ValueError("查詢字串過長")

        is_url = q.startswith(("http://", "https://"))
        if is_url:
            if not self.is_youtube_url(q):
                raise ValueError("僅允許 YouTube 或 YouTube Music 官方網址")
            target = q
            max_items = 30
        else:
            max_items = max(1, min(12, int(limit or 8)))
            target = f"ytsearch{max_items}:{q}"

        cmd = self._ytdlp_cmd() + [
            "--flat-playlist",
            "--playlist-end",
            str(max_items),
            "--dump-single-json",
            "--no-warnings",
            "--skip-download",
            target,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=28, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            err = (res.stderr or "yt-dlp 查詢失敗").strip()[:200]
            raise RuntimeError(f"搜尋失敗：{err}")

        data = json.loads(res.stdout)
        entries = data.get("entries")
        if not isinstance(entries, list):
            entries = [data]

        tracks: List[Dict[str, Any]] = []
        seen = set()
        for e in entries:
            if not isinstance(e, dict):
                continue
            vid = str(e.get("id") or "").strip()
            if not VIDEO_ID_RE.match(vid) or vid in seen:
                continue
            # 略過純直播間（避免無線串流下載卡住）
            if e.get("live_status") == "is_live":
                continue
            dur = e.get("duration")
            if dur is not None:
                try:
                    if float(dur) > 7200:  # 略過超過 2 小時長影片
                        continue
                except Exception:
                    pass
            seen.add(vid)
            tracks.append({
                "id": vid,
                "title": str(e.get("title") or vid)[:90],
                "artist": str(e.get("uploader") or e.get("channel") or "YouTube Music")[:48],
                "duration": int(float(dur)) if dur else 0,
                "duration_str": format_duration(dur),
                "thumb": _pick_thumb(e, vid),
                "cached": os.path.exists(self._cache_path(vid)),
            })

        return {
            "query": q,
            "is_playlist": is_url and len(tracks) > 1,
            "playlist_title": str(data.get("title") or "")[:80] if is_url else "",
            "tracks": tracks,
        }

    # ------------------------------------------------------------------
    #  準備並快取 M4A 音訊檔（供 iOS 12 Safari 原生 <audio> 206 Range 播放）
    # ------------------------------------------------------------------
    def _cache_path(self, video_id: str) -> str:
        vid = self.validate_video_id(video_id)
        return os.path.join(self.cache_dir, f"{vid}.m4a")

    def _prune_cache(self) -> None:
        try:
            files = [
                os.path.join(self.cache_dir, f)
                for f in os.listdir(self.cache_dir)
                if f.endswith(".m4a")
            ]
            if len(files) <= MAX_CACHE_FILES:
                return
            files.sort(key=lambda p: os.path.getmtime(p))
            for stale in files[: len(files) - MAX_CACHE_FILES]:
                try:
                    os.remove(stale)
                except Exception:
                    pass
        except Exception:
            pass

    def _cleanup_temp_files(self, vid: str) -> None:
        try:
            prefix = f"{vid}."
            for fname in os.listdir(self.cache_dir):
                if fname.startswith(prefix) and fname != f"{vid}.m4a":
                    try:
                        os.remove(os.path.join(self.cache_dir, fname))
                    except Exception:
                        pass
        except Exception:
            pass

    def prepare_audio(self, video_id: str) -> Dict[str, Any]:
        vid = self.validate_video_id(video_id)
        out_path = self._cache_path(vid)
        lock = self._get_video_lock(vid)

        with lock:
            cached = os.path.exists(out_path) and os.path.getsize(out_path) > 4096
            if not cached:
                self._cleanup_temp_files(vid)
                tmp_tmpl = os.path.join(self.cache_dir, f"{vid}.%(ext)s")
                url = f"https://www.youtube.com/watch?v={vid}"
                js_args = self._js_runtime_args()
                common_args = self._ytdlp_cmd() + js_args + [
                    "--extract-audio",
                    "--audio-format",
                    "m4a",
                    "--no-playlist",
                    "--no-warnings",
                    "--retries",
                    "3",
                    "--fragment-retries",
                    "3",
                    "--socket-timeout",
                    "15",
                    "--max-filesize",
                    "45M",
                    "-o",
                    tmp_tmpl,
                ]
                attempts = [
                    common_args + ["-f", "140/bestaudio[ext=m4a]/bestaudio/best", url],
                    common_args + [
                        "--extractor-args",
                        "youtube:player_client=visionos,web_safari,tv",
                        "-f",
                        "140/bestaudio[ext=m4a]/bestaudio/best",
                        url,
                    ],
                    common_args + [
                        "--extractor-args",
                        "youtube:player_client=tv,mweb",
                        "-f",
                        "bestaudio/best",
                        url,
                    ],
                ]
                last_err = "音訊下載失敗"
                for idx, cmd in enumerate(attempts):
                    try:
                        res = subprocess.run(cmd, capture_output=True, text=True, timeout=55, check=False)
                        if os.path.exists(out_path) and os.path.getsize(out_path) > 4096:
                            break
                        last_err = (res.stderr or res.stdout or last_err).strip()[:220]
                    except subprocess.TimeoutExpired:
                        last_err = f"下載逾時 (attempt {idx + 1})"
                    self._cleanup_temp_files(vid)
                    if os.path.exists(out_path) and os.path.getsize(out_path) <= 4096:
                        try:
                            os.remove(out_path)
                        except Exception:
                            pass

                if not (os.path.exists(out_path) and os.path.getsize(out_path) > 4096):
                    logger.warning("KioskMusic prepare_audio failed for %s: %s", vid, last_err)
                    raise RuntimeError(f"音訊解析失敗：{last_err}")
                self._cleanup_temp_files(vid)
                self._prune_cache()
            else:
                try:
                    os.utime(out_path, None)
                except Exception:
                    pass

        return {
            "status": "ready",
            "video_id": vid,
            "cached": cached,
            "size_bytes": os.path.getsize(out_path),
            "stream_url": self.sign_stream_url(vid),
        }

    def get_stream_file(self, video_id: str) -> str:
        path = self._cache_path(video_id)
        if not os.path.exists(path):
            raise FileNotFoundError("音訊快取尚未就緒")
        return path

    # ------------------------------------------------------------------
    #  準備並快取 H.264 + AAC MP4 影片檔（供 iOS 12 iPhone 6 原生 <video> 硬解播放）
    # ------------------------------------------------------------------
    def _video_cache_path(self, video_id: str) -> str:
        vid = self.validate_video_id(video_id)
        return os.path.join(self.cache_dir, f"{vid}.mp4")

    def _prune_video_cache(self, max_videos: int = 12) -> None:
        try:
            files = [
                os.path.join(self.cache_dir, f)
                for f in os.listdir(self.cache_dir)
                if f.endswith(".mp4")
            ]
            if len(files) <= max_videos:
                return
            files.sort(key=lambda p: os.path.getmtime(p))
            for stale in files[: len(files) - max_videos]:
                try:
                    os.remove(stale)
                except Exception:
                    pass
        except Exception:
            pass

    def _cleanup_video_temp_files(self, vid: str) -> None:
        try:
            prefix = f"{vid}.mv."
            for fname in os.listdir(self.cache_dir):
                if fname.startswith(prefix):
                    try:
                        os.remove(os.path.join(self.cache_dir, fname))
                    except Exception:
                        pass
        except Exception:
            pass

    def prepare_video(self, video_id: str) -> Dict[str, Any]:
        vid = self.validate_video_id(video_id)
        out_path = self._video_cache_path(vid)
        lock = self._get_video_lock(f"mv:{vid}")

        with lock:
            cached = os.path.exists(out_path) and os.path.getsize(out_path) > 16384
            if not cached:
                self._cleanup_video_temp_files(vid)
                tmp_tmpl = os.path.join(self.cache_dir, f"{vid}.mv.%(ext)s")
                url = f"https://www.youtube.com/watch?v={vid}"
                js_args = self._js_runtime_args()
                fmt = (
                    "best[ext=mp4][vcodec^=avc1][acodec^=mp4a][height<=720]/"
                    "bestvideo[ext=mp4][vcodec^=avc1][height<=720]+bestaudio[ext=m4a]/"
                    "18/best[ext=mp4][height<=720]"
                )
                common_args = self._ytdlp_cmd() + js_args + [
                    "--merge-output-format",
                    "mp4",
                    "--postprocessor-args",
                    "ffmpeg:-movflags +faststart",
                    "--no-playlist",
                    "--no-warnings",
                    "--retries",
                    "3",
                    "--fragment-retries",
                    "3",
                    "--socket-timeout",
                    "15",
                    "--max-filesize",
                    "120M",
                    "-o",
                    tmp_tmpl,
                ]
                attempts = [
                    common_args + ["-f", fmt, url],
                    common_args + [
                        "--extractor-args",
                        "youtube:player_client=visionos,web_safari,tv",
                        "-f",
                        fmt,
                        url,
                    ],
                    common_args + [
                        "--extractor-args",
                        "youtube:player_client=tv,mweb",
                        "-f",
                        "18/best[ext=mp4][height<=720]",
                        url,
                    ],
                ]
                last_err = "MV 影片下載失敗"
                for idx, cmd in enumerate(attempts):
                    try:
                        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
                        cand = os.path.join(self.cache_dir, f"{vid}.mv.mp4")
                        if os.path.exists(cand) and os.path.getsize(cand) > 16384:
                            os.replace(cand, out_path)
                            break
                        last_err = (res.stderr or res.stdout or last_err).strip()[:220]
                    except subprocess.TimeoutExpired:
                        last_err = f"MV 下載逾時 (attempt {idx + 1})"
                    self._cleanup_video_temp_files(vid)

                if not (os.path.exists(out_path) and os.path.getsize(out_path) > 16384):
                    logger.warning("KioskMusic prepare_video failed for %s: %s", vid, last_err)
                    raise RuntimeError(f"MV 影片解析失敗：{last_err}")
                self._cleanup_video_temp_files(vid)
                self._prune_video_cache()
            else:
                try:
                    os.utime(out_path, None)
                except Exception:
                    pass

        return {
            "status": "ready",
            "video_id": vid,
            "cached": cached,
            "size_bytes": os.path.getsize(out_path),
            "video_url": self.sign_video_url(vid),
        }

    def get_video_file(self, video_id: str) -> str:
        path = self._video_cache_path(video_id)
        if not os.path.exists(path):
            raise FileNotFoundError("MV 影片尚未快取")
        return path

    # ------------------------------------------------------------------
    #  SQLite 永久收藏歌單
    # ------------------------------------------------------------------
    def list_favorites(self) -> List[Dict[str, Any]]:
        raw = self.db.get_meta(FAVS_META_KEY)
        items: List[Dict[str, Any]] = []
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    items = parsed
            except Exception:
                items = []
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            vid = str(it.get("id") or "")
            if not VIDEO_ID_RE.match(vid):
                continue
            out.append({
                "id": vid,
                "title": str(it.get("title") or vid)[:90],
                "artist": str(it.get("artist") or "YouTube Music")[:48],
                "duration_str": str(it.get("duration_str") or ""),
                "thumb": str(it.get("thumb") or f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"),
                "cached": os.path.exists(self._cache_path(vid)),
            })
        return out

    def add_favorite(self, track: Dict[str, Any]) -> List[Dict[str, Any]]:
        vid = self.validate_video_id(str((track or {}).get("id") or ""))
        cur = [t for t in self.list_favorites() if t["id"] != vid]
        cur.insert(0, {
            "id": vid,
            "title": str(track.get("title") or vid)[:90],
            "artist": str(track.get("artist") or "YouTube Music")[:48],
            "duration_str": str(track.get("duration_str") or ""),
            "thumb": str(track.get("thumb") or f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"),
        })
        cur = cur[:80]
        self.db.set_meta(FAVS_META_KEY, json.dumps(cur, ensure_ascii=False))
        return self.list_favorites()

    def remove_favorite(self, video_id: str) -> List[Dict[str, Any]]:
        vid = self.validate_video_id(video_id)
        cur = [t for t in self.list_favorites() if t["id"] != vid]
        self.db.set_meta(FAVS_META_KEY, json.dumps(cur, ensure_ascii=False))
        return self.list_favorites()

    # ==========================================================================
    #  Google 帳號 YouTube Music 個人化推薦 (ytmusicapi + Vault 加密保存)
    # ==========================================================================
    def _load_ytm_record(self) -> Dict[str, Any]:
        raw = self.db.get_meta(YTM_AUTH_META_KEY)
        if not raw:
            return {}
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _load_ytm_oauth_client(self) -> tuple:
        raw = self.db.get_meta(YTM_OAUTH_CLIENT_META_KEY)
        if not raw:
            return "", ""
        try:
            obj = json.loads(raw)
            cid = str(obj.get("client_id") or "").strip()
            csec_enc = str(obj.get("client_secret_enc") or "")
            csec = self.db.security.decrypt_secret(csec_enc) if csec_enc else ""
            return cid, csec
        except Exception:
            return "", ""

    def save_ytm_oauth_client(self, client_id: str, client_secret: str = "") -> Dict[str, Any]:
        cid = (client_id or "").strip()
        csec = (client_secret or "").strip()
        old_cid, old_csec = self._load_ytm_oauth_client()
        if not cid:
            cid = old_cid
        if not csec:
            csec = old_csec
        if not cid or not csec:
            raise ValueError("請填入 Google Cloud OAuth Client ID 與 Client Secret（類型請選「電視和輸入受限裝置」）")
        if len(cid) > 200 or len(csec) > 200:
            raise ValueError("OAuth Client 憑證格式不正確")
        rec = {
            "client_id": cid,
            "client_secret_enc": self.db.security.encrypt_secret(csec),
            "updated_at": int(time.time()),
        }
        self.db.set_meta(YTM_OAUTH_CLIENT_META_KEY, json.dumps(rec, ensure_ascii=False))
        return {"configured": True, "client_id": cid}

    def get_ytm_status(self) -> Dict[str, Any]:
        rec = self._load_ytm_record()
        has_auth = bool(rec.get("auth_enc"))
        cid, csec = self._load_ytm_oauth_client()
        return {
            "linked": has_auth,
            "auth_mode": str(rec.get("auth_mode") or ("browser" if has_auth else "")),
            "account_name": str(rec.get("account_name") or ""),
            "channel_handle": str(rec.get("channel_handle") or ""),
            "updated_at": int(rec.get("updated_at") or 0),
            "oauth_client_configured": bool(cid and csec),
            "oauth_client_id": cid,
        }

    def _build_ytm_client(self):
        try:
            from ytmusicapi import YTMusic
            from ytmusicapi.auth.oauth import OAuthCredentials
        except ImportError:
            raise RuntimeError("主控端尚未安裝 ytmusicapi")
        rec = self._load_ytm_record()
        enc = str(rec.get("auth_enc") or "")
        if not enc:
            raise ValueError("尚未綁定 Google YouTube Music 帳號")
        auth_dict = json.loads(self.db.security.decrypt_secret(enc))

        if rec.get("auth_mode") == "oauth":
            cid, csec = self._load_ytm_oauth_client()
            if not cid or not csec:
                raise ValueError("缺少 Google OAuth Client 設定，請重新進行 Google 登入")
            creds = OAuthCredentials(client_id=cid, client_secret=csec)
            # 若 access_token 即將在 2 分鐘內過期，主動向 Google 換發並回存 Vault（重開機不失效）
            expires_at = float(auth_dict.get("expires_at") or 0)
            if auth_dict.get("refresh_token") and time.time() >= (expires_at - 120):
                try:
                    fresh = creds.refresh_token(auth_dict["refresh_token"])
                    if isinstance(fresh, dict) and fresh.get("access_token"):
                        auth_dict["access_token"] = fresh["access_token"]
                        exp_in = int(fresh.get("expires_in") or 3600)
                        auth_dict["expires_in"] = exp_in
                        auth_dict["expires_at"] = int(time.time()) + exp_in
                        if fresh.get("refresh_token"):
                            auth_dict["refresh_token"] = fresh["refresh_token"]
                        rec["auth_enc"] = self.db.security.encrypt_secret(json.dumps(auth_dict, ensure_ascii=False))
                        rec["updated_at"] = int(time.time())
                        self.db.set_meta(YTM_AUTH_META_KEY, json.dumps(rec, ensure_ascii=False))
                except Exception as e:
                    logger.warning("YTM OAuth token auto-refresh warning: %s", e)
            return YTMusic(auth=auth_dict, oauth_credentials=creds, language="zh_TW")

        auth_dict.pop("content-encoding", None)
        return YTMusic(auth=auth_dict, language="zh_TW")

    def start_ytm_oauth_login(self, client_id: str = "", client_secret: str = "") -> Dict[str, Any]:
        """發起 Google 官方 OAuth 2.0 裝置授權流程（回傳登入網址與 8 碼驗證碼）"""
        try:
            from ytmusicapi.auth.oauth import OAuthCredentials
        except ImportError:
            raise RuntimeError("主控端尚未安裝 ytmusicapi")

        if client_id or client_secret:
            self.save_ytm_oauth_client(client_id, client_secret)
        cid, csec = self._load_ytm_oauth_client()
        if not cid or not csec:
            raise ValueError("請先輸入 Google Cloud OAuth Client ID 與 Client Secret（只需設定一次）")

        creds = OAuthCredentials(client_id=cid, client_secret=csec)
        code_resp = creds.get_code()
        if not isinstance(code_resp, dict) or not code_resp.get("device_code") or not code_resp.get("user_code"):
            err = (code_resp or {}).get("error_description") or (code_resp or {}).get("error") or "Google OAuth 無法產生授權碼，請確認 Client 類型為「電視和輸入受限裝置」且已啟用 YouTube Data API v3"
            raise RuntimeError(str(err))

        # 清理過期暫存 session
        now = time.time()
        self._oauth_sessions = {k: v for k, v in self._oauth_sessions.items() if v.get("expires_at", 0) > now}

        session_id = uuid.uuid4().hex
        expires_in = int(code_resp.get("expires_in") or 1800)
        interval = max(3, int(code_resp.get("interval") or 5))
        verification_url = str(code_resp.get("verification_url") or "https://www.google.com/device")
        user_code = str(code_resp.get("user_code") or "")
        self._oauth_sessions[session_id] = {
            "device_code": str(code_resp["device_code"]),
            "user_code": user_code,
            "verification_url": verification_url,
            "expires_at": now + expires_in,
            "interval": interval,
        }
        return {
            "status": "code_ready",
            "session_id": session_id,
            "user_code": user_code,
            "verification_url": verification_url,
            "verification_url_complete": f"{verification_url}?user_code={user_code}",
            "expires_in": expires_in,
            "interval": interval,
        }

    def poll_ytm_oauth_login(self, session_id: str) -> Dict[str, Any]:
        """輪詢使用者是否已在 Google 頁面點擊允許；授權成功即加密保存 Refresh Token"""
        try:
            from ytmusicapi import YTMusic
            from ytmusicapi.auth.oauth import OAuthCredentials
        except ImportError:
            raise RuntimeError("主控端尚未安裝 ytmusicapi")

        sess = self._oauth_sessions.get((session_id or "").strip())
        if not sess:
            return {"status": "expired", "detail": "登入工作階段不存在或已過期，請重新開始登入"}
        if time.time() >= float(sess.get("expires_at") or 0):
            self._oauth_sessions.pop(session_id, None)
            return {"status": "expired", "detail": "驗證碼已逾時，請重新產生驗證碼"}

        cid, csec = self._load_ytm_oauth_client()
        creds = OAuthCredentials(client_id=cid, client_secret=csec)
        tok = creds.token_from_code(sess["device_code"]) or {}
        err_code = str(tok.get("error") or "")
        if err_code in ("authorization_pending", "slow_down"):
            return {"status": "pending", "interval": int(sess.get("interval") or 5) + (2 if err_code == "slow_down" else 0)}
        if err_code == "access_denied":
            self._oauth_sessions.pop(session_id, None)
            return {"status": "denied", "detail": "您已取消 Google 帳號授權"}
        if err_code == "expired_token":
            self._oauth_sessions.pop(session_id, None)
            return {"status": "expired", "detail": "驗證碼已過期，請重新開始登入"}
        if not tok.get("access_token"):
            detail = tok.get("error_description") or err_code or "Google 尚未回傳授權權杖"
            return {"status": "error", "detail": str(detail)}

        exp_in = int(tok.get("expires_in") or 3600)
        token_dict = {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token") or "",
            "scope": tok.get("scope") or "https://www.googleapis.com/auth/youtube",
            "token_type": tok.get("token_type") or "Bearer",
            "expires_in": exp_in,
            "expires_at": int(time.time()) + exp_in,
        }

        account_name = ""
        channel_handle = ""
        try:
            ch = self._yt_v3_get("channels", {"part": "snippet", "mine": "true"}, token_dict["access_token"])
            items = ch.get("items") or []
            if items and isinstance(items[0], dict):
                sn = items[0].get("snippet") or {}
                account_name = str(sn.get("title") or "")[:48]
                channel_handle = str(sn.get("customUrl") or "")[:48]
        except Exception:
            pass
        if not account_name:
            try:
                ytm = YTMusic(auth=token_dict, oauth_credentials=creds, language="zh_TW")
                info = ytm.get_account_info() or {}
                account_name = str(info.get("accountName") or "")[:48]
                channel_handle = str(info.get("channelHandle") or "")[:48]
            except Exception:
                pass

        rec = {
            "auth_mode": "oauth",
            "auth_enc": self.db.security.encrypt_secret(json.dumps(token_dict, ensure_ascii=False)),
            "account_name": account_name or "Google YouTube Music",
            "channel_handle": channel_handle,
            "updated_at": int(time.time()),
        }
        self.db.set_meta(YTM_AUTH_META_KEY, json.dumps(rec, ensure_ascii=False))
        self._oauth_sessions.pop(session_id, None)
        self._ytm_home_cache = None
        self._ytm_home_ts = 0.0
        # 登入完成立刻預熱 SQLite 持久快取（我喜歡的音樂 & 個人歌單）
        try:
            self.get_ytm_liked(limit=50)
        except Exception:
            pass
        try:
            self.get_ytm_library_playlists(limit=25)
        except Exception:
            pass
        return {"status": "linked", **self.get_ytm_status()}

    def save_ytm_auth(self, raw_input: str) -> Dict[str, Any]:
        """解析 cURL / Headers、即時向 YouTube Music 驗證身分並加密寫入 Vault"""
        try:
            import ytmusicapi
            from ytmusicapi import YTMusic
        except ImportError:
            raise RuntimeError("主控端尚未安裝 ytmusicapi")

        headers_raw = parse_ytm_browser_input(raw_input)
        auth_json_str = ytmusicapi.setup(headers_raw=headers_raw)
        auth_dict = json.loads(auth_json_str)
        auth_dict.pop("content-encoding", None)
        auth_json_str = json.dumps(auth_dict, ensure_ascii=False)

        ytm = YTMusic(auth=auth_dict, language="zh_TW")
        account_name = ""
        channel_handle = ""
        try:
            info = ytm.get_account_info() or {}
            account_name = str(info.get("accountName") or "")[:48]
            channel_handle = str(info.get("channelHandle") or "")[:48]
        except Exception:
            pass

        # 驗證真的能讀取個人化首頁推薦
        home = ytm.get_home(limit=1)
        if not isinstance(home, list):
            raise RuntimeError("YouTube Music 驗證失敗，請確認已登入帳號後重新複製")

        rec = {
            "auth_enc": self.db.security.encrypt_secret(auth_json_str),
            "account_name": account_name or "YouTube Music 帳號",
            "channel_handle": channel_handle,
            "updated_at": int(time.time()),
        }
        self.db.set_meta(YTM_AUTH_META_KEY, json.dumps(rec, ensure_ascii=False))
        self._ytm_home_cache = None
        self._ytm_home_ts = 0.0
        # 綁定成功當下立刻預熱 SQLite 持久快取（我喜歡的音樂 & 個人歌單）
        try:
            self.get_ytm_liked(limit=50)
        except Exception:
            pass
        try:
            self.get_ytm_library_playlists(limit=25)
        except Exception:
            pass
        return {"status": "linked", **self.get_ytm_status()}

    def clear_ytm_auth(self) -> Dict[str, Any]:
        self.db.set_meta(YTM_AUTH_META_KEY, "")
        self._ytm_home_cache = None
        self._ytm_home_ts = 0.0
        return {"status": "unlinked", **self.get_ytm_status()}

    def _normalize_ytm_track(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(item, dict):
            return None
        vid = str(item.get("videoId") or "").strip()
        if not VIDEO_ID_RE.match(vid):
            return None
        artists = item.get("artists") or []
        if isinstance(artists, list):
            artist_str = ", ".join(str(a.get("name") or "") for a in artists if isinstance(a, dict) and a.get("name"))
        else:
            artist_str = str(artists or "")
        dur_str = str(item.get("duration") or "")
        if not dur_str and item.get("duration_seconds"):
            dur_str = format_duration(item.get("duration_seconds"))
        return {
            "id": vid,
            "title": str(item.get("title") or vid)[:90],
            "artist": (artist_str or "YouTube Music")[:48],
            "duration_str": dur_str,
            "thumb": _pick_thumb(item, vid),
            "cached": os.path.exists(self._cache_path(vid)),
        }

    # ------------------------------------------------------------------
    #  Google 官方 YouTube Data API v3 (OAuth 2.0 正式授權，自動續期、永不過期)
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_iso8601_duration(iso_str: str) -> int:
        m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", str(iso_str or "").strip())
        if not m:
            return 0
        h = int(m.group(1) or 0)
        mn = int(m.group(2) or 0)
        s = int(m.group(3) or 0)
        return h * 3600 + mn * 60 + s

    @staticmethod
    def _yt_v3_thumb(snippet: Dict[str, Any], vid: str = "") -> str:
        thumbs = (snippet or {}).get("thumbnails") or {}
        for k in ("medium", "high", "standard", "default"):
            u = (thumbs.get(k) or {}).get("url")
            if u:
                return str(u)
        return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else ""

    def _yt_v3_get(self, resource: str, params: Dict[str, Any], access_token: str) -> Dict[str, Any]:
        qs = urlencode({k: str(v) for k, v in params.items() if v is not None})
        url = f"https://www.googleapis.com/youtube/v3/{resource}?{qs}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
                "User-Agent": "RackMaster/13.0",
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_valid_oauth_access_token(self) -> Optional[Tuple[str, str]]:
        raw = self.db.get_meta(YTM_AUTH_META_KEY)
        if not raw:
            return None
        try:
            rec = json.loads(raw)
        except Exception:
            return None
        if rec.get("auth_mode") != "oauth":
            return None
        auth_json = self.db.security.decrypt_secret(rec.get("auth_enc", ""))
        if not auth_json:
            return None
        auth_dict = json.loads(auth_json)
        cid, csec = self._load_ytm_oauth_client()
        expires_at = float(auth_dict.get("expires_at") or 0)
        if auth_dict.get("refresh_token") and cid and csec and time.time() >= (expires_at - 120):
            try:
                from ytmusicapi.auth.oauth import OAuthCredentials
                creds = OAuthCredentials(client_id=cid, client_secret=csec)
                fresh = creds.refresh_token(auth_dict["refresh_token"])
                if isinstance(fresh, dict) and fresh.get("access_token"):
                    auth_dict["access_token"] = fresh["access_token"]
                    exp_in = int(fresh.get("expires_in") or 3600)
                    auth_dict["expires_in"] = exp_in
                    auth_dict["expires_at"] = int(time.time()) + exp_in
                    if fresh.get("refresh_token"):
                        auth_dict["refresh_token"] = fresh["refresh_token"]
                    rec["auth_enc"] = self.db.security.encrypt_secret(json.dumps(auth_dict, ensure_ascii=False))
                    rec["updated_at"] = int(time.time())
                    self.db.set_meta(YTM_AUTH_META_KEY, json.dumps(rec, ensure_ascii=False))
            except Exception as e:
                logger.warning("YTM OAuth token refresh failed: %s", e)
        tok = str(auth_dict.get("access_token") or "")
        if not tok:
            return None
        acct = str(rec.get("account_name") or "Google YouTube Music")
        # 若先前儲存的是預設名稱，順便補抓真實頻道名稱
        if acct in ("", "Google YouTube Music"):
            try:
                ch = self._yt_v3_get("channels", {"part": "snippet", "mine": "true"}, tok)
                items = ch.get("items") or []
                if items and isinstance(items[0], dict):
                    real_name = str((items[0].get("snippet") or {}).get("title") or "").strip()[:48]
                    if real_name:
                        acct = real_name
                        rec["account_name"] = real_name
                        self.db.set_meta(YTM_AUTH_META_KEY, json.dumps(rec, ensure_ascii=False))
            except Exception:
                pass
        return tok, acct

    @staticmethod
    def _is_pure_music_item(sn: Dict[str, Any], dur_s: int) -> bool:
        """僅保留 YouTube 官方音樂分類 (categoryId == '10')，並剔除開箱/Vlog/評測等非音樂影片"""
        cat_id = str(sn.get("categoryId") or "").strip()
        title = str(sn.get("title") or "").strip()
        channel = str(sn.get("channelTitle") or "").strip()
        t_low = title.lower()
        c_low = channel.lower()

        # 必須為 YouTube 官方音樂分類 (10)，或是明確標註 - Topic / VEVO / Official MV 的音樂頻道
        is_music_cat = (cat_id == "10")
        is_topic_or_vevo = c_low.endswith(" - topic") or "vevo" in c_low
        if not is_music_cat and not is_topic_or_vevo:
            return False

        # 排除明顯的非音樂開箱 / 旅遊 / 評測 / Vlog 關鍵字（除非明確標註 MV / 翻唱 / 歌詞）
        non_music_kw = ("開箱", "快閃", "對決", "評測", "實測", "vlog", "日常", "挑戰", "拆解", "攻略", "podcast", "記者會", "訪談")
        music_override = ("mv", "music video", "official audio", "cover", "翻唱", "歌詞", "lyrics", "主題曲", "片尾曲", "插曲")
        if any(k in t_low for k in non_music_kw) and not any(m in t_low for m in music_override):
            return False

        # 排除過短片段 (< 35 秒) 或超過 15 分鐘的非音樂長片（除非是合輯/精選/Live）
        if dur_s > 0:
            if dur_s < 35:
                return False
            long_ok = ("mix", "playlist", "專輯", "合輯", "精選", "串燒", "medley", "concert", "live", "音樂會", "演唱會", "bgm", "lofi", "lo-fi")
            if dur_s > 900 and not any(k in t_low for k in long_ok):
                return False

        return True

    def _yt_v3_liked(self, tok: str, limit: int = 40) -> Dict[str, Any]:
        lim = max(10, min(50, int(limit or 40)))
        tracks: List[Dict[str, Any]] = []
        seen = set()
        page_token = ""
        filtered_out = 0

        # 自動翻頁最多 4 頁 (200 部按讚影片)，確保剔除非音樂影片後仍能補滿純音樂清單
        for _ in range(4):
            params = {"part": "snippet,contentDetails", "myRating": "like", "maxResults": 50}
            if page_token:
                params["pageToken"] = page_token
            data = self._yt_v3_get("videos", params, tok)
            items = data.get("items") or []
            for it in items:
                vid = str(it.get("id") or "").strip()
                if not VIDEO_ID_RE.match(vid) or vid in seen:
                    continue
                seen.add(vid)
                sn = it.get("snippet") or {}
                dur_s = self._parse_iso8601_duration((it.get("contentDetails") or {}).get("duration", ""))
                if not self._is_pure_music_item(sn, dur_s):
                    filtered_out += 1
                    continue
                artist = str(sn.get("channelTitle") or "YouTube Music").replace(" - Topic", "").strip()[:48]
                tracks.append({
                    "id": vid,
                    "title": str(sn.get("title") or vid)[:90],
                    "artist": artist or "YouTube Music",
                    "duration": dur_s,
                    "duration_str": format_duration(dur_s),
                    "thumb": self._yt_v3_thumb(sn, vid),
                    "cached": os.path.exists(self._cache_path(vid)),
                })
                if len(tracks) >= lim:
                    break
            page_token = str(data.get("nextPageToken") or "").strip()
            if len(tracks) >= lim or not page_token:
                break

        if tracks:
            self._save_ytm_cache({"liked_tracks": tracks, "liked_title": "我喜歡的音樂"})
        return {"title": "我喜歡的音樂", "tracks": tracks, "filtered_non_music": filtered_out}

    def _yt_v3_playlists(self, tok: str, limit: int = 25) -> Dict[str, Any]:
        lim = max(5, min(50, int(limit or 25)))
        data = self._yt_v3_get("playlists", {"part": "snippet,contentDetails", "mine": "true", "maxResults": lim}, tok)
        out: List[Dict[str, Any]] = []
        for it in (data.get("items") or []):
            pid = str(it.get("id") or "").strip()
            if not pid or not PLAYLIST_ID_RE.match(pid):
                continue
            sn = it.get("snippet") or {}
            cnt = (it.get("contentDetails") or {}).get("itemCount")
            sub = f"{cnt} 首曲目" if cnt is not None else "播放清單"
            out.append({
                "playlist_id": pid,
                "title": str(sn.get("title") or pid)[:64],
                "sub": sub,
                "thumb": self._yt_v3_thumb(sn),
            })
        if out:
            self._save_ytm_cache({"library_playlists": out})
        return {"playlists": out}

    def _yt_v3_playlist_tracks(self, tok: str, pid: str, limit: int = 40) -> Dict[str, Any]:
        lim = max(10, min(50, int(limit or 40)))
        pl_title = pid
        try:
            meta = self._yt_v3_get("playlists", {"part": "snippet", "id": pid}, tok)
            mitems = meta.get("items") or []
            if mitems:
                pl_title = str((mitems[0].get("snippet") or {}).get("title") or pid)[:80]
        except Exception:
            pass
        data = self._yt_v3_get("playlistItems", {"part": "snippet,contentDetails", "playlistId": pid, "maxResults": lim}, tok)
        tracks: List[Dict[str, Any]] = []
        seen = set()
        for it in (data.get("items") or []):
            sn = it.get("snippet") or {}
            cd = it.get("contentDetails") or {}
            vid = str(cd.get("videoId") or (sn.get("resourceId") or {}).get("videoId") or "").strip()
            if not VIDEO_ID_RE.match(vid) or vid in seen:
                continue
            title = str(sn.get("title") or "").strip()
            if title in ("Deleted video", "Private video"):
                continue
            seen.add(vid)
            artist = str(sn.get("videoOwnerChannelTitle") or sn.get("channelTitle") or "YouTube Music").replace(" - Topic", "").strip()[:48]
            tracks.append({
                "id": vid,
                "title": (title or vid)[:90],
                "artist": artist or "YouTube Music",
                "duration": 0,
                "duration_str": "",
                "thumb": self._yt_v3_thumb(sn, vid),
                "cached": os.path.exists(self._cache_path(vid)),
            })
        return {"playlist_id": pid, "title": pl_title, "tracks": tracks}

    def get_ytm_home(self, force: bool = False) -> Dict[str, Any]:
        """抓取已綁定帳號的個人首頁推薦、快速選歌與專屬歌單（快取 10 分鐘）"""
        now = time.time()
        if not force and self._ytm_home_cache and (now - self._ytm_home_ts < 600):
            return dict(self._ytm_home_cache)

        oauth_pair = self._get_valid_oauth_access_token()
        if oauth_pair is not None:
            tok, acct = oauth_pair
            liked_res = self._yt_v3_liked(tok, limit=24)
            pl_res = self._yt_v3_playlists(tok, limit=12)
            tracks = list(liked_res.get("tracks") or [])
            playlists = list(pl_res.get("playlists") or [])
            shelves_out: List[Dict[str, Any]] = []
            if tracks:
                shelves_out.append({"title": "快速選歌（你喜歡的音樂）", "kind": "tracks", "items": tracks[:18]})
            if playlists:
                shelves_out.append({"title": "你的專屬歌單", "kind": "playlists", "items": playlists[:12]})
                # 順手展開第一個個人歌單作為第二排快速選歌
                try:
                    first_pl = self._yt_v3_playlist_tracks(tok, playlists[0]["playlist_id"], limit=12)
                    fp_tracks = first_pl.get("tracks") or []
                    if fp_tracks:
                        shelves_out.append({"title": first_pl.get("title") or playlists[0]["title"], "kind": "tracks", "items": fp_tracks[:12]})
                except Exception:
                    pass
            res = {
                "linked": True,
                "account_name": acct,
                "tracks": tracks[:30],
                "playlists": playlists[:12],
                "shelves": shelves_out[:6],
                "updated_at": int(now),
            }
            self._ytm_home_cache = res
            self._ytm_home_ts = now
            return dict(res)

        try:
            ytm = self._build_ytm_client()
            raw_shelves = ytm.get_home(limit=4) or []
        except Exception as e:
            if self._is_ytm_auth_expired_error(e):
                return {
                    "linked": True,
                    "auth_expired": True,
                    "account_name": self.get_ytm_status().get("account_name", ""),
                    "tracks": [],
                    "playlists": [],
                    "shelves": [],
                    "notice": "Google 登入憑證已過期，請在電腦端重新以 Google OAuth 登入；目前仍可直接使用上方搜尋列播放任何歌曲。",
                    "updated_at": int(now),
                }
            raise
        tracks: List[Dict[str, Any]] = []
        playlists: List[Dict[str, Any]] = []
        shelves_out: List[Dict[str, Any]] = []
        seen_vids = set()
        seen_pids = set()

        for shelf in raw_shelves:
            if not isinstance(shelf, dict):
                continue
            shelf_title = str(shelf.get("title") or "為你推薦")[:40]
            shelf_tracks: List[Dict[str, Any]] = []
            shelf_playlists: List[Dict[str, Any]] = []
            for it in (shelf.get("contents") or []):
                if not isinstance(it, dict):
                    continue
                tr = self._normalize_ytm_track(it)
                if tr:
                    tr_copy = {**tr, "shelf": shelf_title}
                    shelf_tracks.append(tr_copy)
                    if tr["id"] not in seen_vids:
                        seen_vids.add(tr["id"])
                        tracks.append(tr_copy)
                    continue
                pid = str(it.get("playlistId") or "").strip()
                if pid and PLAYLIST_ID_RE.match(pid):
                    pl_obj = {
                        "playlist_id": pid,
                        "title": str(it.get("title") or "推薦合輯")[:64],
                        "sub": str(it.get("description") or shelf_title)[:60],
                        "thumb": _pick_thumb(it),
                    }
                    shelf_playlists.append(pl_obj)
                    if pid not in seen_pids:
                        seen_pids.add(pid)
                        playlists.append(pl_obj)
            if shelf_tracks:
                shelves_out.append({"title": shelf_title, "kind": "tracks", "items": shelf_tracks[:16]})
            elif shelf_playlists:
                shelves_out.append({"title": shelf_title, "kind": "playlists", "items": shelf_playlists[:12]})

        res = {
            "linked": True,
            "account_name": self.get_ytm_status().get("account_name", ""),
            "tracks": tracks[:30],
            "playlists": playlists[:12],
            "shelves": shelves_out[:6],
            "updated_at": int(now),
        }
        self._ytm_home_cache = res
        self._ytm_home_ts = now
        return dict(res)

    def _load_ytm_cache(self) -> Dict[str, Any]:
        raw = self.db.get_meta(YTM_CACHE_META_KEY)
        if not raw:
            return {}
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _save_ytm_cache(self, patch: Dict[str, Any]) -> None:
        try:
            cur = self._load_ytm_cache()
            cur.update(patch)
            cur["updated_at"] = int(time.time())
            self.db.set_meta(YTM_CACHE_META_KEY, json.dumps(cur, ensure_ascii=False))
        except Exception:
            pass

    @staticmethod
    def _is_ytm_auth_expired_error(err: Exception) -> bool:
        s = str(err or "")
        return any(
            kw in s
            for kw in (
                "signInEndpoint",
                "登入即可",
                "Sign in",
                "twoColumnBrowseResultsRenderer",
                "multiPageMenuRenderer",
                "HTTP 400",
                "HTTP 401",
                "HTTP 403",
                "invalid argument",
            )
        )

    def _enrich_cached_flag(self, tracks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for t in tracks:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            out.append({**t, "cached": os.path.exists(self._cache_path(t["id"]))})
        return out

    def get_ytm_liked(self, limit: int = 40) -> Dict[str, Any]:
        lim = max(10, min(80, int(limit or 40)))
        oauth_pair = self._get_valid_oauth_access_token()
        if oauth_pair is not None:
            return self._yt_v3_liked(oauth_pair[0], limit=lim)
        try:
            ytm = self._build_ytm_client()
            try:
                pl = ytm.get_liked_songs(limit=lim) or {}
            except Exception:
                pl = ytm.get_playlist("LM", limit=lim) or {}
            tracks = []
            seen = set()
            for it in (pl.get("tracks") or []):
                tr = self._normalize_ytm_track(it)
                if tr and tr["id"] not in seen:
                    seen.add(tr["id"])
                    tracks.append(tr)
            if tracks:
                self._save_ytm_cache({"liked_tracks": tracks, "liked_title": str(pl.get("title") or "我喜歡的音樂")})
            return {
                "title": str(pl.get("title") or "我喜歡的音樂"),
                "tracks": tracks,
            }
        except Exception as e:
            if self._is_ytm_auth_expired_error(e):
                cached = self._load_ytm_cache()
                cached_tracks = self._enrich_cached_flag(cached.get("liked_tracks") or [])
                notice = "Google 登入憑證已過期（瀏覽器自動輪替了 Cookie）。請用「無痕視窗」登入 music.youtube.com 複製一次 cURL 重新綁定，複製完直接關閉無痕視窗（勿按登出）即可維持 1–2 年。"
                return {
                    "title": str(cached.get("liked_title") or "我喜歡的音樂"),
                    "tracks": cached_tracks,
                    "stale": bool(cached_tracks),
                    "auth_expired": True,
                    "notice": notice,
                }
            raise

    def get_ytm_library_playlists(self, limit: int = 25) -> Dict[str, Any]:
        lim = max(5, min(50, int(limit or 25)))
        oauth_pair = self._get_valid_oauth_access_token()
        if oauth_pair is not None:
            return self._yt_v3_playlists(oauth_pair[0], limit=lim)
        try:
            ytm = self._build_ytm_client()
            pls = ytm.get_library_playlists(limit=lim) or []
            out = []
            for p in pls:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("playlistId") or "").strip()
                if not pid or not PLAYLIST_ID_RE.match(pid):
                    continue
                out.append({
                    "playlist_id": pid,
                    "title": str(p.get("title") or pid)[:64],
                    "sub": str(p.get("count") or p.get("description") or "播放清單")[:48],
                    "thumb": _pick_thumb(p),
                })
            if out:
                self._save_ytm_cache({"library_playlists": out})
                return {"playlists": out}
            # 若回傳空清單且帳號驗不過，改回退 SQLite 歷史快取並提示重新綁定
            try:
                ytm.get_account_info()
            except Exception:
                cached = self._load_ytm_cache()
                cached_pls = cached.get("library_playlists") or []
                notice = "Google 登入憑證已過期，請用「無痕視窗」登入 music.youtube.com 重新複製 cURL 綁定（複製後直接關閉視窗勿登出，可長期有效）。"
                return {
                    "playlists": cached_pls,
                    "stale": bool(cached_pls),
                    "auth_expired": True,
                    "notice": notice,
                }
            return {"playlists": out}
        except Exception as e:
            if self._is_ytm_auth_expired_error(e):
                cached = self._load_ytm_cache()
                cached_pls = cached.get("library_playlists") or []
                notice = "Google 登入憑證已過期，請用「無痕視窗」登入 music.youtube.com 重新複製 cURL 綁定（複製後直接關閉視窗勿登出）。"
                if cached_pls:
                    return {"playlists": cached_pls, "stale": True, "auth_expired": True, "notice": notice}
                raise RuntimeError(notice)
            raise

    def get_ytm_playlist_tracks(self, playlist_id: str, limit: int = 40) -> Dict[str, Any]:
        pid = (playlist_id or "").strip()
        if not PLAYLIST_ID_RE.match(pid):
            raise ValueError("無效的播放清單 ID")
        oauth_pair = self._get_valid_oauth_access_token()
        if oauth_pair is not None:
            return self._yt_v3_playlist_tracks(oauth_pair[0], pid, limit=limit)
        ytm = self._build_ytm_client()
        pl = ytm.get_playlist(pid, limit=max(10, min(80, int(limit or 40)))) or {}
        tracks = []
        seen = set()
        for it in (pl.get("tracks") or []):
            tr = self._normalize_ytm_track(it)
            if tr and tr["id"] not in seen:
                seen.add(tr["id"])
                tracks.append(tr)
        return {
            "playlist_id": pid,
            "title": str(pl.get("title") or pid)[:64],
            "tracks": tracks,
        }

    # ==========================================================================
    #  YTM-Immersion 雙引擎逐行同步歌詞 (LRCLIB + YouTube Music 原生歌詞)
    # ==========================================================================
    def _fetch_lrclib(self, clean_title: str, clean_artist: str, duration: int = 0) -> Optional[Dict[str, Any]]:
        if not clean_title:
            return None
        headers = {"User-Agent": "RackMaster-YTM-Immersion/14.3"}

        # 1) 精準匹配 /api/get
        if clean_artist:
            qs = {"track_name": clean_title, "artist_name": clean_artist}
            if duration and duration > 15:
                qs["duration"] = str(int(duration))
            try:
                req = urllib.request.Request(f"https://lrclib.net/api/get?{urlencode(qs)}", headers=headers)
                data = json.loads(urllib.request.urlopen(req, timeout=6).read().decode("utf-8", "ignore"))
                if isinstance(data, dict):
                    if data.get("syncedLyrics"):
                        lines = parse_lrc_lyrics(data["syncedLyrics"])
                        if lines:
                            return {"synced": True, "source": "LRCLIB", "lines": lines, "plain": data.get("plainLyrics") or ""}
                    if data.get("plainLyrics"):
                        return {"synced": False, "source": "LRCLIB", "lines": [], "plain": data["plainLyrics"]}
            except Exception:
                pass

        # 2) 模糊搜尋 /api/search
        q_str = f"{clean_title} {clean_artist}".strip()
        try:
            req = urllib.request.Request(f"https://lrclib.net/api/search?{urlencode({'q': q_str})}", headers=headers)
            items = json.loads(urllib.request.urlopen(req, timeout=6).read().decode("utf-8", "ignore"))
            if isinstance(items, list) and items:
                # 優先挑有 syncedLyrics 且長度最接近者
                best_synced = None
                best_plain = None
                for it in items[:8]:
                    if not isinstance(it, dict):
                        continue
                    if it.get("syncedLyrics") and best_synced is None:
                        lines = parse_lrc_lyrics(it["syncedLyrics"])
                        if lines:
                            best_synced = {"synced": True, "source": "LRCLIB", "lines": lines, "plain": it.get("plainLyrics") or ""}
                    elif it.get("plainLyrics") and best_plain is None:
                        best_plain = {"synced": False, "source": "LRCLIB", "lines": [], "plain": it["plainLyrics"]}
                return best_synced or best_plain
        except Exception:
            pass
        return None

    def _fetch_ytm_native_lyrics(self, video_id: str) -> Optional[Dict[str, Any]]:
        try:
            ytm = self._build_ytm_client()
        except Exception:
            try:
                from ytmusicapi import YTMusic
                ytm = YTMusic(language="zh_TW")
            except Exception:
                return None
        try:
            wp = ytm.get_watch_playlist(videoId=video_id, limit=1) or {}
            lyr_id = wp.get("lyrics")
            if not lyr_id:
                return None
            lyr = ytm.get_lyrics(lyr_id, timestamps=True)
            if not isinstance(lyr, dict):
                return None
            raw_lyrics = lyr.get("lyrics")
            if isinstance(raw_lyrics, list) and raw_lyrics:
                lines = []
                for entry in raw_lyrics:
                    txt = getattr(entry, "text", None) if not isinstance(entry, dict) else entry.get("text")
                    st = getattr(entry, "start_time", None) if not isinstance(entry, dict) else entry.get("start_time")
                    if txt and st is not None:
                        lines.append({"time": round(float(st) / 1000.0, 2), "text": str(txt).strip()})
                if lines:
                    return {"synced": True, "source": "YouTube Music", "lines": lines, "plain": "\n".join(x["text"] for x in lines)}
            if isinstance(raw_lyrics, str) and raw_lyrics.strip():
                return {"synced": False, "source": "YouTube Music", "lines": [], "plain": raw_lyrics.strip()}
        except Exception as e:
            logger.debug(f"[KioskMusic] YTM lyrics fallback skipped: {e}")
        return None

    def get_synced_lyrics(self, video_id: str, title: str = "", artist: str = "", duration: int = 0) -> Dict[str, Any]:
        vid = self.validate_video_id(video_id)
        if vid in self._lyrics_cache:
            return dict(self._lyrics_cache[vid])

        clean_t, clean_a = clean_track_query(title, artist)
        res = self._fetch_lrclib(clean_t, clean_a, duration=duration)
        # 若 LRCLIB 只找到純文字（無時間軸），再嘗試 YTM 原生同步歌詞
        if not res or not res.get("synced"):
            ytm_res = self._fetch_ytm_native_lyrics(vid)
            if ytm_res and (ytm_res.get("synced") or not res):
                res = ytm_res

        if not res:
            res = {"synced": False, "source": "", "lines": [], "plain": ""}
        out = {"video_id": vid, "query_title": clean_t, "query_artist": clean_a, **res}
        if len(self._lyrics_cache) > 120:
            self._lyrics_cache.clear()
        self._lyrics_cache[vid] = out
        return dict(out)
