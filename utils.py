"""Shared helpers: durations, the mod-case store, access checks and logging."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading

import discord

import config

# Every embed sidebar is white, no matter what kind of event it is.
WHITE = discord.Color(0xFFFFFF)
ACCENT = WHITE
GOOD = WHITE
WARN = WHITE
BAD = WHITE
NEUTRAL = WHITE

# Permissions the invite link (/invite) asks for.
BOT_PERMISSIONS = (
    "view_channel",
    "send_messages",
    "embed_links",
    "read_message_history",
    "ban_members",
    "kick_members",
    "moderate_members",
    "manage_messages",
    "manage_roles",
    "manage_channels",
)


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
    member: discord.abc.User, timestamp: dt.datetime | None = None
) -> discord.Embed:
    """Public ban notice laid out like Discord's own "Member Banned" box.

    White sidebar (per the server's embed style), author line with the user's
    avatar, mention + username as the text, big avatar on the right, and the
    footer reads "ID: <id> • <time>" thanks to the embed timestamp.
    """
    avatar = member.display_avatar.url
    embed = discord.Embed(
        color=WHITE,
        description=f"<@{member.id}> {member.name}",
        timestamp=timestamp or dt.datetime.now(dt.timezone.utc),
    )
    embed.set_author(name="Member Banned", icon_url=avatar)
    embed.set_thumbnail(url=avatar)
    embed.set_footer(text=f"ID: {member.id}")
    return embed


def case_embed(
    case: dict, color: discord.Color, title: str | None = None
) -> discord.Embed:
    embed = discord.Embed(
        title=title or f"{case['type'].capitalize()} · Case #{case['id']}",
        color=color,
        timestamp=dt.datetime.fromisoformat(case["created_at"]),
    )
    embed.add_field(
        name="User",
        value=f"<@{case['user_id']}> (`{case['user_id']}`)",
        inline=True,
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

async def send_log(guild: discord.Guild, embed: discord.Embed) -> None:
    """Post an embed to the configured mod-log channel, if there is one."""
    channel_id = config.opt_id("log_channel_id")
    if not channel_id:
        return
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        return
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass
