"""Verification: new members get Unverified, see only #verify-here, click ✅ to get Verified."""

from __future__ import annotations

import datetime as dt
import logging
import math

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils

logger = logging.getLogger("modbot.verification")

BRAND = utils.BRAND
PANEL_TITLE = "Verification"
MIN_ACCOUNT_AGE_DAYS = 30
MIN_ACCOUNT_AGE = dt.timedelta(days=MIN_ACCOUNT_AGE_DAYS)
PANEL_TEXT = (
    "To verify and access the rest of the server press ✅\n\n"
    f"Your Discord account must be at least {MIN_ACCOUNT_AGE_DAYS} days old."
)


def panel_embed() -> discord.Embed:
    return discord.Embed(title=PANEL_TITLE, description=PANEL_TEXT, color=BRAND)


def account_age_refusal(member: discord.Member) -> str | None:
    """Return an explanation if the account is younger than the minimum age."""
    age = discord.utils.utcnow() - member.created_at
    if age >= MIN_ACCOUNT_AGE:
        return None
    remaining = MIN_ACCOUNT_AGE - age
    days_left = max(1, math.ceil(remaining.total_seconds() / 86400))
    unit = "day" if days_left == 1 else "days"
    return (
        f"Your Discord account is too new to verify — it must be at least "
        f"{MIN_ACCOUNT_AGE_DAYS} days old. Try again in {days_left} {unit}."
    )


def _is_verify_panel(message: discord.Message, bot_id: int) -> bool:
    author = getattr(message, "author", None)
    if getattr(author, "id", None) != bot_id:
        return False
    for row in getattr(message, "components", None) or []:
        children = getattr(row, "children", None)
        if children is None and isinstance(row, dict):
            children = row.get("components", [])
        for comp in children or []:
            custom_id = getattr(comp, "custom_id", None)
            if custom_id is None and isinstance(comp, dict):
                custom_id = comp.get("custom_id")
            if custom_id == "verify:confirm":
                return True
    return False


def _panel_is_current(message: discord.Message) -> bool:
    embeds = getattr(message, "embeds", None) or []
    if not embeds:
        return False
    embed = embeds[0]
    color = getattr(embed, "color", None)
    return (
        getattr(embed, "title", None) == PANEL_TITLE
        and getattr(embed, "description", None) == PANEL_TEXT
        and getattr(color, "value", None) == BRAND.value
    )


async def ensure_verification_panel(guild: discord.Guild, bot: discord.Client) -> None:
    """Post the verification panel if missing/outdated and remove old bot panels."""
    if not config.CONFIG.get("verification", {}).get("enabled", True):
        return
    channel_id = config.opt_id("verification", "channel_id")
    if not channel_id:
        return
    channel = guild.get_channel(channel_id)
    if channel is None or not hasattr(channel, "history") or not hasattr(channel, "send"):
        return
    bot_user = getattr(bot, "user", None)
    if bot_user is None:
        return

    panels: list[discord.Message] = []
    try:
        async for message in channel.history(limit=100):
            if _is_verify_panel(message, bot_user.id):
                panels.append(message)
    except discord.HTTPException as exc:
        logger.warning(
            "Couldn't check the verification panel in #%s (give me Read Message History): %s",
            getattr(channel, "name", channel_id),
            exc,
        )
        return

    if panels and _panel_is_current(panels[0]):
        stale = panels[1:]
    else:
        try:
            await channel.send(embed=panel_embed(), view=VerifyView())
        except discord.HTTPException as exc:
            logger.warning(
                "Couldn't post the verification panel in #%s: %s",
                getattr(channel, "name", channel_id),
                exc,
            )
            return
        logger.info(
            "Posted the verification panel in #%s", getattr(channel, "name", channel_id)
        )
        stale = panels

    for old in stale:
        try:
            await old.delete()
        except discord.HTTPException:
            pass


class VerifyView(discord.ui.View):
    """Persistent ✅ button posted in the verify channel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="✅ Verify", style=discord.ButtonStyle.success, custom_id="verify:confirm"
    )
    async def verify(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        guild = interaction.guild
        member = interaction.user
        if guild is None or not isinstance(member, discord.Member):
            await utils.deny(interaction, "This only works inside the server.")
            return
        if not utils.is_home_guild(guild):
            await utils.deny(interaction, "This bot is private and only works in its own server.")
            return

        verified_id = config.opt_id("verification", "verified_role_id")
        unverified_id = config.opt_id("verification", "unverified_role_id")
        verified_role = guild.get_role(verified_id) if verified_id else None
        unverified_role = guild.get_role(unverified_id) if unverified_id else None

        if verified_role is None:
            await utils.deny(
                interaction, "Verification is misconfigured: the Verified role is missing."
            )
            return
        if utils.has_access(member) or verified_role in member.roles:
            await utils.deny(interaction, "You're already verified.")
            return

        refusal = account_age_refusal(member)
        if refusal is not None:
            await utils.deny(interaction, refusal)
            return

        me = guild.me
        if not me.guild_permissions.manage_roles:
            await utils.deny(interaction, "I need **Manage Roles** to verify you — tell an admin.")
            return
        if verified_role >= me.top_role:
            await utils.deny(
                interaction,
                "The Verified role is above my role, so I can't give it to you — tell an admin.",
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await member.add_roles(verified_role, reason="Verified via ✅ button")
            if unverified_role is not None and unverified_role in member.roles:
                await member.remove_roles(unverified_role, reason="Verified via ✅ button")
        except discord.Forbidden:
            await utils.deny(interaction, "Discord refused — I'm missing **Manage Roles**.")
            return

        await interaction.followup.send(
            "✅ You're verified! You now have access to the rest of the server.",
            ephemeral=True,
        )

        embed = discord.Embed(
            title="Member verified",
            description=(
                f"{member.mention} (`{member.id}`) clicked ✅ and now has the "
                f"**{verified_role.name}** role."
            ),
            color=utils.GOOD,
            timestamp=discord.utils.utcnow(),
        )
        await utils.send_log(guild, embed)


class Verification(commands.Cog):
    """Join auto-role, button verification and the panel command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        # Re-register the persistent button so it keeps working after restarts.
        self.bot.add_view(VerifyView())

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Make sure the verify channel has the current verification panel."""
        if self.bot is None:
            return
        for guild in self.bot.guilds:
            if utils.is_home_guild(guild):
                await ensure_verification_panel(guild, self.bot)

    def _enabled(self) -> bool:
        return bool(config.CONFIG.get("verification", {}).get("enabled", True))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command only works inside a server.", ephemeral=True
            )
            return False
        if not utils.is_home_guild(interaction.guild):
            await utils.deny(interaction, "This bot is private and only works in its own server.")
            return False
        if not utils.has_access(interaction.user):
            await utils.deny_no_access(interaction)
            return False
        return True

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """Everyone who joins starts as Unverified."""
        if member.bot or not self._enabled() or not utils.is_home_guild(member.guild):
            return
        role_id = config.opt_id("verification", "unverified_role_id")
        role = member.guild.get_role(role_id) if role_id else None
        if role is None or role >= member.guild.me.top_role:
            return
        try:
            await member.add_roles(role, reason="Verification: new member starts Unverified")
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        """New channels stay hidden from Unverified, except the verify channel."""
        if not self._enabled() or not utils.is_home_guild(channel.guild):
            return
        unverified_id = config.opt_id("verification", "unverified_role_id")
        verify_channel_id = config.opt_id("verification", "channel_id")
        if not unverified_id or channel.id == verify_channel_id:
            return
        role = channel.guild.get_role(unverified_id)
        if role is None:
            return
        try:
            await channel.set_permissions(
                role,
                view_channel=False,
                reason="Verification: Unverified members only see the verify channel",
            )
        except discord.HTTPException:
            pass

    @app_commands.command(
        name="verifypanel", description="Post the ✅ verification panel in the verify channel."
    )
    async def verifypanel(self, interaction: discord.Interaction) -> None:
        verify_channel_id = config.opt_id("verification", "channel_id")
        if verify_channel_id and interaction.channel_id != verify_channel_id:
            await utils.deny(interaction, f"Run this in <#{verify_channel_id}>.")
            return

        try:
            await interaction.channel.send(embed=panel_embed(), view=VerifyView())
        except discord.Forbidden:
            await utils.deny(interaction, "I can't send messages in this channel.")
            return
        await interaction.response.send_message("Verification panel posted.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Verification(bot))
