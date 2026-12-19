import asyncio
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

BOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BOT_DIR not in sys.path:
    sys.path.insert(0, BOT_DIR)

from ai.mood import classify_mood, extract_mood_tag
from ai.persona import (
    FAN_GUIDELINE_SUMMARY,
    build_system_prompt,
    get_affection_title,
    get_tipsiness_stage,
)
from ai.router import AIResponse, HybridAIRouter, clean_model_reply, split_discord_message
from config import BotConfig
from storage.db import CompanionDB


class TestPandemoniumBot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self.tmp.name, "test_pandemonium.db")
        self.db = CompanionDB(db_path=self.db_path, tipsiness_decay_per_hour=10.0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_four_stage_tipsiness_and_system_prompt(self):
        self.assertEqual(get_tipsiness_stage(10)[0], "sober")
        self.assertEqual(get_tipsiness_stage(50)[0], "tipsy")
        self.assertEqual(get_tipsiness_stage(85)[0], "drunk")
        self.assertEqual(get_tipsiness_stage(98)[0], "wasted")

        p_night = build_system_prompt(
            user_display_name="Nono",
            tipsiness=80,
            affection=120,
            drinks_offered=5,
            now=datetime(2026, 12, 18, 23, 30),
        )
        self.assertIn("法姆・蘇爾", p_night)
        self.assertIn("Nono", p_night)
        self.assertIn("深夜", p_night)
        self.assertIn("開場影片", p_night)
        self.assertIn("開場影片", FAN_GUIDELINE_SUMMARY)
        self.assertEqual(get_affection_title(220), "💍 群魔殿永恆契約・頭號達令")

    def test_clean_model_reply_strips_think_blocks(self):
        raw = "<think>我應該用病嬌語氣回答達令</think>\n呼呼～達令今晚怎麼這麼晚才來群魔殿呢♡"
        self.assertEqual(clean_model_reply(raw), "呼呼～達令今晚怎麼這麼晚才來群魔殿呢♡")
        raw_unclosed = "達令別走嘛♡<think>internal reasoning..."
        self.assertEqual(clean_model_reply(raw_unclosed), "達令別走嘛♡")
        raw_quoted = "“喔？達令，你回來了！*微笑*”\n“要不要來杯紅酒♡”"
        self.assertEqual(clean_model_reply(raw_quoted), "喔？達令，你回來了！微笑\n要不要來杯紅酒♡")

    def test_sqlite_memory_affection_decay_and_channels(self):
        prof = self.db.get_profile("u1", "Nono")
        self.assertEqual(prof["tipsiness"], 20.0)
        self.assertEqual(prof["affection"], 0)

        prof2 = self.db.record_interaction(
            user_id="u1",
            display_name="Nono",
            user_msg="法姆晚安",
            bot_reply="呼呼～達令晚安♡",
            tipsiness_delta=35.0,
            affection_delta=10,
            drinks_delta=1,
            max_history_turns=6,
        )
        self.assertEqual(prof2["tipsiness"], 55.0)
        self.assertEqual(prof2["affection"], 10)
        self.assertEqual(prof2["drinks_offered"], 1)

        hist = self.db.get_recent_messages("u1", max_turns=6)
        self.assertEqual(len(hist), 2)
        self.assertEqual(hist[0]["role"], "user")
        self.assertEqual(hist[1]["role"], "assistant")

        # Verify natural sobering decay after simulated 2 hours
        with self.db._lock, self.db._connect() as conn:
            conn.execute("UPDATE user_profiles SET last_interaction_ts = ? WHERE user_id = 'u1'", (time.time() - 7200,))
        prof_decayed = self.db.get_profile("u1", "Nono")
        self.assertLess(prof_decayed["tipsiness"], 40.0)

        # Verify clear_history preserves affection
        cleared = self.db.clear_history("u1")
        self.assertEqual(cleared, 2)
        self.assertEqual(self.db.get_recent_messages("u1"), [])
        self.assertEqual(self.db.get_profile("u1")["affection"], 10)

        # Verify tavern channels CRUD
        self.db.add_tavern_channel(123456, 999)
        self.assertIn("123456", self.db.list_tavern_channels())
        self.assertTrue(self.db.remove_tavern_channel(123456))
        self.assertNotIn("123456", self.db.list_tavern_channels())

    def test_hybrid_router_model_selection_and_cloud_fallback(self):
        cfg = BotConfig(
            ai_provider="auto",
            ollama_model="qwen2.5:14b",
            ollama_fallback_models=["qwen3:8b", "gemma3:4b"],
            gemini_api_key="fake_key_for_mock_test",
        )
        router = HybridAIRouter(cfg)
        self.assertEqual(router._pick_ollama_model(["gemma3:4b", "qwen3:8b"]), "qwen3:8b")
        self.assertEqual(router._pick_ollama_model(["nomic-embed-text", "llama3:8b"]), "llama3:8b")

        async def _run():
            with patch.object(router, "_call_ollama", new=AsyncMock(side_effect=RuntimeError("offline"))), \
                 patch.object(
                     router,
                     "_call_gemini",
                     new=AsyncMock(
                         return_value=AIResponse(
                             text="達令～即使停電我也在這裡等你♡",
                             provider="gemini",
                             model="gemini-2.5-flash",
                             endpoint="gemini",
                             latency_ms=120,
                         )
                     ),
                 ):
                out = await router.generate([{"role": "user", "content": "嗨"}])
            await router.close()
            return out

        res = asyncio.run(_run())
        self.assertEqual(res.provider, "gemini")
        self.assertIn("達令", res.text)
        self.assertEqual(router.get_status()["last_provider"], "gemini")

    def test_ollama_payload_speed_options(self):
        cfg = BotConfig(ollama_keep_alive="60m")
        router = HybridAIRouter(cfg)
        p_q3 = router._build_ollama_payload("qwen3:8b", [{"role": "user", "content": "hi"}], stream=True, reply_length="short")
        self.assertEqual(p_q3["keep_alive"], "60m")
        self.assertTrue(p_q3["stream"])
        self.assertIs(p_q3["think"], False)
        self.assertEqual(p_q3["options"]["num_predict"], 140)
        self.assertEqual(p_q3["options"]["num_ctx"], 2048)

        p_q25 = router._build_ollama_payload("qwen2.5:14b", [{"role": "user", "content": "hi"}], stream=False, reply_length="medium")
        self.assertNotIn("think", p_q25)
        self.assertEqual(p_q25["options"]["num_predict"], 240)

    def test_mood_tag_extraction_and_fallback_classifier(self):
        m, txt = extract_mood_tag("[MOOD:yandere] 達令今晚別想離開群魔殿囉♡")
        self.assertEqual(m, "yandere")
        self.assertEqual(txt, "達令今晚別想離開群魔殿囉♡")
        self.assertEqual(clean_model_reply("[MOOD:happy] “乾杯♡”"), "乾杯♡")
        self.assertEqual(clean_model_reply("[MOOD:yan"), "")
        # Keyword fallback when no explicit tag
        self.assertEqual(classify_mood("辛苦了達令，來喝點溫熱的休息一下吧", tipsiness=20), "gentle")
        self.assertEqual(classify_mood("哼！才不要喝醒酒水呢！", tipsiness=40), "pout")
        self.assertEqual(classify_mood("唔嗯……", tipsiness=95), "drunk")

    def test_split_discord_message_chunking(self):
        long_txt = ("呼呼～達令今晚陪我喝一杯嘛♡。" * 150)
        chunks = split_discord_message(long_txt, limit=1800)
        self.assertGreater(len(chunks), 1)
        for ch in chunks:
            self.assertLessEqual(len(ch), 1800)

    def test_multi_guild_isolation_and_legacy_v1_migration(self):
        # 1. Separate guilds must NOT leak /rank or memory across servers
        self.db.record_interaction("u1", "AliceA", "hi A", "reply A", affection_delta=50, guild_id="guild_A")
        self.db.record_interaction("u2", "BobB", "hi B", "reply B", affection_delta=80, guild_id="guild_B")
        rank_a = self.db.list_top_darlings(limit=10, guild_id="guild_A")
        rank_b = self.db.list_top_darlings(limit=10, guild_id="guild_B")
        self.assertEqual([r["user_id"] for r in rank_a], ["u1"])
        self.assertEqual([r["user_id"] for r in rank_b], ["u2"])

        # Same user in different guilds has independent history & affection
        self.db.record_interaction("u1", "AliceB", "hi in B", "reply in B", affection_delta=5, guild_id="guild_B")
        self.assertEqual(self.db.get_profile("u1", guild_id="guild_A")["affection"], 50)
        self.assertEqual(self.db.get_profile("u1", guild_id="guild_B")["affection"], 5)
        self.db.clear_history("u1", guild_id="guild_A")
        self.assertEqual(self.db.get_recent_messages("u1", guild_id="guild_A"), [])
        self.assertEqual(len(self.db.get_recent_messages("u1", guild_id="guild_B")), 2)

        # 2. Legacy v1 DB without guild_id auto-migrates cleanly without data loss
        import sqlite3
        legacy_path = os.path.join(self.tmp.name, "legacy_v1.db")
        with sqlite3.connect(legacy_path) as conn:
            conn.executescript(
                """
                CREATE TABLE user_profiles (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT DEFAULT '',
                    tipsiness REAL NOT NULL DEFAULT 20.0,
                    affection INTEGER NOT NULL DEFAULT 0,
                    drinks_offered INTEGER NOT NULL DEFAULT 0,
                    total_messages INTEGER NOT NULL DEFAULT 0,
                    last_interaction_ts REAL NOT NULL DEFAULT 0
                );
                INSERT INTO user_profiles VALUES ('legacy_u', 'OldDarling', 42.0, 99, 3, 12, 1700000000);
                CREATE TABLE chat_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    ts REAL NOT NULL
                );
                INSERT INTO chat_history (user_id, role, content, ts) VALUES ('legacy_u', 'user', 'hello', 1700000000);
                """
            )
        migrated = CompanionDB(db_path=legacy_path, tipsiness_decay_per_hour=0.0)
        p = migrated.get_profile("legacy_u", guild_id="global")
        self.assertEqual(p["affection"], 99)
        self.assertEqual(p["drinks_offered"], 3)
        self.assertEqual(len(migrated.get_recent_messages("legacy_u", guild_id="global")), 1)

    def test_empty_mood_assets_graceful_fallback(self):
        from ai.mood import resolve_mood_image_path
        empty_dir = os.path.join(self.tmp.name, "empty_moods")
        os.makedirs(empty_dir, exist_ok=True)
        self.assertIsNone(resolve_mood_image_path(empty_dir, "yandere"))


if __name__ == "__main__":
    unittest.main()
