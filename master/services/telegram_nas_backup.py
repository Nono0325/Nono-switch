# ==============================================================================
#  Rack Master - Telegram 影片 / 照片 / 檔案自動備份至 NAS 背景服務
#  支援：Photo (最高畫質) / Video / Video Note / Document / Audio / Voice
#  安全：支援 Chat ID 白名單、自動依年月分類、20MB Bot API 上限友善提示
# ==============================================================================

import asyncio
import datetime
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("RackMaster.TelegramNasBackup")

CFG_KEY = "rack_tg_nas_backup_cfg_v1"
LOG_KEY = "rack_tg_nas_backup_log_v1"
OFFSET_KEY = "rack_tg_nas_backup_offset_v1"

DEFAULT_CFG = {
    "enabled": False,
    "bot_token": "",
    "bot_username": "",
    "allowed_chat_ids": "",
    "share_id": "__home__",
    "nas_username": "",
    "subfolder": "Telegram_Backup",
}


def _safe_filename(name: str, fallback: str = "file.bin") -> str:
    base = os.path.basename(str(name or "").strip())
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", base).strip(" .")
    return base[:120] if base else fallback


def _tg_api_json(token: str, method: str, params: Optional[dict] = None, timeout: int = 35) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(params or {}).encode("utf-8") if params else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "RackMaster-TGBackup/1.0"} if data else {"User-Agent": "RackMaster-TGBackup/1.0"},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _tg_download_file(token: str, file_path: str, timeout: int = 60) -> bytes:
    safe_fp = urllib.parse.quote(file_path.lstrip("/"), safe="/")
    url = f"https://api.telegram.org/file/bot{token}/{safe_fp}"
    req = urllib.request.Request(url, headers={"User-Agent": "RackMaster-TGBackup/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class TelegramNasBackupService:
    def __init__(self, listener):
        self.listener = listener
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_error = ""
        self._last_poll_ts = 0

    def _get_cfg_raw(self) -> Dict[str, Any]:
        raw = self.listener.db.get_meta(CFG_KEY)
        cfg = dict(DEFAULT_CFG)
        if raw:
            try:
                d = json.loads(raw)
                if isinstance(d, dict):
                    cfg.update(d)
            except Exception:
                pass
        return cfg

    def _save_cfg_raw(self, cfg: Dict[str, Any]):
        self.listener.db.set_meta(CFG_KEY, json.dumps(cfg, ensure_ascii=False))

    def _get_logs(self) -> List[Dict[str, Any]]:
        raw = self.listener.db.get_meta(LOG_KEY)
        if not raw:
            return []
        try:
            v = json.loads(raw)
            return v if isinstance(v, list) else []
        except Exception:
            return []

    def _append_log(self, entry: Dict[str, Any]):
        logs = self._get_logs()
        logs.insert(0, entry)
        self.listener.db.set_meta(LOG_KEY, json.dumps(logs[:80], ensure_ascii=False))

    def get_status(self) -> Dict[str, Any]:
        cfg = self._get_cfg_raw()
        tok = str(cfg.get("bot_token") or "")
        masked = ("***" + tok[-6:]) if len(tok) > 10 else ("***" if tok else "")
        logs = self._get_logs()
        return {
            "enabled": bool(cfg.get("enabled")),
            "running": self._running,
            "bot_token": masked,
            "bot_token_set": bool(tok),
            "bot_username": cfg.get("bot_username") or "",
            "allowed_chat_ids": cfg.get("allowed_chat_ids") or "",
            "share_id": cfg.get("share_id") or "__home__",
            "nas_username": cfg.get("nas_username") or "",
            "subfolder": cfg.get("subfolder") or "Telegram_Backup",
            "last_error": self._last_error,
            "last_poll_ts": self._last_poll_ts,
            "total_backed_up": len(logs),
            "recent_logs": logs[:25],
        }

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self._get_cfg_raw()
        p = payload or {}
        if "bot_token" in p:
            t = str(p.get("bot_token") or "").strip()
            if t and not t.startswith("***"):
                cfg["bot_token"] = t
            elif t == "":
                cfg["bot_token"] = ""
        if "allowed_chat_ids" in p:
            cfg["allowed_chat_ids"] = str(p.get("allowed_chat_ids") or "").strip()[:200]
        if "share_id" in p:
            cfg["share_id"] = str(p.get("share_id") or "__home__").strip()[:64]
        if "nas_username" in p:
            cfg["nas_username"] = str(p.get("nas_username") or "").strip()[:64]
        if "subfolder" in p:
            sf = re.sub(r'[\\:*?"<>|]+', "", str(p.get("subfolder") or "Telegram_Backup")).strip("/ ")
            cfg["subfolder"] = sf or "Telegram_Backup"
        if "enabled" in p:
            cfg["enabled"] = bool(p.get("enabled"))
        self._save_cfg_raw(cfg)

        if cfg["enabled"] and cfg["bot_token"]:
            self.start()
        else:
            self.stop()
        return self.get_status()

    async def test_bot(self, token_override: str = "") -> Dict[str, Any]:
        cfg = self._get_cfg_raw()
        tok = token_override.strip() if (token_override and not token_override.startswith("***")) else str(cfg.get("bot_token") or "")
        if not tok:
            return {"ok": False, "error": "請先輸入 Telegram Bot Token"}
        try:
            res = await asyncio.to_thread(_tg_api_json, tok, "getMe", None, 10)
            if res.get("ok") and res.get("result"):
                uname = res["result"].get("username") or ""
                cfg["bot_username"] = uname
                self._save_cfg_raw(cfg)
                return {"ok": True, "username": uname, "first_name": res["result"].get("first_name", "")}
            return {"ok": False, "error": str(res.get("description") or "Token 無效")}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def start(self):
        if self._task and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self._task = loop.create_task(self._poll_loop())
        except RuntimeError:
            pass

    def stop(self):
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None

    def _resolve_target_nas_user(self, cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        users = self.listener.nas_portal.list_users_admin()
        active = [u for u in users if u.get("status") == "active"]
        if not active:
            return None
        want = (cfg.get("nas_username") or "").strip().lower()
        if want:
            for u in active:
                if str(u.get("username") or "").lower() == want:
                    return u
        for u in active:
            if u.get("role") == "admin":
                return u
        return active[0]

    def _extract_media_item(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if msg.get("photo"):
            ph = msg["photo"][-1]
            return {"kind": "photo", "file_id": ph["file_id"], "file_size": ph.get("file_size", 0), "name": "photo.jpg"}
        if msg.get("video"):
            v = msg["video"]
            return {"kind": "video", "file_id": v["file_id"], "file_size": v.get("file_size", 0), "name": v.get("file_name") or "video.mp4"}
        if msg.get("video_note"):
            vn = msg["video_note"]
            return {"kind": "video", "file_id": vn["file_id"], "file_size": vn.get("file_size", 0), "name": "video_note.mp4"}
        if msg.get("document"):
            d = msg["document"]
            return {"kind": "file", "file_id": d["file_id"], "file_size": d.get("file_size", 0), "name": d.get("file_name") or "document.bin"}
        if msg.get("audio"):
            a = msg["audio"]
            return {"kind": "audio", "file_id": a["file_id"], "file_size": a.get("file_size", 0), "name": a.get("file_name") or "audio.mp3"}
        if msg.get("voice"):
            vc = msg["voice"]
            return {"kind": "audio", "file_id": vc["file_id"], "file_size": vc.get("file_size", 0), "name": "voice.ogg"}
        return None

    async def _handle_message(self, token: str, cfg: Dict[str, Any], msg: Dict[str, Any]):
        chat_id = str((msg.get("chat") or {}).get("id") or "")
        from_id = str((msg.get("from") or {}).get("id") or "")
        if not chat_id:
            return

        # 白名單檢查
        allow_raw = str(cfg.get("allowed_chat_ids") or "").strip()
        if allow_raw:
            allowed = {x.strip() for x in re.split(r"[,;\s]+", allow_raw) if x.strip()}
            if chat_id not in allowed and from_id not in allowed:
                return

        text = str(msg.get("text") or "").strip()
        if text.startswith("/id") or text.startswith("/start"):
            await asyncio.to_thread(
                _tg_api_json,
                token,
                "sendMessage",
                {"chat_id": chat_id, "text": f"Rack NAS 備份機器人已連線。\n您的 Chat ID：{chat_id}\n直接傳送或轉發照片、影片或檔案給我即可自動備份至 NAS。"},
                10,
            )
            return
        if text.startswith("/status"):
            cnt = len(self._get_logs())
            await asyncio.to_thread(
                _tg_api_json,
                token,
                "sendMessage",
                {"chat_id": chat_id, "text": f"NAS 備份運行中 · 目標資料夾：{cfg.get('subfolder') or 'Telegram_Backup'} · 累計已備份 {cnt} 個檔案。"},
                10,
            )
            return

        media = self._extract_media_item(msg)
        if not media:
            return

        if media["file_size"] and media["file_size"] > 20 * 1024 * 1024:
            await asyncio.to_thread(
                _tg_api_json,
                token,
                "sendMessage",
                {"chat_id": chat_id, "text": f"無法備份 {media['name']}：Telegram 官方 Bot API 單檔下載上限為 20 MB，較大影片請直接從 NAS 網頁上傳。"},
                10,
            )
            return

        nas_user = self._resolve_target_nas_user(cfg)
        if not nas_user:
            self._last_error = "找不到啟用中的 NAS 使用者，請先在 NAS 建立帳號"
            return

        try:
            finfo = await asyncio.to_thread(_tg_api_json, token, "getFile", {"file_id": media["file_id"]}, 15)
            fp = (finfo.get("result") or {}).get("file_path")
            if not fp:
                raise RuntimeError("無法取得 Telegram 檔案下載路徑")
            raw_bytes = await asyncio.to_thread(_tg_download_file, token, fp, 60)

            now_dt = datetime.datetime.now()
            ym = now_dt.strftime("%Y-%m")
            stamp = now_dt.strftime("%Y%m%d_%H%M%S")
            ext_from_fp = os.path.splitext(fp)[1]
            orig_name = _safe_filename(media["name"], f"{media['kind']}{ext_from_fp or '.bin'}")
            if "." not in orig_name and ext_from_fp:
                orig_name += ext_from_fp

            share_id = cfg.get("share_id") or "__home__"
            base_sub = (cfg.get("subfolder") or "Telegram_Backup").strip("/")
            dir_rel = f"{base_sub}/{ym}"
            file_rel = f"{dir_rel}/{stamp}_{orig_name}"

            # 確保資料夾存在
            for dpath in (base_sub, dir_rel):
                try:
                    await self.listener.nas_portal.fs_mkdir(nas_user, share_id, dpath, ip="telegram")
                except Exception:
                    pass

            # 寫入 NAS（支援跨節點與本機）
            await self.listener.nas_portal.fs_upload_chunk(
                nas_user, share_id, file_rel, raw_bytes, offset=0, truncate=True, ip="telegram"
            )

            size_mb = len(raw_bytes) / (1024 * 1024)
            self._append_log({
                "ts": int(time.time()),
                "kind": media["kind"],
                "name": f"{stamp}_{orig_name}",
                "path": file_rel,
                "share_id": share_id,
                "size_bytes": len(raw_bytes),
                "chat_id": chat_id,
            })
            self._last_error = ""
            await asyncio.to_thread(
                _tg_api_json,
                token,
                "sendMessage",
                {"chat_id": chat_id, "text": f"已備份至 NAS：{file_rel} ({size_mb:.2f} MB)"},
                10,
            )
        except Exception as e:
            self._last_error = str(e)[:160]
            logger.warning("Telegram NAS backup error: %s", e)
            try:
                await asyncio.to_thread(
                    _tg_api_json,
                    token,
                    "sendMessage",
                    {"chat_id": chat_id, "text": f"備份失敗：{str(e)[:120]}"},
                    10,
                )
            except Exception:
                pass

    async def _poll_loop(self):
        self._running = True
        self._last_error = ""
        try:
            offset = int(self.listener.db.get_meta(OFFSET_KEY) or 0)
        except Exception:
            offset = 0

        logger.info("Telegram NAS Backup polling started.")
        while self._running:
            cfg = self._get_cfg_raw()
            token = str(cfg.get("bot_token") or "").strip()
            if not cfg.get("enabled") or not token:
                break
            try:
                res = await asyncio.to_thread(
                    _tg_api_json,
                    token,
                    "getUpdates",
                    {"offset": offset, "timeout": 25, "allowed_updates": ["message"]},
                    35,
                )
                self._last_poll_ts = int(time.time())
                if res.get("ok"):
                    for upd in (res.get("result") or []):
                        uid = int(upd.get("update_id") or 0)
                        if uid >= offset:
                            offset = uid + 1
                            self.listener.db.set_meta(OFFSET_KEY, str(offset))
                        msg = upd.get("message")
                        if isinstance(msg, dict):
                            await self._handle_message(token, cfg, msg)
                else:
                    self._last_error = str(res.get("description") or "Telegram API 錯誤")[:120]
                    await asyncio.sleep(5)
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._last_error = str(e)[:120]
                await asyncio.sleep(5)

        self._running = False
        logger.info("Telegram NAS Backup polling stopped.")
