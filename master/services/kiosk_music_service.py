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
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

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
MAX_CACHE_FILES = 60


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

    def prepare_audio(self, video_id: str) -> Dict[str, Any]:
        vid = self.validate_video_id(video_id)
        out_path = self._cache_path(vid)
        cached = os.path.exists(out_path) and os.path.getsize(out_path) > 4096

        if not cached:
            tmp_tmpl = os.path.join(self.cache_dir, f"{vid}.%(ext)s")
            url = f"https://www.youtube.com/watch?v={vid}"
            cmd = self._ytdlp_cmd() + [
                "-f",
                "140/bestaudio[ext=m4a]/bestaudio",
                "--extract-audio",
                "--audio-format",
                "m4a",
                "--no-playlist",
                "--no-warnings",
                "--max-filesize",
                "45M",
                "-o",
                tmp_tmpl,
                url,
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=65, check=False)
            if not (os.path.exists(out_path) and os.path.getsize(out_path) > 4096):
                err = (res.stderr or res.stdout or "音訊下載失敗").strip()[:220]
                raise RuntimeError(f"音訊解析失敗：{err}")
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
        })
        cur = cur[:80]
        self.db.set_meta(FAVS_META_KEY, json.dumps(cur, ensure_ascii=False))
        return self.list_favorites()

    def remove_favorite(self, video_id: str) -> List[Dict[str, Any]]:
        vid = self.validate_video_id(video_id)
        cur = [t for t in self.list_favorites() if t["id"] != vid]
        self.db.set_meta(FAVS_META_KEY, json.dumps(cur, ensure_ascii=False))
        return self.list_favorites()
