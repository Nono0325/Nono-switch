# ==============================================================================
#  Rack Master v12.3 - Femme Soule (法姆・蘇爾) Discord AI 陪聊機器人管理服務
#  提供：
#    - systemd 服務狀態監控、一鍵啟動 / 重啟 / 停止與即時日誌
#    - .env 機櫃 AI 路由 / 模型 / 遮罩金鑰安全讀寫 (chmod 600)
#    - runtime_settings.json 角色人設 / 病嬌度 / 稱呼 / 溫度熱更新（免重啟生效）
#    - 群魔殿常客好感度 / 醉意調整、記憶清除與專屬吧台頻道管理
# ==============================================================================

import json
import os
import sqlite3
import subprocess
import time
from typing import Any, Dict, List

SERVICE_NAME = "pandemonium-bot.service"
ALLOWED_ACTIONS = ("start", "stop", "restart")
SECRET_ENV_KEYS = ("DISCORD_BOT_TOKEN", "GEMINI_API_KEY", "OPENAI_API_KEY")

DEFAULT_ENV: Dict[str, str] = {
    "DISCORD_BOT_TOKEN": "",
    "AI_PROVIDER": "auto",
    "OLLAMA_ENDPOINTS": "http://127.0.0.1:8080/api/ollama-pool,http://127.0.0.1:11434",
    "OLLAMA_MODEL": "qwen2.5:14b",
    "OLLAMA_FALLBACK_MODELS": "qwen3:8b,qwen2.5:7b,gemma3:4b",
    "OLLAMA_TIMEOUT_SEC": "90",
    "GEMINI_API_KEY": "",
    "GEMINI_MODEL": "gemini-2.5-flash",
    "OPENAI_API_KEY": "",
    "OPENAI_BASE_URL": "https://api.openai.com/v1",
    "OPENAI_MODEL": "gpt-4o-mini",
    "BOT_DB_PATH": "data/pandemonium.db",
    "MAX_HISTORY_TURNS": "12",
    "USER_COOLDOWN_SEC": "6.0",
    "MAX_CONCURRENT_AI": "2",
    "AI_TEMPERATURE": "0.85",
    "TIPSINESS_DECAY_PER_HOUR": "8.0",
}

DEFAULT_RUNTIME: Dict[str, Any] = {
    "call_user_as": "達令",
    "yandere_level": 3,
    "reply_length": "medium",
    "send_images": True,
    "custom_prompt": "",
    "temperature": 0.85,
    "cooldown_sec": 2.5,
    "max_history_turns": 10,
    "tipsiness_decay_per_hour": 8.0,
    "status_text": "群魔殿的微醺夜話 | /chat",
}

MOOD_SLOTS: List[Dict[str, str]] = [
    {"id": "smug", "label": "微醒魅惑 (微笑晃酒)", "emoji": "🍸"},
    {"id": "happy", "label": "開心乾杯 (舉杯甜笑)", "emoji": "🥂"},
    {"id": "tipsy", "label": "微醺臉紅 (托腮撩人)", "emoji": "🍷"},
    {"id": "yandere", "label": "病嬌狂愛 (紅瞳凝視)", "emoji": "🖤"},
    {"id": "drunk", "label": "醉倒撒嬌 (迷糊趴吧台)", "emoji": "💫"},
    {"id": "pout", "label": "鼓臉嬌嗔 (吃醋撒嬌)", "emoji": "💢"},
    {"id": "gentle", "label": "溫柔關心 (暖心遞飲)", "emoji": "🕯️"},
    {"id": "surprise", "label": "驚訝睜眼 (意外好奇)", "emoji": "✨"},
]
VALID_MOOD_IDS = {m["id"] for m in MOOD_SLOTS}


class FemmeBotService:
    """Rack Master 內建管理《酒鬼女神的酒詭》Femme Soule Discord AI 機器人之核心服務"""

    def __init__(self, repo_root: str):
        self.repo_root = repo_root
        self.bot_dir = os.path.join(repo_root, "bots", "pandemonium_bot")
        self.env_path = os.path.join(self.bot_dir, ".env")
        self.data_dir = os.path.join(self.bot_dir, "data")
        self.assets_dir = os.path.join(self.bot_dir, "assets", "moods")
        self.custom_assets_dir = os.path.join(self.assets_dir, "custom")
        self.runtime_path = os.path.join(self.data_dir, "runtime_settings.json")
        self.db_path = os.path.join(self.data_dir, "pandemonium.db")

    # ------------------------------------------------------------------
    #  .env 讀取與遮罩安全寫入
    # ------------------------------------------------------------------
    def _read_env_raw(self) -> Dict[str, str]:
        data = dict(DEFAULT_ENV)
        if os.path.isfile(self.env_path):
            try:
                with open(self.env_path, "r", encoding="utf-8", errors="replace") as f:
                    for ln in f:
                        s = ln.strip()
                        if not s or s.startswith("#") or "=" not in s:
                            continue
                        k, v = s.split("=", 1)
                        k = k.strip()
                        if k:
                            data[k] = v.strip()
            except Exception:
                pass
        return data

    def _write_env_raw(self, data: Dict[str, str]) -> None:
        os.makedirs(self.bot_dir, exist_ok=True)
        lines = [
            "# Managed by Rack Master Web Console (chmod 600)",
        ]
        ordered_keys = list(DEFAULT_ENV.keys()) + [k for k in data.keys() if k not in DEFAULT_ENV]
        for k in ordered_keys:
            val = str(data.get(k, "")).replace("\r", "").replace("\n", "")
            lines.append(f"{k}={val}")
        with open(self.env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        if os.name != "nt":
            try:
                os.chmod(self.env_path, 0o600)
            except Exception:
                pass

    def get_sanitized_env(self) -> Dict[str, Any]:
        raw = self._read_env_raw()
        out: Dict[str, Any] = {}
        for k, v in raw.items():
            if k in SECRET_ENV_KEYS:
                out[k] = "********" if v else ""
                out[f"{k}_SET"] = bool(v)
            else:
                out[k] = v
        return out

    # ------------------------------------------------------------------
    #  runtime_settings.json 角色熱更新設定
    # ------------------------------------------------------------------
    def get_runtime_settings(self) -> Dict[str, Any]:
        merged = dict(DEFAULT_RUNTIME)
        if os.path.isfile(self.runtime_path):
            try:
                with open(self.runtime_path, "r", encoding="utf-8") as f:
                    raw = json.load(f) or {}
                if isinstance(raw, dict):
                    merged.update({k: v for k, v in raw.items() if v is not None})
            except Exception:
                pass
        return merged

    def _write_runtime_settings(self, rt: Dict[str, Any]) -> Dict[str, Any]:
        os.makedirs(self.data_dir, exist_ok=True)
        clean = {
            "call_user_as": str(rt.get("call_user_as") or "達令").strip()[:20] or "達令",
            "yandere_level": max(1, min(5, int(rt.get("yandere_level") or 3))),
            "reply_length": str(rt.get("reply_length") or "medium").strip().lower()
            if str(rt.get("reply_length") or "medium").strip().lower() in ("short", "medium", "long")
            else "medium",
            "send_images": bool(rt.get("send_images", True)),
            "custom_prompt": str(rt.get("custom_prompt") or "").strip()[:1200],
            "temperature": round(max(0.1, min(1.3, float(rt.get("temperature") or 0.85))), 2),
            "cooldown_sec": round(max(1.0, min(60.0, float(rt.get("cooldown_sec") or 6.0))), 1),
            "max_history_turns": max(4, min(30, int(rt.get("max_history_turns") or 12))),
            "tipsiness_decay_per_hour": round(max(0.0, min(50.0, float(rt.get("tipsiness_decay_per_hour") or 8.0))), 1),
            "status_text": str(rt.get("status_text") or "群魔殿的微醺夜話 | /chat").strip()[:120] or "群魔殿的微醺夜話 | /chat",
        }
        with open(self.runtime_path, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
        return clean

    # ------------------------------------------------------------------
    #  systemd 服務狀態 / 控制 / 即時日誌
    # ------------------------------------------------------------------
    def get_service_status(self) -> Dict[str, Any]:
        installed = os.path.isfile(os.path.join(self.bot_dir, "bot.py"))
        env_raw = self._read_env_raw()
        token_configured = bool(env_raw.get("DISCORD_BOT_TOKEN"))

        if os.name == "nt":
            return {
                "installed": installed,
                "token_configured": token_configured,
                "active": False,
                "state": "windows_dev",
                "pid": 0,
                "memory_mb": 0.0,
                "message_content_enabled": None,
                "bot_identity": "Femme Soule (Dev Mode)",
            }

        state = "inactive"
        pid = 0
        mem_mb = 0.0
        try:
            p = subprocess.run(
                ["systemctl", "show", SERVICE_NAME, "-p", "ActiveState,MainPID,MemoryCurrent"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4,
            )
            for ln in (p.stdout or "").splitlines():
                if "=" not in ln:
                    continue
                k, v = ln.split("=", 1)
                if k == "ActiveState":
                    state = v.strip()
                elif k == "MainPID" and v.strip().isdigit():
                    pid = int(v.strip())
                elif k == "MemoryCurrent" and v.strip().isdigit():
                    mem_mb = round(int(v.strip()) / (1024 * 1024), 1)
        except Exception:
            pass

        bot_identity = ""
        msg_content = None
        try:
            jl = subprocess.run(
                ["journalctl", "-u", SERVICE_NAME, "-n", "30", "--no-pager", "-o", "cat"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4,
            )
            for ln in reversed((jl.stdout or "").splitlines()):
                if "Logged in as " in ln:
                    part = ln.split("Logged in as ", 1)[1]
                    bot_identity = part.split(" | ", 1)[0].strip()
                    if "message_content=True" in ln:
                        msg_content = True
                    elif "message_content=False" in ln:
                        msg_content = False
                    break
        except Exception:
            pass

        return {
            "installed": installed,
            "token_configured": token_configured,
            "active": state == "active",
            "state": state,
            "pid": pid,
            "memory_mb": mem_mb,
            "message_content_enabled": msg_content,
            "bot_identity": bot_identity,
        }

    def control_service(self, action: str) -> Dict[str, Any]:
        act = (action or "").strip().lower()
        if act not in ALLOWED_ACTIONS:
            raise ValueError(f"不支援的操作: {act}")
        if os.name == "nt":
            return {"status": "ok", "action": act, "note": "Windows 開發環境不執行 systemctl", "service": self.get_service_status()}

        p = subprocess.run(
            ["sudo", "-n", "/usr/bin/systemctl", act, SERVICE_NAME],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20,
        )
        if p.returncode != 0:
            err = (p.stderr or p.stdout or f"rc={p.returncode}").strip()
            raise RuntimeError(f"控制 {SERVICE_NAME} ({act}) 失敗：{err[:300]}")
        time.sleep(1.5)
        return {"status": "ok", "action": act, "service": self.get_service_status()}

    def get_logs(self, lines: int = 40) -> Dict[str, Any]:
        lim = max(10, min(150, int(lines or 40)))
        if os.name == "nt":
            return {"lines": ["[Windows Dev Mode] 即時 journalctl 日誌將於 Pi 4 Master 實機顯示。"], "count": 1}
        try:
            p = subprocess.run(
                ["journalctl", "-u", SERVICE_NAME, "-n", str(lim), "--no-pager", "-o", "short-iso"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5,
            )
            arr = (p.stdout or p.stderr or "").splitlines()
        except Exception as e:
            arr = [f"[Error] {e}"]
        return {"lines": arr[-lim:], "count": len(arr)}

    # ------------------------------------------------------------------
    #  SQLite 常客與專屬頻道查詢與管理
    # ------------------------------------------------------------------
    def _open_bot_db(self):
        if not os.path.isfile(self.db_path):
            return None
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def get_users_and_channels(self) -> Dict[str, Any]:
        conn = self._open_bot_db()
        if conn is None:
            return {"users": [], "channels": [], "stats": {"total_users": 0, "total_messages": 0, "total_drinks": 0}}
        try:
            users = [
                dict(r)
                for r in conn.execute(
                    "SELECT user_id, display_name, tipsiness, affection, drinks_offered, total_messages, last_interaction_ts "
                    "FROM user_profiles ORDER BY affection DESC, total_messages DESC LIMIT 30"
                ).fetchall()
            ]
            channels = [
                dict(r)
                for r in conn.execute(
                    "SELECT channel_id, guild_id, added_ts FROM tavern_channels ORDER BY added_ts DESC"
                ).fetchall()
            ]
            row_st = conn.execute(
                "SELECT COUNT(*) AS u, COALESCE(SUM(total_messages),0) AS m, COALESCE(SUM(drinks_offered),0) AS d FROM user_profiles"
            ).fetchone()
            stats = {
                "total_users": int(row_st["u"]),
                "total_messages": int(row_st["m"]),
                "total_drinks": int(row_st["d"]),
            }
            return {"users": users, "channels": channels, "stats": stats}
        finally:
            conn.close()

    def update_user_profile(self, user_id: str, affection: int = None, tipsiness: float = None) -> Dict[str, Any]:
        conn = self._open_bot_db()
        if conn is None:
            raise FileNotFoundError("尚未建立機器人資料庫")
        try:
            uid = str(user_id).strip()
            row = conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (uid,)).fetchone()
            if not row:
                raise KeyError(f"找不到使用者 {uid}")
            new_aff = max(0, min(99999, int(affection))) if affection is not None else int(row["affection"])
            new_tip = round(max(0.0, min(100.0, float(tipsiness))), 1) if tipsiness is not None else float(row["tipsiness"])
            conn.execute(
                "UPDATE user_profiles SET affection = ?, tipsiness = ?, last_interaction_ts = ? WHERE user_id = ?",
                (new_aff, new_tip, time.time(), uid),
            )
            conn.commit()
            return {"status": "ok", "user_id": uid, "affection": new_aff, "tipsiness": new_tip}
        finally:
            conn.close()

    def clear_user_memory(self, user_id: str) -> Dict[str, Any]:
        conn = self._open_bot_db()
        if conn is None:
            return {"status": "ok", "deleted": 0}
        try:
            cur = conn.execute("DELETE FROM chat_history WHERE user_id = ?", (str(user_id).strip(),))
            conn.commit()
            return {"status": "ok", "deleted": cur.rowcount}
        finally:
            conn.close()

    def remove_tavern_channel(self, channel_id: str) -> Dict[str, Any]:
        conn = self._open_bot_db()
        if conn is None:
            return {"status": "ok", "removed": False}
        try:
            cur = conn.execute("DELETE FROM tavern_channels WHERE channel_id = ?", (str(channel_id).strip(),))
            conn.commit()
            return {"status": "ok", "removed": cur.rowcount > 0}
        finally:
            conn.close()

    # ------------------------------------------------------------------
    #  整合總覽 & 儲存設定
    # ------------------------------------------------------------------
    def save_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        env_in = payload.get("env") or {}
        rt_in = payload.get("runtime") or {}
        restart_bot = bool(payload.get("restart_bot", False))

        env_changed = False
        if isinstance(env_in, dict) and env_in:
            cur_env = self._read_env_raw()
            for k in DEFAULT_ENV.keys():
                if k not in env_in:
                    continue
                val = str(env_in[k] if env_in[k] is not None else "").strip()
                if k in SECRET_ENV_KEYS:
                    # 空白或遮罩星號不覆蓋現有金鑰；傳入 "__CLEAR__" 才清空
                    if val == "__CLEAR__":
                        if cur_env.get(k):
                            cur_env[k] = ""
                            env_changed = True
                    elif val and val != "********":
                        if cur_env.get(k) != val:
                            cur_env[k] = val
                            env_changed = True
                else:
                    if k == "AI_PROVIDER" and val not in ("auto", "ollama", "gemini", "openai"):
                        val = "auto"
                    if cur_env.get(k) != val:
                        cur_env[k] = val
                        env_changed = True
            if env_changed or not os.path.isfile(self.env_path):
                self._write_env_raw(cur_env)

        cur_rt = self.get_runtime_settings()
        old_status_txt = cur_rt.get("status_text")
        merged_rt = dict(cur_rt)
        if isinstance(rt_in, dict):
            merged_rt.update({k: v for k, v in rt_in.items() if k in DEFAULT_RUNTIME})
        saved_rt = self._write_runtime_settings(merged_rt)
        status_txt_changed = saved_rt.get("status_text") != old_status_txt

        restarted = False
        restart_note = ""
        if (restart_bot or env_changed or status_txt_changed) and os.name != "nt":
            st = self.get_service_status()
            if st.get("active") or restart_bot:
                try:
                    self.control_service("restart")
                    restarted = True
                except Exception as e:
                    restart_note = str(e)

        return {
            "status": "ok",
            "env_changed": env_changed,
            "restarted": restarted,
            "restart_note": restart_note,
            "overview": self.get_overview(),
        }

    # ------------------------------------------------------------------
    #  情緒立繪圖庫管理 (8 種情緒多貼圖池預覽 / 自訂上傳 / 還原預設)
    # ------------------------------------------------------------------
    def _list_mood_files(self, mood_id: str) -> List[Dict[str, Any]]:
        if mood_id not in VALID_MOOD_IDS:
            raise ValueError(f"無效的情緒代碼: {mood_id}")
        items: List[Dict[str, Any]] = []
        allowed = (".gif", ".webp", ".png", ".jpg", ".jpeg")
        for is_custom, d in ((True, self.custom_assets_dir), (False, self.assets_dir)):
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                stem, ext = os.path.splitext(fn)
                if ext.lower() not in allowed:
                    continue
                if stem == mood_id or stem.startswith(f"{mood_id}_"):
                    p = os.path.join(d, fn)
                    if os.path.isfile(p):
                        items.append({"path": p, "filename": fn, "is_custom": is_custom})
        return items

    def list_mood_gallery(self) -> List[Dict[str, Any]]:
        out = []
        for slot in MOOD_SLOTS:
            mid = slot["id"]
            files = self._list_mood_files(mid)
            first = files[0] if files else None
            has_custom = any(f["is_custom"] for f in files)
            variants = [
                {
                    "idx": idx,
                    "filename": f["filename"],
                    "is_custom": f["is_custom"],
                    "size_kb": round(os.path.getsize(f["path"]) / 1024.0, 1),
                    "image_url": f"/api/femme-bot/moods/{mid}/image?idx={idx}&t={int(os.path.getmtime(f['path']))}",
                }
                for idx, f in enumerate(files)
            ]
            out.append({
                "id": mid,
                "label": slot["label"],
                "emoji": slot["emoji"],
                "available": len(files) > 0,
                "count": len(files),
                "is_custom": has_custom,
                "size_kb": variants[0]["size_kb"] if variants else 0.0,
                "image_url": variants[0]["image_url"] if variants else "",
                "variants": variants,
            })
        return out

    def get_mood_image_path(self, mood_id: str, idx: int = 0) -> str:
        files = self._list_mood_files(mood_id)
        if not files:
            raise FileNotFoundError(f"尚未提供 {mood_id} 立繪圖片")
        safe_idx = max(0, min(len(files) - 1, int(idx or 0)))
        return files[safe_idx]["path"]

    def save_custom_mood_image(self, mood_id: str, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
        if mood_id not in VALID_MOOD_IDS:
            raise ValueError(f"無效的情緒代碼: {mood_id}")
        if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
            raise ValueError("圖片檔案大小需介於 1 Byte 至 8 MB 之間")
        ext = os.path.splitext(filename or "")[1].lower()
        if ext not in (".gif", ".jpg", ".jpeg", ".png", ".webp"):
            raise ValueError("僅支援 GIF / JPG / PNG / WEBP 圖片格式")
        os.makedirs(self.custom_assets_dir, exist_ok=True)
        for old_ext in (".gif", ".jpg", ".jpeg", ".png", ".webp"):
            old_p = os.path.join(self.custom_assets_dir, f"{mood_id}{old_ext}")
            if os.path.isfile(old_p):
                os.remove(old_p)
        dst = os.path.join(self.custom_assets_dir, f"{mood_id}{ext}")
        with open(dst, "wb") as f:
            f.write(raw_bytes)
        return {"status": "ok", "mood_id": mood_id, "moods": self.list_mood_gallery()}

    def reset_custom_mood_image(self, mood_id: str) -> Dict[str, Any]:
        if mood_id not in VALID_MOOD_IDS:
            raise ValueError(f"無效的情緒代碼: {mood_id}")
        removed = False
        for old_ext in (".gif", ".jpg", ".jpeg", ".png", ".webp"):
            old_p = os.path.join(self.custom_assets_dir, f"{mood_id}{old_ext}")
            if os.path.isfile(old_p):
                os.remove(old_p)
                removed = True
        return {"status": "ok", "removed": removed, "moods": self.list_mood_gallery()}

    def get_overview(self) -> Dict[str, Any]:
        uc = self.get_users_and_channels()
        return {
            "service": self.get_service_status(),
            "env": self.get_sanitized_env(),
            "runtime": self.get_runtime_settings(),
            "users": uc["users"],
            "channels": uc["channels"],
            "stats": uc["stats"],
            "moods": self.list_mood_gallery(),
        }
