"""Discord Cog: Femme Soule (法姆・蘇爾) AI Companion Chat, Tipsiness & Fan Guidelines."""

import asyncio
import logging
import os
import re
import time
from typing import Dict, List, Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from ai.mood import classify_mood, resolve_mood_image_path
from ai.persona import (
    FAN_GUIDELINE_SUMMARY,
    build_system_prompt,
    format_status_snapshot,
    get_affection_title,
    get_tipsiness_stage,
    load_runtime_settings,
)
from ai.router import HybridAIRouter, split_discord_message
from config import BotConfig
from storage.db import CompanionDB

logger = logging.getLogger("PandemoniumBot.Companion")

EMBED_COLOR_CRIMSON = 0xE11D48
EMBED_COLOR_WINE = 0x9F1239

DRINK_CATALOG: Dict[str, float] = {
    "地獄玫瑰紅酒": 14.0,
    "微醺草莓利口酒": 10.0,
    "詛咒綠精靈苦艾酒": 28.0,
    "96° 靈魂生命之水": 40.0,
    "群魔殿特調馬丁尼": 20.0,
}


class FemmeSouleCompanion(commands.Cog):
    def __init__(self, bot: commands.Bot, cfg: BotConfig, db: CompanionDB, ai: HybridAIRouter):
        self.bot = bot
        self.cfg = cfg
        self.db = db
        self.ai = ai
        self._user_last_ts: Dict[str, float] = {}
        self._user_minute_hits: Dict[str, List[float]] = {}
        self._ai_sem = asyncio.Semaphore(cfg.max_concurrent_ai)
        self._tavern_channels = self.db.list_tavern_channels()
        self._settings_path = os.path.join(os.path.dirname(os.path.abspath(self.db.db_path)), "runtime_settings.json")
        self._assets_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(self.db.db_path)), "..", "assets", "moods"))
        self._last_sent_image: Dict[str, str] = {}

    def _build_mood_file(self, mood_id: str, rt: Dict, user_id: str = "") -> Optional[discord.File]:
        if not bool(rt.get("send_images", True)):
            return None
        prev = self._last_sent_image.get(user_id) if user_id else None
        img_path = resolve_mood_image_path(self._assets_dir, mood_id, exclude_path=prev)
        if not img_path:
            return None
        if user_id:
            self._last_sent_image[user_id] = img_path
        ext = os.path.splitext(img_path)[1].lower() or ".gif"
        return discord.File(img_path, filename=f"femme_{mood_id}{ext}")

    def _get_rt(self) -> Dict:
        rt = load_runtime_settings(self._settings_path)
        self.ai.cfg.temperature = max(0.1, min(1.3, float(rt.get("temperature", self.cfg.temperature))))
        self.db.decay_per_hour = max(0.0, float(rt.get("tipsiness_decay_per_hour", self.cfg.tipsiness_decay_per_hour)))
        return rt

    def _check_cooldown(self, user_id: str) -> float:
        rt = self._get_rt()
        cd = max(1.0, float(rt.get("cooldown_sec", self.cfg.cooldown_sec)))
        max_per_min = max(4, int(rt.get("max_msgs_per_minute", 12)))
        now = time.monotonic()
        last = self._user_last_ts.get(user_id, 0.0)
        rem = cd - (now - last)
        if rem > 0:
            return rem
        hits = [t for t in self._user_minute_hits.get(user_id, []) if (now - t) < 60.0]
        if len(hits) >= max_per_min:
            return max(1.0, 60.0 - (now - hits[0]))
        hits.append(now)
        self._user_minute_hits[user_id] = hits
        if len(self._user_minute_hits) > 4096:
            # Bound memory for large multi-guild public deployments
            cutoff = now - 120.0
            self._user_minute_hits = {k: v for k, v in self._user_minute_hits.items() if v and v[-1] > cutoff}
        self._user_last_ts[user_id] = now
        return 0.0

    @staticmethod
    def _scope_guild(guild: Optional[discord.Guild]) -> str:
        return str(guild.id) if guild else "DM"

    async def _generate_companion_reply(
        self,
        user_id: str,
        display_name: str,
        user_text: str,
        guild_id: str = "DM",
        tipsiness_delta: float = 2.0,
        affection_delta: int = 2,
        drinks_delta: int = 0,
        on_chunk=None,
    ) -> Tuple[str, str]:
        rt = self._get_rt()
        max_turns = max(4, min(30, int(rt.get("max_history_turns", self.cfg.max_history_turns))))
        reply_length = str(rt.get("reply_length") or "medium")
        prof = self.db.get_profile(user_id, display_name, guild_id=guild_id)
        projected_tipsy = max(0.0, min(100.0, prof["tipsiness"] + tipsiness_delta))
        projected_aff = max(0, prof["affection"] + affection_delta)
        projected_drinks = prof["drinks_offered"] + max(0, drinks_delta)

        sys_prompt = build_system_prompt(
            user_display_name=display_name,
            tipsiness=projected_tipsy,
            affection=projected_aff,
            drinks_offered=projected_drinks,
            runtime_settings=rt,
        )
        history = self.db.get_recent_messages(user_id, max_turns=max_turns, guild_id=guild_id)
        messages = [{"role": "system", "content": sys_prompt}] + history + [{"role": "user", "content": user_text}]

        async with self._ai_sem:
            res = await self.ai.generate(messages, reply_length=reply_length, on_chunk=on_chunk)

        mood_id = classify_mood(res.text, tipsiness=projected_tipsy, explicit_mood=res.mood)

        self.db.record_interaction(
            user_id=user_id,
            display_name=display_name,
            user_msg=user_text,
            bot_reply=res.text,
            tipsiness_delta=tipsiness_delta,
            affection_delta=affection_delta,
            drinks_delta=drinks_delta,
            max_history_turns=max_turns,
            guild_id=guild_id,
        )
        return res.text, mood_id

    # ------------------------------------------------------------------
    #  自然聊天監聽：@提及 / 直接回覆機器人 / 私訊 DM / 專屬酒吧頻道
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not self.bot.user:
            return

        is_dm = message.guild is None
        is_mentioned = self.bot.user in message.mentions
        self._tavern_channels = self.db.list_tavern_channels()
        is_tavern_ch = str(message.channel.id) in self._tavern_channels
        is_reply_to_bot = False
        if message.reference and message.reference.resolved:
            ref_msg = message.reference.resolved
            if isinstance(ref_msg, discord.Message) and ref_msg.author.id == self.bot.user.id:
                is_reply_to_bot = True

        if not (is_dm or is_mentioned or is_reply_to_bot or is_tavern_ch):
            return

        # Strip @bot mention tags
        content = re.sub(rf"<@!?{self.bot.user.id}>", "", message.content or "").strip()
        if not content:
            if is_mentioned:
                content = "（微笑著看著你，還沒開口說話）"
            else:
                return

        uid = str(message.author.id)
        rem = self._check_cooldown(uid)
        if rem > 0:
            if is_mentioned or is_dm:
                await message.reply(
                    f"呼呼～達令太心急囉，再等 `{rem:.0f}` 秒讓我先抿一口酒嘛♡",
                    mention_author=False,
                    delete_after=6,
                )
            return

        sent_msg: Optional[discord.Message] = None

        async def _stream_edit(partial: str):
            nonlocal sent_msg
            preview = partial[: self.cfg.max_reply_chars] + " ▍"
            if sent_msg is None:
                sent_msg = await message.reply(preview, mention_author=False)
            else:
                await sent_msg.edit(content=preview)

        try:
            gid = self._scope_guild(message.guild)
            async with message.channel.typing():
                reply_text, mood_id = await self._generate_companion_reply(
                    user_id=uid,
                    display_name=message.author.display_name,
                    user_text=content[:1200],
                    guild_id=gid,
                    on_chunk=_stream_edit,
                )
            chunks = split_discord_message(reply_text, self.cfg.max_reply_chars)
            img_file = self._build_mood_file(mood_id, self._get_rt(), user_id=uid)
            if sent_msg is not None:
                if img_file is not None:
                    await sent_msg.edit(content=chunks[0], attachments=[img_file])
                else:
                    await sent_msg.edit(content=chunks[0])
                for extra in chunks[1:]:
                    await message.channel.send(extra)
            else:
                for idx, chunk in enumerate(chunks):
                    if idx == 0:
                        if img_file is not None:
                            await message.reply(chunk, file=img_file, mention_author=False)
                        else:
                            await message.reply(chunk, mention_author=False)
                    else:
                        await message.channel.send(chunk)
        except Exception as e:
            logger.exception("AI companion reply failed: %s", e)
            err_txt = "唔……群魔殿的酒窖線路剛剛閃了一下，達令稍後再叫我一次好不好？（AI 服務暫時無回應）"
            if sent_msg is not None:
                await sent_msg.edit(content=err_txt)
            else:
                await message.reply(err_txt, mention_author=False)

    # ------------------------------------------------------------------
    #  Slash Commands
    # ------------------------------------------------------------------
    @app_commands.command(name="chat", description="在群魔殿吧台與病嬌酒鬼女神「法姆・蘇爾」微醺聊天")
    @app_commands.describe(message="想對法姆說的話")
    async def cmd_chat(self, interaction: discord.Interaction, message: str):
        uid = str(interaction.user.id)
        rem = self._check_cooldown(uid)
        if rem > 0:
            await interaction.response.send_message(
                f"呼呼～達令別急嘛，再等 `{rem:.0f}` 秒讓我先喝完這口酒♡",
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)

        async def _stream_slash(partial: str):
            await interaction.edit_original_response(content=partial[: self.cfg.max_reply_chars] + " ▍")

        try:
            gid = self._scope_guild(interaction.guild)
            reply_text, mood_id = await self._generate_companion_reply(
                user_id=uid,
                display_name=interaction.user.display_name,
                user_text=message[:1200],
                guild_id=gid,
                on_chunk=_stream_slash,
            )
            chunks = split_discord_message(reply_text, self.cfg.max_reply_chars)
            img_file = self._build_mood_file(mood_id, self._get_rt(), user_id=uid)
            if img_file is not None:
                await interaction.edit_original_response(content=chunks[0], attachments=[img_file])
            else:
                await interaction.edit_original_response(content=chunks[0])
            for extra in chunks[1:]:
                await interaction.followup.send(extra)
        except Exception as e:
            logger.exception("/chat error: %s", e)
            await interaction.edit_original_response(content="唔……吧台的訊號好像醉倒了，請達令稍後再試一次～")

    @app_commands.command(name="toast", description="請法姆・蘇爾喝一杯特調！（提升她的微醺度與好感度）")
    @app_commands.describe(drink="選擇或輸入要請法姆喝的酒")
    @app_commands.choices(
        drink=[
            app_commands.Choice(name="🍷 地獄玫瑰紅酒（+14% 醉意）", value="地獄玫瑰紅酒"),
            app_commands.Choice(name="🍓 微醺草莓利口酒（+10% 醉意）", value="微醺草莓利口酒"),
            app_commands.Choice(name="🧪 詛咒綠精靈苦艾酒（+28% 醉意）", value="詛咒綠精靈苦艾酒"),
            app_commands.Choice(name="🔥 96° 靈魂生命之水（+40% 醉意）", value="96° 靈魂生命之水"),
            app_commands.Choice(name="🍸 群魔殿特調馬丁尼（+20% 醉意）", value="群魔殿特調馬丁尼"),
        ]
    )
    async def cmd_toast(self, interaction: discord.Interaction, drink: Optional[str] = None):
        uid = str(interaction.user.id)
        rem = self._check_cooldown(uid)
        if rem > 0:
            await interaction.response.send_message(
                f"達令灌太快囉～再等 `{rem:.0f}` 秒再敬我下一杯♡",
                ephemeral=True,
            )
            return

        chosen = drink or "地獄玫瑰紅酒"
        delta = DRINK_CATALOG.get(chosen, 16.0)
        await interaction.response.defer(thinking=True)
        try:
            gid = self._scope_guild(interaction.guild)
            prompt_msg = f"（遞給你一杯「{chosen}」並微笑舉杯）法姆，這杯請你喝，乾杯！"
            reply_text, mood_id = await self._generate_companion_reply(
                user_id=uid,
                display_name=interaction.user.display_name,
                user_text=prompt_msg,
                guild_id=gid,
                tipsiness_delta=delta,
                affection_delta=5,
                drinks_delta=1,
            )
            prof = self.db.get_profile(uid, interaction.user.display_name, guild_id=gid)
            _, stage_label, _ = get_tipsiness_stage(prof["tipsiness"])
            embed = discord.Embed(
                title=f"🥂 乾杯！「{chosen}」",
                description=reply_text[:3900],
                color=EMBED_COLOR_CRIMSON,
            )
            embed.set_footer(
                text=f"法姆醉意：{prof['tipsiness']:.0f}% ({stage_label}) · 好感度：{prof['affection']} (+5)"
            )
            img_file = self._build_mood_file(mood_id, self._get_rt(), user_id=uid)
            if img_file is not None:
                embed.set_image(url=f"attachment://{img_file.filename}")
                await interaction.followup.send(embed=embed, file=img_file)
            else:
                await interaction.followup.send(embed=embed)
        except Exception as e:
            logger.exception("/toast error: %s", e)
            await interaction.followup.send("唔……酒杯剛剛滑了一下（AI 服務暫時無回應），請稍後再乾杯！")

    @app_commands.command(name="sober", description="遞給法姆一杯冰鎮醒酒水（降低 30% 醉意）")
    async def cmd_sober(self, interaction: discord.Interaction):
        uid = str(interaction.user.id)
        await interaction.response.defer(thinking=True)
        gid = self._scope_guild(interaction.guild)
        try:
            reply_text, mood_id = await self._generate_companion_reply(
                user_id=uid,
                display_name=interaction.user.display_name,
                user_text="（遞上一杯冰鎮蜂蜜檸檬醒酒水）法姆，喝點水稍微醒一下酒好不好？",
                guild_id=gid,
                tipsiness_delta=-30.0,
                affection_delta=3,
            )
            prof = self.db.get_profile(uid, interaction.user.display_name, guild_id=gid)
            _, stage_label, _ = get_tipsiness_stage(prof["tipsiness"])
            embed = discord.Embed(
                title="🧊 醒酒時間",
                description=reply_text[:3900],
                color=0x38BDF8,
            )
            embed.set_footer(text=f"法姆醉意降至：{prof['tipsiness']:.0f}% ({stage_label}) · 好感度：{prof['affection']}")
            img_file = self._build_mood_file(mood_id, self._get_rt(), user_id=uid)
            if img_file is not None:
                embed.set_image(url=f"attachment://{img_file.filename}")
                await interaction.followup.send(embed=embed, file=img_file)
            else:
                await interaction.followup.send(embed=embed)
        except Exception as e:
            logger.exception("/sober error: %s", e)
            prof = self.db.adjust_tipsiness(uid, interaction.user.display_name, -30.0, affection_delta=2, guild_id=gid)
            await interaction.followup.send(f"🧊 已遞上醒酒水！法姆目前醉意降至 `{prof['tipsiness']:.0f}%`。")

    @app_commands.command(name="profile", description="查看你與法姆・蘇爾的關係階級、好感度與目前醉意狀態")
    async def cmd_profile(self, interaction: discord.Interaction):
        gid = self._scope_guild(interaction.guild)
        prof = self.db.get_profile(str(interaction.user.id), interaction.user.display_name, guild_id=gid)
        embed = discord.Embed(
            title=f"🍷 群魔殿常客檔案 · {interaction.user.display_name}",
            description=format_status_snapshot(prof),
            color=EMBED_COLOR_WINE,
        )
        embed.add_field(name="累計陪聊次數", value=f"`{prof['total_messages']}` 次", inline=True)
        embed.set_footer(text="群魔殿酒吧 · 使用 /toast 可請法姆喝酒升溫、/sober 可幫她醒酒")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="rank", description="查看本群組的「頭號達令」好感度排行榜")
    async def cmd_rank(self, interaction: discord.Interaction):
        gid = self._scope_guild(interaction.guild)
        rows = self.db.list_top_darlings(limit=10, guild_id=gid)
        if not rows:
            await interaction.response.send_message("群魔殿吧台今晚剛開門，還沒人跟法姆聊過天呢♡")
            return
        lines = []
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(rows):
            prefix = medals[i] if i < 3 else f"`#{i + 1}`"
            title = get_affection_title(int(r["affection"]))
            lines.append(
                f"{prefix} **{r['display_name']}** — 好感 `{r['affection']}` · 請酒 `{r['drinks_offered']}` 杯 · {title}"
            )
        embed = discord.Embed(
            title="🖤 群魔殿・本伺服器頭號達令排行榜",
            description="\n".join(lines),
            color=EMBED_COLOR_CRIMSON,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="forget", description="清除法姆對你的短期對話記憶（保留好感度）")
    async def cmd_forget(self, interaction: discord.Interaction):
        gid = self._scope_guild(interaction.guild)
        deleted = self.db.clear_history(str(interaction.user.id), guild_id=gid)
        await interaction.response.send_message(
            f"🍷 好嘛～我把剛才那 `{deleted}` 則醉話都忘掉囉……不過達令的樣子，我這輩子都不會忘記的♡",
            ephemeral=True,
        )

    @app_commands.command(name="set-channel", description="【管理員】將目前頻道設為「群魔殿專屬吧台」（免 @ 直接與法姆聊天）")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def cmd_set_channel(self, interaction: discord.Interaction):
        if not interaction.guild or not interaction.channel:
            await interaction.response.send_message("此指令僅限伺服器頻道使用（私訊本身就能直接聊天喔♡）。", ephemeral=True)
            return
        self.db.add_tavern_channel(interaction.channel.id, interaction.guild.id)
        self._tavern_channels.add(str(interaction.channel.id))
        await interaction.response.send_message(
            f"🍷 太好了達令！<#{interaction.channel.id}> 現在是「群魔殿專屬吧台」囉，在這裡不用 `@` 我就能直接跟我聊通宵♡"
        )

    @app_commands.command(name="unset-channel", description="【管理員】取消目前頻道的免 @ 自動陪聊設定")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def cmd_unset_channel(self, interaction: discord.Interaction):
        if not interaction.channel:
            return
        self.db.remove_tavern_channel(interaction.channel.id)
        self._tavern_channels.discard(str(interaction.channel.id))
        await interaction.response.send_message(
            f"🥂 已取消 <#{interaction.channel.id}> 的自動陪聊模式（之後仍可用 `@` 提及或 `/chat` 呼喚法姆喔）。"
        )

    @app_commands.command(name="ai-status", description="查看目前機櫃本地 Ollama / 雲端 AI 引擎連線與延遲狀態")
    async def cmd_ai_status(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        st = self.ai.get_status()
        probed = await self.ai.probe_ollama()
        ep_lines = []
        for ep, models in probed:
            if models:
                ep_lines.append(f"🟢 `{ep}` → `{', '.join(models[:5])}`")
            else:
                ep_lines.append(f"🔴 `{ep}` → 離線 / 無模型")

        embed = discord.Embed(title="🧠 群魔殿 AI 混合路由狀態", color=0x38BDF8)
        embed.add_field(name="路由策略", value=f"`{st['mode']}`（優先本地機櫃 Ollama）", inline=True)
        embed.add_field(name="預設模型", value=f"`{st['preferred_ollama_model']}`", inline=True)
        embed.add_field(
            name="上次實際推理",
            value=f"`{st['last_provider']}` / `{st['last_model'] or '--'}` ({st['last_latency_ms']} ms)",
            inline=False,
        )
        embed.add_field(name="本地 Ollama 節點探測", value="\n".join(ep_lines) or "無", inline=False)
        embed.add_field(
            name="雲端備援金鑰",
            value=f"Gemini: {'✅ 已設定' if st['gemini_configured'] else '未設定'} · OpenAI: {'✅ 已設定' if st['openai_configured'] else '未設定'}",
            inline=False,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="guideline", description="查詢《酒鬼女神的酒詭》官方粉絲二創與實況營利規範")
    async def cmd_guideline(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="📜 《酒鬼女神的酒詭》二創與實況規範須知",
            description=FAN_GUIDELINE_SUMMARY,
            color=EMBED_COLOR_WINE,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="about", description="關於本非官方粉絲二創 AI 陪聊機器人")
    async def cmd_about(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🍸 關於「群魔殿・法姆蘇爾」AI 陪聊機器人",
            description=(
                "本機器人為 **非官方粉絲二創（Unofficial Fan Bot）**，主題致敬獨立遊戲《酒鬼女神的酒詭》（WHO YOU / Alliance Arts）。\n\n"
                "• **互動方式**：`@提及`、直接回覆她的訊息、私訊 DM、`/chat` 或設定專屬吧台頻道 `/set-channel`。\n"
                "• **微醺養成**：使用 `/toast` 請她喝酒提升醉意與好感（四階段動態人設），`/sober` 幫她醒酒。\n"
                "• **AI 大腦**：支援機櫃本地 Ollama（RTX 4070 / AGX 自動彈性切換）與 Gemini / OpenAI 雲端備援。\n"
                "• **二創與直播合規**：輸入 `/guideline` 查看完整官方二創與直播營利提醒。"
            ),
            color=EMBED_COLOR_CRIMSON,
        )
        await interaction.response.send_message(embed=embed)

    @cmd_set_channel.error
    @cmd_unset_channel.error
    async def on_perm_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message("只有擁有「管理頻道」權限的管理員才能設定專屬吧台頻道喔♡", ephemeral=True)
        else:
            await interaction.response.send_message(f"指令執行錯誤：{error}", ephemeral=True)
