#!/usr/bin/env python3
"""Pandemonium Bot - Femme Soule (法姆・蘇爾) AI Companion Discord Bot Entrypoint."""

import asyncio
import logging
import os
import sys

import discord
from discord.ext import commands

# Ensure local bot package imports work regardless of CWD
BOT_DIR = os.path.dirname(os.path.abspath(__file__))
if BOT_DIR not in sys.path:
    sys.path.insert(0, BOT_DIR)

from ai.persona import load_runtime_settings
from ai.router import HybridAIRouter
from cogs.companion import FemmeSouleCompanion
from config import BotConfig
from storage.db import CompanionDB

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("PandemoniumBot")


class PandemoniumBot(commands.AutoShardedBot):
    def __init__(self, cfg: BotConfig, message_content_intent: bool = True, sync_commands: bool = True):
        intents = discord.Intents.default()
        intents.message_content = message_content_intent
        super().__init__(command_prefix="!", intents=intents)
        self.cfg = cfg
        self.message_content_enabled = message_content_intent
        self._should_sync = sync_commands
        self._synced = False
        self._warmed_up = False
        db_abs = cfg.db_path if os.path.isabs(cfg.db_path) else os.path.join(BOT_DIR, cfg.db_path)
        self.db = CompanionDB(db_path=db_abs, tipsiness_decay_per_hour=cfg.tipsiness_decay_per_hour)
        self.ai = HybridAIRouter(cfg)

    async def close(self) -> None:
        await self.ai.close()
        await super().close()

    async def setup_hook(self) -> None:
        await self.add_cog(FemmeSouleCompanion(self, self.cfg, self.db, self.ai))

    async def on_ready(self) -> None:
        logger.info(
            "Logged in as %s (ID: %s) | message_content=%s | AI mode=%s | Ollama endpoints=%s",
            self.user,
            self.user.id if self.user else "?",
            self.message_content_enabled,
            self.cfg.ai_provider,
            self.cfg.ollama_endpoints,
        )
        if self._should_sync and not self._synced:
            self._synced = True
            try:
                synced = await self.tree.sync()
                logger.info("Synced %d slash commands to Discord.", len(synced))
            except Exception as e:
                logger.warning("Slash command sync skipped/delayed: %s", e)
        rt_path = os.path.join(os.path.dirname(os.path.abspath(self.db.db_path)), "runtime_settings.json")
        rt = load_runtime_settings(rt_path)
        status_txt = str(rt.get("status_text") or "群魔殿的微醺夜話 | /chat")[:120]
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.listening,
                name=status_txt,
            )
        )
        if not self._warmed_up:
            self._warmed_up = True
            asyncio.create_task(self._background_warmup())

    async def _background_warmup(self) -> None:
        try:
            warmed = await self.ai.warmup()
            if warmed:
                logger.info("VRAM Warmup ready: %s (keep_alive=%s)", warmed, self.cfg.ollama_keep_alive)
        except Exception as e:
            logger.debug("Warmup skipped: %s", e)


def main() -> None:
    cfg = BotConfig.from_env()
    if not cfg.discord_token:
        logger.error(
            "Missing DISCORD_BOT_TOKEN! Please copy .env.example to .env and fill in your Discord Bot Token."
        )
        sys.exit(1)
    try:
        bot = PandemoniumBot(cfg, message_content_intent=True)
        bot.run(cfg.discord_token, log_handler=None)
    except discord.errors.PrivilegedIntentsRequired:
        logger.warning(
            "MESSAGE CONTENT INTENT is not enabled in Discord Developer Portal. "
            "Falling back to standard intents (/chat, /toast, @mention & DM all work; "
            "enable Message Content Intent in Portal for /set-channel auto-reply without @mention)."
        )
        bot = PandemoniumBot(cfg, message_content_intent=False)
        bot.run(cfg.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
