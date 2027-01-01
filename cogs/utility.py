"""General utility: ping, help, serverinfo, userinfo, avatar, role."""

from __future__ import annotations

import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

import utils


def _unix(when: dt.datetime) -> int:
    return int(when.timestamp())


class Utility(commands.Cog):
    """Everyday helper commands."""

    role = app_commands.Group(name="role", description="Add or remove a role from a member.")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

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

    @app_commands.command(name="ping", description="Check the bot's latency.")
    async def ping(self, interaction: discord.Interaction) -> None:
        elapsed = (discord.utils.utcnow() - interaction.created_at).total_seconds() * 1000
        embed = discord.Embed(title="Pong 🏓", color=utils.ACCENT)
        embed.add_field(name="WebSocket", value=f"{round(self.bot.latency * 1000)} ms", inline=True)
        embed.add_field(name="Round trip", value=f"{round(elapsed)} ms", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="help", description="List every command the bot has.")
    async def help(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="Commands",
            description=(
                "Moderation and utility tools for this server.\n"
                "Only members with the **Kaplan** role can use these commands."
            ),
            color=utils.ACCENT,
        )
        embed.add_field(
            name="🛡️ Moderation",
            value="\n".join(
                [
                    "`/ban` · ban a member (optionally wipe recent messages)",
                    "`/unban` · unban a user by ID",
                    "`/kick` · kick a member",
                    "`/timeout` · time a member out (`10m`, `1h`, `2d`)",
                    "`/untimeout` · remove a timeout",
                    "`/warn` · give a member a warning",
                    "`/delwarn` · remove a warning (pick it from a list)",
                    "`/purge` · bulk delete recent messages",
                    "`/slowmode` · set channel slowmode",
                    "`/lock` `/unlock` · stop or allow @everyone from talking",
                ]
            ),
            inline=False,
        )
        embed.add_field(
            name="🔧 Utility",
            value="\n".join(
                [
                    "`/ping` · bot latency",
                    "`/serverinfo` · server details",
                    "`/userinfo` · member details and warnings",
                    "`/avatar` · show a member's avatar",
                    "`/role add` `/role remove` · manage member roles",
                    "`/verifypanel` · post the ✅ verification panel in the verify channel",
                    "`/mmpanel` · post the MM request panel in `#req-mm`",
                ]
            ),
            inline=False,
        )
        embed.add_field(
            name="✅ Verification",
            value=(
                "New members get **Unverified** and only see the verify channel. "
                "Clicking ✅ swaps Unverified for **Verified** and unlocks the rest of the server."
            ),
            inline=False,
        )
        embed.add_field(
            name="🤖 AutoMod",
            value=(
                "Runs automatically on every message: banned words, invite links, "
                "mass mentions and spam. Kaplan members are exempt; hits go to the "
                "private **#mod-history** channel like every other mod action."
            ),
            inline=False,
        )
        embed.add_field(
            name="📨 Ban appeals",
            value=(
                "Banned members get a DM with the reason and a blurple **Appeal** button. "
                "Their answers land in the private **#appeals** channel with Accept / Deny "
                "buttons. Accepting unbans them and DMs a fresh single-use invite link."
            ),
            inline=False,
        )
        embed.add_field(
            name="🤝 Middleman (MM)",
            value=(
                "Members press **Request MM** in `#req-mm` and fill out a short form. "
                "The **Rules** button shows the MM rules privately (ephemeral, not DMs); "
                "requesting agrees to them. The bot opens a private ticket in **MM Tickets**, "
                "adds both users and pings them plus the owner. Each person can only open one "
                "ticket at a time. Members can't delete tickets — when you delete one, its "
                "transcript is saved to the private `#mm-logs` channel."
            ),
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="serverinfo", description="Show details about this server.")
    async def serverinfo(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        embed = discord.Embed(title=guild.name, color=utils.ACCENT)
        if guild.description:
            embed.description = guild.description
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        owner = guild.get_member(guild.owner_id)
        embed.add_field(
            name="Owner", value=owner.mention if owner else f"`{guild.owner_id}`", inline=True
        )
        embed.add_field(name="Server ID", value=f"`{guild.id}`", inline=True)
        embed.add_field(name="Created", value=f"<t:{_unix(guild.created_at)}:F>", inline=True)
        embed.add_field(name="Members", value=f"{guild.member_count or 0}", inline=True)
        embed.add_field(name="Channels", value=f"{len(guild.channels)}", inline=True)
        embed.add_field(name="Roles", value=f"{len(guild.roles)}", inline=True)
        embed.add_field(
            name="Boosts",
            value=f"{guild.premium_subscription_count or 0} (Tier {guild.premium_tier})",
            inline=True,
        )
        embed.add_field(name="Emojis", value=f"{len(guild.emojis)}", inline=True)
        embed.add_field(name="Stickers", value=f"{len(guild.stickers)}", inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="userinfo", description="Show details about a member.")
    @app_commands.describe(member="Whose info to show (defaults to you).")
    async def userinfo(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
    ) -> None:
        target = member or interaction.user
        embed = discord.Embed(title=f"{target}", color=utils.BRAND)
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Display name", value=target.display_name, inline=True)
        embed.add_field(name="User ID", value=f"`{target.id}`", inline=True)
        embed.add_field(name="Bot", value="Yes" if target.bot else "No", inline=True)
        embed.add_field(
            name="Account created",
            value=f"<t:{_unix(target.created_at)}:F>\n(<t:{_unix(target.created_at)}:R>)",
            inline=True,
        )
        if target.joined_at:
            embed.add_field(
                name="Joined server",
                value=f"<t:{_unix(target.joined_at)}:F>\n(<t:{_unix(target.joined_at)}:R>)",
                inline=True,
            )
        warns = len(utils.STORE.for_user(target.id, "warn"))
        embed.add_field(name="Warnings", value=str(warns), inline=True)
        top = target.top_role
        embed.add_field(
            name="Top role",
            value=top.mention if top and top.name != "@everyone" else "None",
            inline=True,
        )
        roles = [r.mention for r in reversed(target.roles) if r.name != "@everyone"]
        if roles:
            if len(roles) <= 12:
                text = ", ".join(roles)
            else:
                text = ", ".join(roles[:12]) + f" … +{len(roles) - 12} more"
            embed.add_field(name=f"Roles ({len(roles)})", value=text[:1024], inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="avatar", description="Show a member's avatar.")
    @app_commands.describe(member="Whose avatar to show (defaults to you).")
    async def avatar(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
    ) -> None:
        target = member or interaction.user
        avatar = target.display_avatar
        embed = discord.Embed(title=f"{target.display_name}'s avatar", color=utils.ACCENT)
        embed.set_image(url=avatar.with_size(1024).url)
        links = " · ".join(
            f"[{fmt.upper()}]({avatar.with_format(fmt).with_size(1024).url})"
            for fmt in ("png", "jpg", "webp")
        )
        embed.add_field(name="Download", value=links, inline=False)
        await interaction.response.send_message(embed=embed)

    # ------------------------------------------------------------ /role

    async def _role_change(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        role: discord.Role,
        *,
        adding: bool,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.manage_roles:
            await utils.deny(interaction, "I need the **Manage Roles** permission first.")
            return
        if role.is_default():
            await utils.deny(interaction, "You can't assign the @everyone role.")
            return
        if role.managed:
            await utils.deny(
                interaction, f"{role.mention} is managed by an integration and can't be assigned by hand."
            )
            return
        if role >= guild.me.top_role:
            await utils.deny(
                interaction,
                f"{role.mention} sits at or above my highest role. Move my role above it first.",
            )
            return
        if not utils.is_owner(actor.id) and role >= actor.top_role:
            await utils.deny(interaction, f"{role.mention} sits at or above your highest role.")
            return

        has_role = role in member.roles
        if adding and has_role:
            await utils.deny(interaction, f"**{member}** already has {role.mention}.")
            return
        if not adding and not has_role:
            await utils.deny(interaction, f"**{member}** doesn't have {role.mention}.")
            return

        try:
            if adding:
                await member.add_roles(role, reason=f"Role added by {actor}")
            else:
                await member.remove_roles(role, reason=f"Role removed by {actor}")
        except discord.Forbidden:
            await utils.deny(
                interaction,
                "Discord refused — check my **Manage Roles** permission and my role position.",
            )
            return

        if adding:
            text = f"Added {role.mention} to {member.mention}."
        else:
            text = f"Removed {role.mention} from {member.mention}."
        await interaction.response.send_message(text, ephemeral=True)

    @role.command(name="add", description="Add a role to a member.")
    @app_commands.describe(member="Who gets the role.", role="The role to add.")
    async def role_add(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        await self._role_change(interaction, member, role, adding=True)

    @role.command(name="remove", description="Remove a role from a member.")
    @app_commands.describe(member="Who loses the role.", role="The role to remove.")
    async def role_remove(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        await self._role_change(interaction, member, role, adding=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Utility(bot))
