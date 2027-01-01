"""Automatic moderation for every message: banned words, invites, mass mentions, spam."""

from __future__ import annotations

import collections
import datetime as dt
import re
import time

import discord
from discord.ext import commands

import config
import utils

INVITE_RE = re.compile(
    r"(?:discord\.(?:gg|io|me|li)|discord(?:app)?\.com/invite)/[\w-]+",
    re.IGNORECASE,
)
MAX_TIMEOUT = dt.timedelta(days=28)


class AutoMod(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.cfg: dict = config.CONFIG.get("automod", {})
        self.spam_cfg: dict = self.cfg.get("spam", {})
        words = [str(w).strip() for w in self.cfg.get("banned_words", []) if str(w).strip()]
        self.word_re = (
            re.compile(
                r"(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\w)",
                re.IGNORECASE,
            )
            if words
            else None
        )
        # (guild_id, user_id) -> deque[(monotonic_time, message)]
        self._recent: dict[tuple[int, int], collections.deque] = {}

    def _is_exempt(self, member: discord.Member) -> bool:
        # Only the owner and the configured staff role (Kaplan) are above AutoMod.
        return utils.is_owner(member.id) or utils.has_mod_role(member)

    def _violation(self, message: discord.Message) -> str | None:
        content = message.content or ""
        if self.word_re is not None:
            match = self.word_re.search(content)
            if match:
                return f"banned word `{match.group(0)}`"
        if self.cfg.get("block_invites", True) and INVITE_RE.search(content):
            return "posting an invite link"
        limit = int(self.cfg.get("mass_mention_limit") or 0)
        if limit > 0:
            if message.mention_everyone:
                return "mentioning @everyone / @here"
            total = len(message.mentions) + len(message.role_mentions)
            if total >= limit:
                return f"mass mentions ({total} in one message)"
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not self.cfg.get("enabled", True):
            return
        guild = message.guild
        if guild is None or message.author.bot or not utils.is_home_guild(guild):
            return
        member = message.author
        if not isinstance(member, discord.Member) or self._is_exempt(member):
            return
        if not message.channel.permissions_for(guild.me).manage_messages:
            return

        reason = self._violation(message)
        if reason is not None:
            await self._remove_message(message, reason)
            return
        await self._check_spam(message)

    async def _remove_message(self, message: discord.Message, reason: str) -> None:
        guild = message.guild
        try:
            await message.delete()
        except (discord.NotFound, discord.Forbidden):
            pass

        case = utils.STORE.add(
            "automod",
            message.author.id,
            str(message.author),
            self.bot.user.id,
            self.bot.user.name,
            f"Deleted message: {reason}",
        )
        embed = utils.case_embed(case, utils.WARN, title="AutoMod · Message Deleted")
        embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        snippet = utils.short(message.content, 500)
        if snippet:
            embed.add_field(name="Message", value=snippet, inline=False)
        await utils.send_log(guild, embed)

        dm = discord.Embed(
            title=f"Your message in {guild.name} was removed",
            description=f"**Channel:** {message.channel.mention}\n**Reason:** {reason}",
            color=utils.WARN,
        )
        await utils.try_dm(message.author, dm)

    async def _check_spam(self, message: discord.Message) -> None:
        if not self.spam_cfg.get("enabled", True):
            return
        threshold = int(self.spam_cfg.get("messages", 6) or 0)
        window = float(self.spam_cfg.get("seconds", 5) or 0)
        if threshold < 2 or window <= 0:
            return

        now = time.monotonic()
        if len(self._recent) > 2000:
            stale = [
                key
                for key, bucket in self._recent.items()
                if not bucket or now - bucket[-1][0] > 60
            ]
            for key in stale:
                self._recent.pop(key, None)

        key = (message.guild.id, message.author.id)
        bucket = self._recent.setdefault(key, collections.deque())
        bucket.append((now, message))
        while bucket and now - bucket[0][0] > window:
            bucket.popleft()
        if len(bucket) < threshold:
            return

        messages = [msg for _, msg in bucket]
        bucket.clear()
        for msg in messages:
            try:
                await msg.delete()
            except (discord.NotFound, discord.Forbidden):
                pass

        guild = message.guild
        author = message.author
        timeout_text = ""
        timeout_seconds = int(self.spam_cfg.get("timeout_seconds", 0) or 0)
        if (
            timeout_seconds > 0
            and guild.me.guild_permissions.moderate_members
            and author.top_role < guild.me.top_role
        ):
            delta = min(dt.timedelta(seconds=timeout_seconds), MAX_TIMEOUT)
            try:
                await author.timeout(delta, reason="AutoMod: spam")
                timeout_text = utils.human_timedelta(delta)
            except discord.HTTPException:
                pass

        summary = f"Spam: {len(messages)} messages within {window:g}s"
        case = utils.STORE.add(
            "automod", author.id, str(author), self.bot.user.id, self.bot.user.name, summary
        )
        embed = utils.case_embed(case, utils.BAD, title="AutoMod · Spam")
        embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        if timeout_text:
            embed.add_field(name="Timeout", value=timeout_text, inline=True)
        await utils.send_log(guild, embed)

        description = f"**Channel:** {message.channel.mention}\n**Reason:** {summary}"
        if timeout_text:
            description += f"\n**Timeout:** {timeout_text}"
        dm = discord.Embed(
            title=f"Slow down in {guild.name}", description=description, color=utils.BAD
        )
        await utils.try_dm(author, dm)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoMod(bot))
