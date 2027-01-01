"""Verification: new members get Unverified, see only #verify-here, click ✅ to get Verified."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils

WHITE = utils.WHITE
PANEL_TEXT = "To verify and access the rest of the server press ✅"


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

        embed = discord.Embed(title="Verification", description=PANEL_TEXT, color=WHITE)
        try:
            await interaction.channel.send(embed=embed, view=VerifyView())
        except discord.Forbidden:
            await utils.deny(interaction, "I can't send messages in this channel.")
            return
        await interaction.response.send_message("Verification panel posted.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Verification(bot))
