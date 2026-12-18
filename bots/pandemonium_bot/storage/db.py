"""SQLite persistence for Femme Soule AI Companion (affection, tipsiness, memory, tavern channels)."""

import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Set


class CompanionDB:
    def __init__(self, db_path: str = "data/pandemonium.db", tipsiness_decay_per_hour: float = 8.0):
        self.db_path = db_path
        self.decay_per_hour = max(0.0, float(tipsiness_decay_per_hour))
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_profiles (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT DEFAULT '',
                    tipsiness REAL NOT NULL DEFAULT 20.0,
                    affection INTEGER NOT NULL DEFAULT 0,
                    drinks_offered INTEGER NOT NULL DEFAULT 0,
                    total_messages INTEGER NOT NULL DEFAULT 0,
                    last_interaction_ts REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_user_ts ON chat_history(user_id, id DESC);

                CREATE TABLE IF NOT EXISTS tavern_channels (
                    channel_id TEXT PRIMARY KEY,
                    guild_id TEXT NOT NULL,
                    added_ts REAL NOT NULL
                );
                """
            )

    def get_profile(self, user_id: str, display_name: str = "") -> Dict[str, Any]:
        uid = str(user_id)
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM user_profiles WHERE user_id = ?", (uid,)).fetchone()
            if not row:
                conn.execute(
                    """INSERT INTO user_profiles
                       (user_id, display_name, tipsiness, affection, drinks_offered, total_messages, last_interaction_ts)
                       VALUES (?, ?, 20.0, 0, 0, 0, ?)""",
                    (uid, display_name or "達令", now),
                )
                return {
                    "user_id": uid,
                    "display_name": display_name or "達令",
                    "tipsiness": 20.0,
                    "affection": 0,
                    "drinks_offered": 0,
                    "total_messages": 0,
                    "last_interaction_ts": now,
                }

            # Apply natural sobering decay over elapsed hours
            last_ts = float(row["last_interaction_ts"] or now)
            elapsed_h = max(0.0, (now - last_ts) / 3600.0)
            decayed_tipsy = max(10.0, float(row["tipsiness"]) - elapsed_h * self.decay_per_hour)
            name_val = display_name or row["display_name"] or "達令"
            if abs(decayed_tipsy - float(row["tipsiness"])) >= 0.5 or (display_name and display_name != row["display_name"]):
                conn.execute(
                    "UPDATE user_profiles SET tipsiness = ?, display_name = ?, last_interaction_ts = ? WHERE user_id = ?",
                    (round(decayed_tipsy, 1), name_val, now, uid),
                )
            return {
                "user_id": uid,
                "display_name": name_val,
                "tipsiness": round(decayed_tipsy, 1),
                "affection": int(row["affection"]),
                "drinks_offered": int(row["drinks_offered"]),
                "total_messages": int(row["total_messages"]),
                "last_interaction_ts": now,
            }

    def record_interaction(
        self,
        user_id: str,
        display_name: str,
        user_msg: str,
        bot_reply: str,
        tipsiness_delta: float = 2.0,
        affection_delta: int = 2,
        drinks_delta: int = 0,
        max_history_turns: int = 12,
    ) -> Dict[str, Any]:
        prof = self.get_profile(user_id, display_name)
        uid = str(user_id)
        now = time.time()
        new_tipsy = max(0.0, min(100.0, round(prof["tipsiness"] + tipsiness_delta, 1)))
        new_aff = max(0, prof["affection"] + affection_delta)
        new_drinks = prof["drinks_offered"] + max(0, drinks_delta)
        new_total = prof["total_messages"] + 1

        with self._lock, self._connect() as conn:
            conn.execute(
                """UPDATE user_profiles
                   SET display_name = ?, tipsiness = ?, affection = ?, drinks_offered = ?,
                       total_messages = ?, last_interaction_ts = ?
                   WHERE user_id = ?""",
                (display_name or prof["display_name"], new_tipsy, new_aff, new_drinks, new_total, now, uid),
            )
            conn.execute(
                "INSERT INTO chat_history (user_id, role, content, ts) VALUES (?, 'user', ?, ?)",
                (uid, user_msg, now),
            )
            conn.execute(
                "INSERT INTO chat_history (user_id, role, content, ts) VALUES (?, 'assistant', ?, ?)",
                (uid, bot_reply, now + 0.001),
            )
            # Prune old turns beyond 2 * max_history_turns + buffer
            keep_rows = max(12, max_history_turns * 2 + 4)
            conn.execute(
                """DELETE FROM chat_history
                   WHERE user_id = ? AND id NOT IN (
                       SELECT id FROM chat_history WHERE user_id = ? ORDER BY id DESC LIMIT ?
                   )""",
                (uid, uid, keep_rows),
            )

        prof.update(
            {
                "tipsiness": new_tipsy,
                "affection": new_aff,
                "drinks_offered": new_drinks,
                "total_messages": new_total,
                "last_interaction_ts": now,
            }
        )
        return prof

    def adjust_tipsiness(self, user_id: str, display_name: str, delta: float, drinks_delta: int = 0, affection_delta: int = 0) -> Dict[str, Any]:
        prof = self.get_profile(user_id, display_name)
        uid = str(user_id)
        now = time.time()
        new_tipsy = max(0.0, min(100.0, round(prof["tipsiness"] + delta, 1)))
        new_aff = max(0, prof["affection"] + affection_delta)
        new_drinks = prof["drinks_offered"] + max(0, drinks_delta)
        with self._lock, self._connect() as conn:
            conn.execute(
                """UPDATE user_profiles
                   SET display_name = ?, tipsiness = ?, affection = ?, drinks_offered = ?, last_interaction_ts = ?
                   WHERE user_id = ?""",
                (display_name or prof["display_name"], new_tipsy, new_aff, new_drinks, now, uid),
            )
        prof.update(
            {
                "tipsiness": new_tipsy,
                "affection": new_aff,
                "drinks_offered": new_drinks,
                "last_interaction_ts": now,
            }
        )
        return prof

    def get_recent_messages(self, user_id: str, max_turns: int = 12) -> List[Dict[str, str]]:
        uid = str(user_id)
        limit = max(2, int(max_turns) * 2)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content FROM chat_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (uid, limit),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def clear_history(self, user_id: str) -> int:
        uid = str(user_id)
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM chat_history WHERE user_id = ?", (uid,))
            return cur.rowcount

    def list_top_darlings(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, display_name, affection, tipsiness, drinks_offered, total_messages "
                "FROM user_profiles ORDER BY affection DESC, total_messages DESC LIMIT ?",
                (max(1, min(20, int(limit))),),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Dedicated Auto-Reply Tavern Channels ---
    def add_tavern_channel(self, channel_id: int, guild_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO tavern_channels (channel_id, guild_id, added_ts) VALUES (?, ?, ?)",
                (str(channel_id), str(guild_id), time.time()),
            )

    def remove_tavern_channel(self, channel_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM tavern_channels WHERE channel_id = ?", (str(channel_id),))
            return cur.rowcount > 0

    def list_tavern_channels(self) -> Set[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT channel_id FROM tavern_channels").fetchall()
        return {str(r["channel_id"]) for r in rows}
