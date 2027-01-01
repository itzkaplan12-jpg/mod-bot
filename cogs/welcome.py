"""Optional welcome message for new members."""

from __future__ import annotations

import discord
from discord.ext import commands

import config
import utils


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        cfg = config.CONFIG.get("welcome", {})
        if not cfg.get("enabled") or not utils.is_home_guild(member.guild):
            return
        channel_id = config.opt_id("welcome", "channel_id")
        if not channel_id:
            return
        channel = member.guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        template = str(cfg.get("message") or "Welcome {user} to **{server}**!")
        try:
            text = template.format(
                user=member.mention,
                name=member.display_name,
                server=member.guild.name,
                count=member.guild.member_count or 0,
            )
        except (KeyError, IndexError, ValueError):
            text = f"Welcome {member.mention} to **{member.guild.name}**!"

        embed = discord.Embed(description=text, color=utils.ACCENT)
        embed.set_thumbnail(url=member.display_avatar.url)
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Welcome(bot))
