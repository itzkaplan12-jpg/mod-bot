"""Shared helpers: durations, the mod-case store, access checks and logging."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import threading

import discord

import config

logger = logging.getLogger("modbot.utils")

# Every embed sidebar uses the brand silver from the logo (MARKET text/Litecoin),
# no matter what kind of event it is.
BRAND = discord.Color(0xAEB6C2)
ACCENT = BRAND
GOOD = BRAND
WARN = BRAND
BAD = BRAND
NEUTRAL = BRAND

# ---------------------------------------------------------------- text

def short(text: str, limit: int = 120) -> str:
    """Collapse whitespace and cut to a safe embed length."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


async def deny(interaction: discord.Interaction, text: str) -> None:
    """Send an ephemeral error, whether or not the interaction was deferred."""
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def try_dm(user: discord.abc.User, embed: discord.Embed) -> bool:
    """DM someone; returns False if their DMs are closed."""
    try:
        await user.send(embed=embed)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


# ---------------------------------------------------------------- durations

_DURATION_PART = re.compile(r"(\d+)(mo|[smhdw])", re.IGNORECASE)
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "mo": 2592000}


def parse_duration(text: str) -> dt.timedelta | None:
    """'30m', '2h15m', '1d', '1w' -> timedelta. Anything else -> None."""
    cleaned = text.strip().lower().replace(" ", "")
    if not cleaned:
        return None
    total, pos = 0, 0
    for match in _DURATION_PART.finditer(cleaned):
        if match.start() != pos:
            return None
        total += int(match.group(1)) * _UNIT_SECONDS[match.group(2)]
        pos = match.end()
    if pos != len(cleaned) or total <= 0:
        return None
    return dt.timedelta(seconds=total)


def human_timedelta(delta: dt.timedelta) -> str:
    total = int(delta.total_seconds())
    parts = []
    for label, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if total >= size:
            amount, total = divmod(total, size)
            parts.append(f"{amount}{label}")
    return " ".join(parts) or "0s"


# ---------------------------------------------------------------- cases

class CaseStore:
    """Mod cases (warns, bans, kicks, ...) persisted to one JSON file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.next_id = 1
        self.cases: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.next_id = int(data.get("next_id", 1))
            self.cases = list(data.get("cases", []))
        except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError):
            # Corrupt file: keep the bytes so nothing is silently lost.
            try:
                os.replace(self.path, self.path + ".broken")
            except OSError:
                pass

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"next_id": self.next_id, "cases": self.cases}, fh, indent=2)
        os.replace(tmp, self.path)

    def add(
        self,
        kind: str,
        user_id: int,
        user_name: str,
        moderator_id: int,
        moderator_name: str,
        reason: str,
        extra: dict | None = None,
    ) -> dict:
        with self._lock:
            case = {
                "id": self.next_id,
                "type": kind,
                "user_id": int(user_id),
                "user": user_name,
                "moderator_id": int(moderator_id),
                "moderator": moderator_name,
                "reason": reason,
                "extra": extra or {},
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            self.next_id += 1
            self.cases.append(case)
            self._save()
            return case

    def get(self, case_id: int) -> dict | None:
        return next((c for c in self.cases if c["id"] == case_id), None)

    def remove(self, case_id: int) -> dict | None:
        with self._lock:
            for i, case in enumerate(self.cases):
                if case["id"] == case_id:
                    removed = self.cases.pop(i)
                    self._save()
                    return removed
            return None

    def for_user(self, user_id: int, kind: str | None = None) -> list[dict]:
        return [
            c
            for c in self.cases
            if c["user_id"] == user_id and (kind is None or c["type"] == kind)
        ]


STORE = CaseStore(os.path.join(config.DATA_DIR, "cases.json"))


def ban_notice_embed(
    member: discord.abc.User,
    reason: str | None = None,
    timestamp: dt.datetime | None = None,
) -> discord.Embed:
    """Public ban notice laid out like Discord's own "Member Banned" box.

    Brand silver sidebar (from the server logo), author line with the user's
    avatar, mention + username + reason as the text, big avatar on the right,
    and the footer reads "ID: <id> • <time>" thanks to the embed timestamp.
    """
    avatar = member.display_avatar.url
    reason_text = short(reason, 500) if reason else "No reason given"
    embed = discord.Embed(
        color=BRAND,
        description=f"<@{member.id}> {member.name}\n**Reason:** {reason_text}",
        timestamp=timestamp or dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="Member Banned", icon_url=avatar)
    embed.set_thumbnail(url=avatar)
    embed.set_footer(text=f"ID: {member.id}")
    return embed


CASE_TITLES = {
    "ban": "Member Banned",
    "unban": "Member Unbanned",
    "kick": "Member Kicked",
    "timeout": "Member Timed Out",
    "untimeout": "Timeout Removed",
    "warn": "Warning",
    "automod": "AutoMod",
    "appeal_denied": "Ban Appeal Denied",
}


def case_embed(
    case: dict, color: discord.Color, title: str | None = None
) -> discord.Embed:
    """Embed for the private #mod-history channel (never shows case numbers)."""
    embed = discord.Embed(
        title=title or CASE_TITLES.get(case["type"], case["type"].capitalize()),
        color=color,
        timestamp=dt.datetime.fromisoformat(case["created_at"]),
    )
    # Store the username at the time of the action next to the permanent
    # mention + ID, so searching by an old name or by ID both find it.
    embed.add_field(
        name="User",
        value=f"{case['user']} · <@{case['user_id']}>\n`{case['user_id']}`",
        inline=False,
    )
    embed.add_field(name="Moderator", value=f"<@{case['moderator_id']}>", inline=True)
    duration = case.get("extra", {}).get("duration")
    if duration:
        embed.add_field(name="Duration", value=duration, inline=True)
    embed.add_field(
        name="Reason", value=short(case["reason"], 1024) or "No reason given", inline=False
    )
    return embed


# ---------------------------------------------------------------- access

def is_owner(user_id: int) -> bool:
    return user_id == config.opt_id("owner_id")


def has_mod_role(member: discord.Member) -> bool:
    role_id = config.opt_id("mod_role_id")
    return role_id is not None and any(r.id == role_id for r in member.roles)


def has_access(member: discord.Member) -> bool:
    """Only the owner and holders of the configured staff role may use the bot."""
    return is_owner(member.id) or has_mod_role(member)


def is_home_guild(guild: discord.Guild | None) -> bool:
    """True only in the server configured as guild_id (private bot)."""
    if guild is None:
        return False
    home = config.opt_id("guild_id")
    return home is None or guild.id == home


async def deny_no_access(interaction: discord.Interaction) -> None:
    """Tell someone without the staff role that the bot is restricted."""
    role_name = "staff"
    role_id = config.opt_id("mod_role_id")
    guild = interaction.guild
    if guild is not None and role_id is not None:
        role = guild.get_role(role_id)
        if role is not None:
            role_name = role.name
    await deny(interaction, f"Only members with the **{role_name}** role can use this.")


def hierarchy_problem(
    actor: discord.Member,
    target: discord.Member,
    bot_member: discord.Member,
    *,
    need_bot_rank: bool = True,
) -> str | None:
    """Return why actor can't moderate target, or None if it's fine."""
    if target.id == actor.id:
        return "You can't do that to yourself."
    if target.id == bot_member.id:
        return "I can't do that to myself."
    if is_owner(target.id):
        return "That's the server owner — I won't touch them."
    if need_bot_rank and target.top_role >= bot_member.top_role:
        return (
            f"{target.mention}'s highest role is at or above mine. "
            "Move my role above theirs first."
        )
    if not is_owner(actor.id) and target.top_role >= actor.top_role:
        return f"You can't do that to {target.mention} — their highest role is at or above yours."
    return None


# ---------------------------------------------------------------- logging

CHANNELS_PATH = os.path.join(config.DATA_DIR, "channels.json")
PRIVATE_CATEGORY_KEY = "private_category"
PRIVATE_CATEGORY_NAME = "Kaplan"
BOT_NICKNAME = "Kaplan"
BOT_ROLE_NAME = "Kaplan Bot"


def _load_channel_ids() -> dict:
    try:
        with open(CHANNELS_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_channel_ids(data: dict) -> None:
    tmp = CHANNELS_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, CHANNELS_PATH)
    except OSError:
        logger.warning("Could not save channel IDs")


async def _get_owner(guild: discord.Guild) -> discord.Member | None:
    owner_id = config.opt_id("owner_id") or guild.owner_id
    owner = guild.get_member(owner_id)
    if owner is None:
        try:
            owner = await guild.fetch_member(owner_id)
        except discord.HTTPException:
            owner = None
    return owner


def _private_overwrites(
    guild: discord.Guild, bot_member: discord.Member, owner: discord.Member | None
) -> dict:
    """@everyone hidden; only the owner and the bot may view and use the channel."""
    allow = dict(
        view_channel=True,
        send_messages=True,
        embed_links=True,
        attach_files=True,
        read_message_history=True,
    )
    overwrites: dict = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    overwrites[bot_member] = discord.PermissionOverwrite(**allow)
    if owner is not None:
        overwrites[owner] = discord.PermissionOverwrite(**allow)
    return overwrites


def _overwrites_match(current: dict, expected: dict) -> bool:
    if set(current) != set(expected):
        return False
    return all(
        current[target].pair() == wanted.pair() for target, wanted in expected.items()
    )


async def ensure_private_category(
    guild: discord.Guild, *, sync: bool = False
) -> discord.CategoryChannel | None:
    """Get or create the private "Kaplan" category, kept below all other categories.

    sync=True (startup) also fixes the permissions/location if someone changed
    them; sync=False is the cheap lookup used before every history post.
    """
    ids = _load_channel_ids()
    saved = ids.get(PRIVATE_CATEGORY_KEY)
    category = None
    if isinstance(saved, int) or (isinstance(saved, str) and saved.isdigit()):
        found = guild.get_channel(int(saved))
        if isinstance(found, discord.CategoryChannel):
            category = found
    if category is not None and not sync:
        return category

    bot_member = guild.me
    if bot_member is None:
        return None
    if category is None:
        category = next(
            (c for c in guild.categories if c.name.lower() == PRIVATE_CATEGORY_NAME.lower()),
            None,
        )
    owner = await _get_owner(guild)
    overwrites = _private_overwrites(guild, bot_member, owner)

    if category is None:
        others = [c.position for c in guild.categories]
        position = (max(others) + 1) if others else 0
        try:
            category = await guild.create_category(
                PRIVATE_CATEGORY_NAME,
                overwrites=overwrites,
                position=position,
                reason="Private category for the owner and the bot",
            )
        except discord.HTTPException as exc:
            logger.warning("Could not create the private category: %s", exc)
            return None
    else:
        others = [c.position for c in guild.categories if c.id != category.id]
        move_to = (
            max(others) + 1 if others and category.position <= max(others) else None
        )
        edit_kwargs: dict = {}
        if owner is None:
            # Don't strip the owner's existing access just because their member
            # object couldn't be resolved this time.
            logger.warning(
                "Could not resolve the owner; leaving %s category permissions unchanged",
                PRIVATE_CATEGORY_NAME,
            )
        elif not _overwrites_match(category.overwrites, overwrites):
            edit_kwargs["overwrites"] = overwrites
        if move_to is not None:
            edit_kwargs["position"] = move_to
        if edit_kwargs:
            try:
                await category.edit(
                    reason="Keep the Kaplan category private and below the other categories",
                    **edit_kwargs,
                )
            except discord.HTTPException:
                logger.warning("Could not update the private category %s", PRIVATE_CATEGORY_NAME)

    ids[PRIVATE_CATEGORY_KEY] = category.id
    _save_channel_ids(ids)
    return category


async def ensure_private_channel(
    guild: discord.Guild,
    key: str,
    name: str,
    *,
    category: discord.CategoryChannel | None = None,
) -> discord.TextChannel | None:
    """Get or create a text channel only the owner and the bot can see.

    With a category, the channel is kept inside it and inherits the category's
    private permissions; without one it gets its own private overwrites.
    Channel IDs are remembered in data/channels.json, so renaming the channel
    keeps working and the tracked repo config never changes at runtime.
    """
    ids = _load_channel_ids()
    channel = None
    saved = ids.get(key)
    if isinstance(saved, int) or (isinstance(saved, str) and saved.isdigit()):
        found = guild.get_channel(int(saved))
        if isinstance(found, discord.TextChannel):
            channel = found
    if channel is None:
        channel = discord.utils.get(guild.text_channels, name=name)

    bot_member = guild.me
    if bot_member is None:
        return channel

    if category is not None:
        # Discord doesn't inherit category permissions dynamically: a channel
        # is private only while its own overwrites match the category's. Give
        # it the category's private overwrites explicitly and repair it if it
        # was desynced or cleared (which would make it public).
        private_overwrites = dict(category.overwrites)
        if channel is None:
            try:
                channel = await guild.create_text_channel(
                    name,
                    category=category,
                    overwrites=private_overwrites,
                    reason="Private owner + bot channel",
                )
            except discord.HTTPException as exc:
                logger.warning("Could not create private #%s: %s", name, exc)
                return None
        else:
            edit_kwargs: dict = {}
            if channel.category_id != category.id:
                edit_kwargs["category"] = category
            if not _overwrites_match(channel.overwrites, private_overwrites):
                edit_kwargs["overwrites"] = private_overwrites
            if edit_kwargs:
                try:
                    await channel.edit(
                        reason=f"Keep #{name} private in the {category.name} category",
                        **edit_kwargs,
                    )
                except discord.HTTPException:
                    logger.warning("Could not move #%s into the private category", name)
    else:
        owner = await _get_owner(guild)
        expected = _private_overwrites(guild, bot_member, owner)
        if channel is None:
            try:
                channel = await guild.create_text_channel(
                    name, overwrites=expected, reason="Private owner + bot channel"
                )
            except discord.HTTPException as exc:
                logger.warning("Could not create private #%s: %s", name, exc)
                return None
        elif owner is None:
            logger.warning(
                "Could not resolve the owner; leaving #%s permissions unchanged", name
            )
        elif not _overwrites_match(channel.overwrites, expected):
            try:
                await channel.edit(
                    overwrites=expected,
                    reason=f"Keep #{name} private to the owner and the bot",
                )
            except discord.HTTPException:
                logger.warning("Could not update permissions on #%s", name)

    ids[key] = channel.id
    _save_channel_ids(ids)
    return channel


async def send_log(guild: discord.Guild, embed: discord.Embed) -> None:
    """Post an embed to the private #mod-history channel (inside the Kaplan category)."""
    category = await ensure_private_category(guild)
    channel = await ensure_private_channel(
        guild, "mod-history", "mod-history", category=category
    )
    if channel is None:
        return
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        logger.warning("Could not post to #mod-history")


async def ensure_bot_branding(guild: discord.Guild) -> None:
    """Show the bot as "Kaplan" in this server and name its own role "Kaplan Bot"."""
    me = guild.me
    if me is None:
        return
    if getattr(me, "nick", None) != BOT_NICKNAME:
        try:
            await me.edit(nick=BOT_NICKNAME, reason="Private staff bot branding")
        except discord.HTTPException as exc:
            logger.warning("Could not set my server nickname to %s: %s", BOT_NICKNAME, exc)
    role = next(
        (r for r in me.roles if r.is_bot_managed() and r.tags and r.tags.bot_id == me.id),
        None,
    )
    if role is not None and role.name != BOT_ROLE_NAME:
        try:
            await role.edit(name=BOT_ROLE_NAME, reason="Private staff bot branding")
        except discord.HTTPException as exc:
            logger.warning(
                "Could not rename my role to %s (Discord may block a bot from editing "
                "its own role — rename it by hand in Server Settings → Roles): %s",
                BOT_ROLE_NAME,
                exc,
            )
