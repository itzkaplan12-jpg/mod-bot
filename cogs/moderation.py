"""Manual moderation: ban, kick, timeout, warn, purge, slowmode, lock."""

from __future__ import annotations

import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils

NO_REASON = "No reason given"


def _unix(iso: str) -> int:
    return int(dt.datetime.fromisoformat(iso).timestamp())


async def _notify(
    member: discord.Member,
    guild: discord.Guild,
    action: str,
    reason: str,
    duration: str | None = None,
) -> bool:
    lines = [f"**Reason:** {reason}"]
    if duration:
        lines.append(f"**Duration:** {duration}")
    embed = discord.Embed(
        title=f"You were {action} in {guild.name}",
        description="\n".join(lines),
        color=utils.WARN,
    )
    return await utils.try_dm(member, embed)


class Moderation(commands.Cog):
    """Slash commands for moderating the server."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command only works inside a server.", ephemeral=True
            )
            return False
        if not utils.has_access(interaction.user):
            await utils.deny_no_access(interaction)
            return False
        return True

    # ------------------------------------------------------------ ban / kick

    @app_commands.command(name="ban", description="Ban a member from the server.")
    @app_commands.describe(
        member="The member to ban.",
        reason="Why they're being banned (shows in the audit log).",
        delete_days="Also delete their messages from the last N days (0-7).",
    )
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = NO_REASON,
        delete_days: app_commands.Range[int, 0, 7] = 0,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.ban_members:
            await utils.deny(interaction, "I need the **Ban Members** permission first.")
            return
        problem = utils.hierarchy_problem(actor, member, guild.me)
        if problem:
            await utils.deny(interaction, problem)
            return

        reason = reason.strip() or NO_REASON
        await interaction.response.defer(ephemeral=True)
        try:
            await member.ban(
                reason=f"{reason} (by {actor})",
                delete_message_seconds=int(delete_days) * 86400,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused the ban. Check my role position and the Ban Members permission.",
                ephemeral=True,
            )
            return

        case = utils.STORE.add("ban", member.id, str(member), actor.id, str(actor), reason)
        await interaction.followup.send(
            f"Banned **{member}** · Case `#{case['id']}`", ephemeral=True
        )

        # Public "Member Banned" notice in the channel where the ban was issued,
        # laid out like Discord's own notice (white sidebar).
        channel = interaction.channel
        if channel is not None and hasattr(channel, "send"):
            public = utils.ban_notice_embed(
                member, timestamp=dt.datetime.fromisoformat(case["created_at"])
            )
            try:
                await channel.send(embed=public)
            except discord.HTTPException:
                pass

        # Don't post the log copy twice if the log channel is this same channel.
        if config.opt_id("log_channel_id") != getattr(channel, "id", None):
            await utils.send_log(guild, utils.case_embed(case, utils.BAD))
        await _notify(member, guild, "banned", reason)

    @app_commands.command(name="unban", description="Unban a user by their ID.")
    @app_commands.describe(
        user="The banned user (paste their ID if they don't show up).",
        reason="Why they're being unbanned.",
    )
    async def unban(
        self,
        interaction: discord.Interaction,
        user: discord.User,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.ban_members:
            await utils.deny(interaction, "I need the **Ban Members** permission first.")
            return

        reason = reason.strip() or NO_REASON
        await interaction.response.defer(ephemeral=True)
        try:
            await guild.unban(user, reason=f"{reason} (by {actor})")
        except discord.NotFound:
            await interaction.followup.send(f"**{user}** isn't banned.", ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused the unban. Check my Ban Members permission.", ephemeral=True
            )
            return

        case = utils.STORE.add("unban", user.id, str(user), actor.id, str(actor), reason)
        await interaction.followup.send(
            f"Unbanned **{user}** · Case `#{case['id']}`", ephemeral=True
        )
        await utils.send_log(guild, utils.case_embed(case, utils.GOOD))

    @app_commands.command(name="kick", description="Kick a member from the server.")
    @app_commands.describe(member="The member to kick.", reason="Why they're being kicked.")
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.kick_members:
            await utils.deny(interaction, "I need the **Kick Members** permission first.")
            return
        problem = utils.hierarchy_problem(actor, member, guild.me)
        if problem:
            await utils.deny(interaction, problem)
            return

        reason = reason.strip() or NO_REASON
        await interaction.response.defer(ephemeral=True)
        try:
            await _notify(member, guild, "kicked", reason)
            await member.kick(reason=f"{reason} (by {actor})")
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused the kick. Check my role position and the Kick Members permission.",
                ephemeral=True,
            )
            return

        case = utils.STORE.add("kick", member.id, str(member), actor.id, str(actor), reason)
        await interaction.followup.send(
            f"Kicked **{member}** · Case `#{case['id']}`", ephemeral=True
        )
        await utils.send_log(guild, utils.case_embed(case, utils.BAD))

    # ------------------------------------------------------------ timeout

    @app_commands.command(
        name="timeout", description="Time out a member (they can't talk, react or join voice)."
    )
    @app_commands.describe(
        member="The member to time out.",
        duration="How long: e.g. 10m, 1h, 2d, 1h30m (max 28d).",
        reason="Why they're being timed out.",
    )
    async def timeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: str,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.moderate_members:
            await utils.deny(interaction, "I need the **Timeout Members** permission first.")
            return

        delta = utils.parse_duration(duration)
        if delta is None:
            await utils.deny(
                interaction, "Couldn't read that duration. Try `10m`, `1h`, `2d` or `1h30m`."
            )
            return
        if delta > dt.timedelta(days=28):
            await utils.deny(interaction, "Discord caps timeouts at **28 days**.")
            return
        problem = utils.hierarchy_problem(actor, member, guild.me)
        if problem:
            await utils.deny(interaction, problem)
            return

        reason = reason.strip() or NO_REASON
        nice = utils.human_timedelta(delta)
        await interaction.response.defer(ephemeral=True)
        try:
            await member.timeout(delta, reason=f"{reason} (by {actor})")
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused the timeout. Check my role position and the Timeout Members permission.",
                ephemeral=True,
            )
            return

        case = utils.STORE.add(
            "timeout", member.id, str(member), actor.id, str(actor), reason, {"duration": nice}
        )
        await interaction.followup.send(
            f"Timed out **{member}** for **{nice}** · Case `#{case['id']}`", ephemeral=True
        )
        await utils.send_log(guild, utils.case_embed(case, utils.WARN))
        await _notify(member, guild, "timed out", reason, nice)

    @app_commands.command(name="untimeout", description="Remove a timeout from a member.")
    @app_commands.describe(member="The member to un-timeout.", reason="Why.")
    async def untimeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        if not guild.me.guild_permissions.moderate_members:
            await utils.deny(interaction, "I need the **Timeout Members** permission first.")
            return
        problem = utils.hierarchy_problem(actor, member, guild.me)
        if problem:
            await utils.deny(interaction, problem)
            return

        reason = reason.strip() or NO_REASON
        await interaction.response.defer(ephemeral=True)
        try:
            await member.timeout(None, reason=f"{reason} (by {actor})")
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused. Check my role position and the Timeout Members permission.",
                ephemeral=True,
            )
            return

        case = utils.STORE.add(
            "untimeout", member.id, str(member), actor.id, str(actor), reason
        )
        await interaction.followup.send(
            f"Removed timeout from **{member}** · Case `#{case['id']}`", ephemeral=True
        )
        await utils.send_log(guild, utils.case_embed(case, utils.GOOD))

    # ------------------------------------------------------------ warnings

    @app_commands.command(name="warn", description="Warn a member (saved to their record).")
    @app_commands.describe(member="The member to warn.", reason="What they did.")
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        problem = utils.hierarchy_problem(actor, member, guild.me, need_bot_rank=False)
        if problem:
            await utils.deny(interaction, problem)
            return

        reason = reason.strip() or NO_REASON
        case = utils.STORE.add("warn", member.id, str(member), actor.id, str(actor), reason)
        total = len(utils.STORE.for_user(member.id, "warn"))
        await interaction.response.send_message(
            f"Warned **{member}** · Case `#{case['id']}` · they now have **{total}** warning(s).",
            ephemeral=True,
        )
        await utils.send_log(guild, utils.case_embed(case, utils.WARN))
        await _notify(member, guild, "warned", reason)

    @app_commands.command(name="warnings", description="List a member's warnings.")
    @app_commands.describe(member="Whose warnings to show.")
    async def warnings(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        cases = utils.STORE.for_user(member.id, "warn")
        if not cases:
            await interaction.response.send_message(
                f"**{member}** has no warnings.", ephemeral=True
            )
            return

        shown = cases[-15:]
        lines = [
            f"`#{c['id']}` · <t:{_unix(c['created_at'])}:d> · by <@{c['moderator_id']}> · "
            f"{utils.short(c['reason'], 120)}"
            for c in shown
        ]
        embed = discord.Embed(
            title=f"Warnings · {member}", description="\n".join(lines), color=utils.WARN
        )
        embed.set_footer(
            text=f"{len(cases)} warning(s) total · showing the latest {len(shown)}"
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="delwarn", description="Delete a warning by its case ID.")
    @app_commands.describe(
        case_id="The case number shown in /warnings.",
        reason="Why you're removing it.",
    )
    async def delwarn(
        self,
        interaction: discord.Interaction,
        case_id: int,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        case = utils.STORE.get(case_id)
        if case is None or case["type"] != "warn":
            await utils.deny(interaction, f"There's no warning with case ID `#{case_id}`.")
            return

        utils.STORE.remove(case_id)
        reason = reason.strip() or NO_REASON
        embed = discord.Embed(
            title=f"Warning removed · Case #{case_id}",
            color=utils.NEUTRAL,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="User", value=f"<@{case['user_id']}>", inline=True)
        embed.add_field(name="Original moderator", value=f"<@{case['moderator_id']}>", inline=True)
        embed.add_field(name="Removed by", value=actor.mention, inline=True)
        embed.add_field(
            name="Original reason", value=utils.short(case["reason"], 500), inline=False
        )
        embed.add_field(name="Removal reason", value=reason[:500], inline=False)
        await interaction.response.send_message(
            f"Removed warning `#{case_id}` from <@{case['user_id']}>.", ephemeral=True
        )
        await utils.send_log(guild, embed)

    @app_commands.command(name="history", description="Show the moderation history for a member.")
    @app_commands.describe(member="Whose history to show.")
    async def history(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        cases = utils.STORE.for_user(member.id)
        if not cases:
            await interaction.response.send_message(
                f"No moderation history for **{member}**.", ephemeral=True
            )
            return

        recent = cases[-12:]
        lines = []
        for c in recent:
            duration = c.get("extra", {}).get("duration")
            kind = c["type"] + (f" ({duration})" if duration else "")
            lines.append(
                f"`#{c['id']}` **{kind}** · <t:{_unix(c['created_at'])}:d> · "
                f"<@{c['moderator_id']}> · {utils.short(c['reason'], 90)}"
            )
        embed = discord.Embed(
            title=f"Mod history · {member}",
            description="\n".join(lines),
            color=utils.ACCENT,
        )
        embed.set_footer(
            text=f"{len(cases)} case(s) total · showing the latest {len(recent)}"
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ------------------------------------------------------------ channels

    @app_commands.command(name="purge", description="Bulk delete recent messages in this channel.")
    @app_commands.describe(
        amount="How many recent messages to scan (1-1000).",
        member="Only delete messages from this member.",
    )
    async def purge(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 1000],
        member: discord.Member | None = None,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        channel = interaction.channel
        me = guild.me
        if not (me.guild_permissions.manage_messages and me.guild_permissions.read_message_history):
            await utils.deny(
                interaction, "I need **Manage Messages** and **Read Message History** in this channel."
            )
            return
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await utils.deny(interaction, "This only works in text channels and threads.")
            return

        await interaction.response.defer(ephemeral=True)
        audit_reason = f"Purge by {actor}"
        try:
            if member is not None:
                deleted = await channel.purge(
                    limit=int(amount),
                    check=lambda msg: msg.author.id == member.id,
                    reason=audit_reason,
                )
            else:
                deleted = await channel.purge(limit=int(amount), reason=audit_reason)
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused — I need **Manage Messages** and **Read Message History** here.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            await interaction.followup.send(f"Purge failed: {exc}", ephemeral=True)
            return

        if member is not None:
            text = (
                f"Deleted **{len(deleted)}** message(s) from **{member}** "
                f"(scanned the last {int(amount)} messages)."
            )
        else:
            text = f"Deleted **{len(deleted)}** message(s)."
        await interaction.followup.send(text, ephemeral=True)

    @app_commands.command(name="slowmode", description="Set slowmode for a text channel (0 turns it off).")
    @app_commands.describe(
        seconds="Seconds users must wait between messages (0-21600).",
        channel="Channel to change (defaults to this one).",
        reason="Why.",
    )
    async def slowmode(
        self,
        interaction: discord.Interaction,
        seconds: app_commands.Range[int, 0, 21600],
        channel: discord.TextChannel | None = None,
        reason: str = NO_REASON,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        target = channel or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await utils.deny(interaction, "Pick a text channel.")
            return
        if not guild.me.guild_permissions.manage_channels:
            await utils.deny(interaction, "I need the **Manage Channels** permission first.")
            return

        reason = reason.strip() or NO_REASON
        await interaction.response.defer(ephemeral=True)
        try:
            await target.edit(slowmode_delay=int(seconds), reason=f"{reason} (by {actor})")
        except discord.Forbidden:
            await interaction.followup.send(
                "Discord refused — I need **Manage Channels**.", ephemeral=True
            )
            return

        summary = "Slowmode turned **off**." if seconds == 0 else f"Slowmode set to **{int(seconds)}s**."
        await interaction.followup.send(f"{summary} {target.mention}", ephemeral=True)
        embed = discord.Embed(
            title="Slowmode changed",
            description=f"{target.mention}: {summary}",
            color=utils.NEUTRAL,
        )
        embed.add_field(name="Moderator", value=actor.mention, inline=True)
        embed.add_field(name="Reason", value=utils.short(reason, 1024), inline=True)
        await utils.send_log(guild, embed)

    @app_commands.command(name="lock", description="Stop @everyone from sending messages in a text channel.")
    @app_commands.describe(
        channel="Channel to lock (defaults to this one).", reason="Why."
    )
    async def lock(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        reason: str = NO_REASON,
    ) -> None:
        await self._set_lock(interaction, channel, locked=True, reason=reason)

    @app_commands.command(name="unlock", description="Let @everyone send messages in a text channel again.")
    @app_commands.describe(
        channel="Channel to unlock (defaults to this one).", reason="Why."
    )
    async def unlock(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        reason: str = NO_REASON,
    ) -> None:
        await self._set_lock(interaction, channel, locked=False, reason=reason)

    async def _set_lock(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None,
        *,
        locked: bool,
        reason: str,
    ) -> None:
        guild = interaction.guild
        actor = interaction.user
        target = channel or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await utils.deny(interaction, "Pick a text channel.")
            return
        me = guild.me
        if not (me.guild_permissions.manage_channels and me.guild_permissions.manage_roles):
            await utils.deny(
                interaction,
                "I need **Manage Channels** and **Manage Roles** to change channel permissions.",
            )
            return

        everyone = guild.default_role
        overwrite = target.overwrites_for(everyone)
        if locked and overwrite.send_messages is False:
            await utils.deny(interaction, f"{target.mention} is already locked.")
            return
        if not locked and overwrite.send_messages is not False:
            await utils.deny(interaction, f"{target.mention} isn't locked.")
            return

        reason = reason.strip() or NO_REASON
        overwrite.send_messages = False if locked else None
        try:
            if overwrite.is_empty():
                # Nothing left in the overwrite: remove it entirely.
                await target.set_permissions(everyone, overwrite=None, reason=f"{reason} (by {actor})")
            else:
                await target.set_permissions(everyone, overwrite=overwrite, reason=f"{reason} (by {actor})")
        except discord.Forbidden:
            await utils.deny(
                interaction,
                "Discord refused — I need **Manage Channels** and **Manage Roles**.",
            )
            return

        icon = "🔒" if locked else "🔓"
        word = "Locked" if locked else "Unlocked"
        await interaction.response.send_message(f"{icon} {word} {target.mention}.", ephemeral=True)
        embed = discord.Embed(
            title=f"Channel {'locked' if locked else 'unlocked'}",
            description=f"{target.mention} · {reason}",
            color=utils.BAD if locked else utils.GOOD,
        )
        embed.add_field(name="Moderator", value=actor.mention, inline=True)
        await utils.send_log(guild, embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
