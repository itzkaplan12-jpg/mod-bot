"""Middleman (MM) requests: request panel, modal form and private MM ticket channels."""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os
import re

import discord
from discord import app_commands
from discord.ext import commands

import config
import utils

logger = logging.getLogger("modbot.mm")

BRAND = utils.BRAND
MM_CATEGORY_NAME = "MM Tickets"
MM_CATEGORY_KEY = "mm_category"
MM_LOGS_KEY = "mm-logs"
MM_LOGS_NAME = "mm-logs"
TICKETS_PATH = os.path.join(config.DATA_DIR, "mm_tickets.json")
TRANSCRIPTS_DIR = os.path.join(config.DATA_DIR, "mm_transcripts")
# channel_id -> {"channel_id", "channel_name", "info", "messages"}
TRANSCRIPTS: dict[int, dict] = {}
PANEL_TITLE = "Middleman Service"
PANEL_TEXT = (
    "All MMs are completely free of charge and tips are appreciated.\n\n"
    "By requesting an MM you agree to our rules.\n\n"
    "Press **Request MM** below to open a ticket."
)
RULES_TITLE = "Middleman Service Rules"
MM_RULES: tuple[str, ...] = (
    "**All MMs are completely free.** Tips are appreciated, never required.",
    "**Trade only through an MM ticket.** All MM messages, confirmations, proof, "
    "and trade details must stay inside the ticket — not in DMs.",
    "**Agree on the trade first.** Both sides must clearly agree on the item(s) "
    "and price before starting.",
    "**The MM holds the items first.** Nothing is released until both sides "
    "confirm they received what was agreed.",
    "**No fake proof, edited screenshots, or impersonating an MM.** Scammers get "
    "banned from the server.",
    "**Don't waste the MM's time.** Have your items/payment ready and respond in "
    "the ticket.",
    "**Keep ticket contents private.** Don't share or leak anything from a ticket.",
    "**Follow the MM's instructions.** If something goes wrong, stop and wait for "
    "the MM.",
    "**The MM only holds the items and runs the trade.** We don't inspect or "
    "guarantee items. Duped items, take-backs, chargebacks, scams, or any losses "
    "are on the traders — not the MM or owner.",
    "**No loopholes or rule-twisting.** If something is unclear, ask the MM first. "
    "Trying to take advantage of the rules can get you banned from MM tickets or "
    "the server.",
    "**MM and owner decisions are final.** Breaking the rules or attempting a "
    "scam means the punishment and any loss are on you.",
)
TICKET_TITLE = "MM Ticket"
REQUEST_BUTTON_ID = "mm:request"
RULES_BUTTON_ID = "mm:rules"
REQ_MM_CHANNEL_NAMES = {
    "reqmm",
    "requestmm",
    "mmrequest",
    "mmrequests",
    "requestmiddleman",
    "middlemanrequests",
}

TICKET_ALLOW = dict(
    view_channel=True,
    send_messages=True,
    read_message_history=True,
    embed_links=True,
    attach_files=True,
    add_reactions=True,
)
# Requesters/other users may chat in their ticket but can never delete or
# tamper with it, even if one of their roles normally has Manage Channels.
TICKET_DENY = dict(
    manage_channels=False,
    manage_roles=False,
    manage_webhooks=False,
)
OWNER_ALLOW = dict(
    view_channel=True,
    send_messages=True,
    embed_links=True,
    attach_files=True,
    read_message_history=True,
    manage_channels=True,
    manage_messages=True,
)

_MENTION_RE = re.compile(r"<@!?(\d+)>")


def panel_embed() -> discord.Embed:
    return discord.Embed(title=PANEL_TITLE, description=PANEL_TEXT, color=BRAND)


def rules_embed() -> discord.Embed:
    lines = [f"**{index}.** {rule}" for index, rule in enumerate(MM_RULES, start=1)]
    embed = discord.Embed(
        title=RULES_TITLE,
        description="\n\n".join(lines),
        color=BRAND,
    )
    embed.set_footer(text="By requesting an MM you agree to these rules.")
    return embed


def _load_tickets() -> dict:
    try:
        with open(TICKETS_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_tickets(tickets: dict) -> None:
    tmp = TICKETS_PATH + ".tmp"
    try:
        os.makedirs(os.path.dirname(TICKETS_PATH), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(tickets, fh, indent=2)
        os.replace(tmp, TICKETS_PATH)
    except OSError:
        logger.warning("Could not save MM ticket data")


# ---------------------------------------------------------------- transcripts


def _transcript_path(channel_id: int) -> str:
    return os.path.join(TRANSCRIPTS_DIR, f"{int(channel_id)}.json")


def _load_transcript(channel_id: int) -> dict:
    cid = int(channel_id)
    cached = TRANSCRIPTS.get(cid)
    if cached is not None:
        return cached
    data = None
    try:
        with open(_transcript_path(cid), encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict) and isinstance(raw.get("messages"), list):
            data = raw
    except (OSError, json.JSONDecodeError):
        data = None
    if data is None:
        data = {"channel_id": cid, "channel_name": "", "info": {}, "messages": []}
    else:
        data["channel_id"] = cid
        data.setdefault("channel_name", "")
        if not isinstance(data.get("info"), dict):
            data["info"] = {}
    TRANSCRIPTS[cid] = data
    return data


def _save_transcript(channel_id: int, data: dict) -> None:
    path = _transcript_path(channel_id)
    tmp = path + ".tmp"
    try:
        os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)
    except OSError:
        logger.warning("Could not save MM transcript for channel %s", channel_id)


def _remove_transcript(channel_id: int) -> None:
    TRANSCRIPTS.pop(int(channel_id), None)
    try:
        os.remove(_transcript_path(channel_id))
    except OSError:
        pass


def _embed_snapshot(embed) -> dict:
    footer = getattr(embed, "footer", None)
    fields = [
        {
            "name": getattr(field, "name", "") or "",
            "value": getattr(field, "value", "") or "",
        }
        for field in (getattr(embed, "fields", None) or [])
    ]
    return {
        "title": getattr(embed, "title", None),
        "description": getattr(embed, "description", None),
        "fields": fields,
        "footer": getattr(footer, "text", None) if footer is not None else None,
    }


def _message_record(message) -> dict:
    author = getattr(message, "author", None)
    created_at = getattr(message, "created_at", None)
    if hasattr(created_at, "isoformat"):
        created_iso = created_at.isoformat()
    elif created_at:
        created_iso = str(created_at)
    else:
        created_iso = ""
    attachments = [
        {
            "filename": str(getattr(att, "filename", "file")),
            "url": str(getattr(att, "url", "")),
        }
        for att in (getattr(message, "attachments", None) or [])
    ]
    return {
        "id": getattr(message, "id", None),
        "author_id": getattr(author, "id", None),
        "author": str(author) if author is not None else "Unknown",
        "bot": bool(getattr(author, "bot", False)),
        "created_at": created_iso,
        "content": str(getattr(message, "content", "") or ""),
        "embeds": [
            _embed_snapshot(embed)
            for embed in (getattr(message, "embeds", None) or [])
        ],
        "attachments": attachments,
    }


def _record_ticket_message(channel_id: int, message) -> dict:
    data = _load_transcript(channel_id)
    record = _message_record(message)
    messages = data.setdefault("messages", [])
    replaced = False
    if record.get("id") is not None:
        for index, existing in enumerate(messages):
            if existing.get("id") == record["id"]:
                messages[index] = record
                replaced = True
                break
    if not replaced:
        messages.append(record)
    _save_transcript(channel_id, data)
    return data


def _init_ticket_transcript(channel, info: dict, first_message=None) -> dict:
    cid = int(channel.id)
    data = {
        "channel_id": cid,
        "channel_name": getattr(channel, "name", "") or "",
        "info": dict(info),
        "messages": [],
    }
    if first_message is not None:
        data["messages"].append(_message_record(first_message))
    TRANSCRIPTS[cid] = data
    _save_transcript(cid, data)
    return data


def _enrich_ticket_info(guild: discord.Guild, info: dict) -> dict:
    """Fill in requester/other usernames for tickets saved by older versions."""
    enriched = dict(info)
    for id_key, name_key in (
        ("requester_id", "requester_name"),
        ("other_id", "other_name"),
    ):
        if enriched.get(name_key):
            continue
        member_id = enriched.get(id_key)
        if not member_id:
            continue
        try:
            member = guild.get_member(int(member_id))
        except (TypeError, ValueError):
            member = None
        if member is not None:
            enriched[name_key] = str(member)
    return enriched


async def load_ticket_transcripts(guild: discord.Guild) -> None:
    """Rebuild in-memory/disk transcripts for open tickets (e.g. after a restart)."""
    tickets = _load_tickets()
    for channel_id_text, info in tickets.items():
        try:
            cid = int(channel_id_text)
        except (TypeError, ValueError):
            continue
        channel = guild.get_channel(cid)
        if channel is None or not hasattr(channel, "history"):
            continue
        data = {
            "channel_id": cid,
            "channel_name": getattr(channel, "name", "") or "",
            "info": _enrich_ticket_info(guild, info) if isinstance(info, dict) else {},
            "messages": [],
        }
        try:
            async for message in channel.history(limit=None, oldest_first=True):
                data["messages"].append(_message_record(message))
        except discord.HTTPException as exc:
            logger.warning(
                "Could not read history for MM ticket #%s: %s",
                getattr(channel, "name", "?"),
                exc,
            )
            continue
        TRANSCRIPTS[cid] = data
        _save_transcript(cid, data)


def _display_time(value) -> str:
    if not value:
        return "?"
    try:
        when = dt.datetime.fromisoformat(str(value))
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError):
        return str(value)


def build_transcript(data: dict) -> tuple[str, discord.Embed, str]:
    """Build (text file content, summary embed, filename) for a closed ticket."""
    info = data.get("info") or {}
    channel_id = data.get("channel_id")
    channel_name = data.get("channel_name") or f"mm-ticket-{channel_id}"
    messages = data.get("messages") or []
    closed_at = discord.utils.utcnow()
    requester_id = info.get("requester_id")
    requester_name = info.get("requester_name") or "Unknown"
    other_id = info.get("other_id")
    other_name = info.get("other_name") or "Unknown"

    lines = [
        "MM Ticket Transcript",
        "====================",
        f"Channel: #{channel_name} (ID: {channel_id})",
        f"Requested by: {requester_name} (ID: {requester_id})",
    ]
    if other_id:
        lines.append(f"Other user: {other_name} (ID: {other_id})")
    else:
        lines.append(f"Other user: {other_name} (not found in server)")
    lines.extend(
        [
            f"Ticket opened: {_display_time(info.get('created_at'))}",
            f"Transcript saved: {closed_at.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"Messages: {len(messages)}",
            "",
            "--------------------",
            "",
        ]
    )
    for record in messages:
        bot_tag = " [BOT]" if record.get("bot") else ""
        lines.append(
            f"[{_display_time(record.get('created_at'))}] "
            f"{record.get('author') or 'Unknown'}{bot_tag} "
            f"(ID: {record.get('author_id')})"
        )
        content = record.get("content") or ""
        if content:
            for line in str(content).splitlines():
                lines.append(f"  {line}")
        for att in record.get("attachments") or []:
            lines.append(f"  [Attachment] {att.get('filename', 'file')}: {att.get('url', '')}")
        for embed in record.get("embeds") or []:
            if embed.get("title"):
                lines.append(f"  [Embed] {embed['title']}")
            if embed.get("description"):
                for line in str(embed["description"]).splitlines():
                    lines.append(f"  {line}")
            for field in embed.get("fields") or []:
                lines.append(f"  {field.get('name', '')}: {field.get('value', '')}")
            if embed.get("footer"):
                lines.append(f"  ({embed['footer']})")
        if not content and not record.get("attachments") and not record.get("embeds"):
            lines.append("  (no text)")
        lines.append("")

    embed = discord.Embed(title="MM Ticket Transcript", color=BRAND, timestamp=closed_at)
    embed.add_field(
        name="Ticket",
        value=f"#{channel_name} · `{channel_id}`",
        inline=False,
    )
    if requester_id:
        embed.add_field(
            name="Requested by",
            value=f"<@{requester_id}> · {requester_name}",
            inline=True,
        )
    else:
        embed.add_field(name="Requested by", value=requester_name, inline=True)
    if other_id:
        embed.add_field(
            name="Other user",
            value=f"<@{other_id}> · {other_name}",
            inline=True,
        )
    else:
        embed.add_field(name="Other user", value=f"{other_name} (not found)", inline=True)
    embed.add_field(name="Messages", value=str(len(messages)), inline=True)
    embed.add_field(name="Transcript", value="Full transcript attached below.", inline=False)

    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(channel_name)).strip("-")
    safe_name = safe_name or f"ticket-{channel_id}"
    filename = f"mm-{safe_name}-{channel_id}.txt"
    if len(filename) > 100:
        filename = filename[: -len(f"-{channel_id}.txt")] + f"-{channel_id}.txt"
    return "\n".join(lines), embed, filename


async def post_mm_transcript(guild: discord.Guild, data: dict) -> bool:
    """Post a closed ticket's transcript into the private #mm-logs channel."""
    logs = await ensure_mm_logs_channel(guild)
    if logs is None:
        logger.warning("Could not open the private #mm-logs channel to save a transcript")
        return False
    text, embed, filename = build_transcript(data)
    file = discord.File(io.BytesIO(text.encode("utf-8")), filename=filename)
    try:
        await logs.send(
            embed=embed,
            file=file,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return True
    except discord.HTTPException as exc:
        logger.warning("Could not post an MM transcript to #mm-logs: %s", exc)
        return False


async def close_ticket_channel(guild: discord.Guild, channel) -> bool:
    """Handle a deleted ticket channel: post its transcript to #mm-logs."""
    try:
        cid = int(channel.id)
    except (TypeError, ValueError):
        return False
    tickets = _load_tickets()
    info = tickets.pop(str(cid), None)
    if info is not None:
        _save_tickets(tickets)
    if (
        info is None
        and cid not in TRANSCRIPTS
        and not os.path.isfile(_transcript_path(cid))
    ):
        return False
    data = _load_transcript(cid)
    if isinstance(info, dict):
        merged = dict(data.get("info") or {})
        merged.update(info)
        data["info"] = _enrich_ticket_info(guild, merged)
    if info is None and not data.get("info") and not data.get("messages"):
        return False
    data["channel_id"] = cid
    data["channel_name"] = getattr(channel, "name", None) or data.get("channel_name") or ""
    posted = await post_mm_transcript(guild, data)
    if posted:
        _remove_transcript(cid)
    return posted


def requester_open_ticket(
    guild: discord.Guild, requester_id: int
) -> tuple[discord.TextChannel | None, dict]:
    """Return the requester's open ticket channel (if any) and pruned ticket data.

    A ticket counts as open while its channel still exists; deleting the ticket
    channel frees the requester to open a new one. Only the requester is limited
    — someone can still be the other user in other people's tickets.
    """
    tickets = _load_tickets()
    pruned: dict = {}
    changed = False
    for channel_id, info in tickets.items():
        try:
            cid = int(channel_id)
        except (TypeError, ValueError):
            changed = True
            continue
        channel = guild.get_channel(cid)
        if channel is None:
            changed = True  # channel was deleted -> ticket is closed
            continue
        pruned[str(cid)] = info
    if changed:
        _save_tickets(pruned)
    for channel_id, info in pruned.items():
        if str(info.get("requester_id")) == str(requester_id):
            return guild.get_channel(int(channel_id)), pruned
    return None, pruned


def _normalize_channel_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def find_req_mm_channel(guild: discord.Guild) -> discord.TextChannel | None:
    """Find the public request channel by name (e.g. #req-mm)."""
    for channel in guild.text_channels:
        if _normalize_channel_name(channel.name) in REQ_MM_CHANNEL_NAMES:
            return channel
    return None


def _has_custom_id(message: discord.Message, custom_id: str) -> bool:
    for row in getattr(message, "components", None) or []:
        children = getattr(row, "children", None)
        if children is None and isinstance(row, dict):
            children = row.get("components", [])
        for comp in children or []:
            cid = getattr(comp, "custom_id", None)
            if cid is None and isinstance(comp, dict):
                cid = comp.get("custom_id")
            if cid == custom_id:
                return True
    return False


def _is_mm_panel(message: discord.Message, bot_id: int) -> bool:
    author = getattr(message, "author", None)
    return getattr(author, "id", None) == bot_id and _has_custom_id(
        message, REQUEST_BUTTON_ID
    )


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
        and _has_custom_id(message, REQUEST_BUTTON_ID)
        and _has_custom_id(message, RULES_BUTTON_ID)
    )


async def ensure_mm_panel(guild: discord.Guild, bot: discord.Client) -> None:
    """Keep the MM request panel posted and up to date in #req-mm."""
    channel = find_req_mm_channel(guild)
    if channel is None:
        logger.info(
            "No #req-mm channel found — run /mmpanel in your request channel to post the MM panel."
        )
        return
    if not hasattr(channel, "history") or not hasattr(channel, "send"):
        return
    bot_user = getattr(bot, "user", None)
    if bot_user is None:
        return

    panels: list[discord.Message] = []
    try:
        async for message in channel.history(limit=100):
            if _is_mm_panel(message, bot_user.id):
                panels.append(message)
    except discord.HTTPException as exc:
        logger.warning(
            "Couldn't check the MM panel in #%s (give me Read Message History): %s",
            getattr(channel, "name", "req-mm"),
            exc,
        )
        return

    if panels and _panel_is_current(panels[0]):
        stale = panels[1:]
    else:
        try:
            await channel.send(embed=panel_embed(), view=MMRequestView())
        except discord.HTTPException as exc:
            logger.warning(
                "Couldn't post the MM panel in #%s: %s",
                getattr(channel, "name", "req-mm"),
                exc,
            )
            return
        logger.info("Posted the MM request panel in #%s", getattr(channel, "name", "req-mm"))
        stale = panels

    for old in stale:
        try:
            await old.delete()
        except discord.HTTPException:
            pass


async def ensure_mm_category(guild: discord.Guild) -> discord.CategoryChannel | None:
    """Get or create the private "MM Tickets" category (hidden from @everyone)."""
    ids = utils._load_channel_ids()
    saved = ids.get(MM_CATEGORY_KEY)
    category = None
    if isinstance(saved, int) or (isinstance(saved, str) and saved.isdigit()):
        found = guild.get_channel(int(saved))
        if isinstance(found, discord.CategoryChannel):
            category = found

    bot_member = guild.me
    if bot_member is None:
        return None
    if category is None:
        category = next(
            (c for c in guild.categories if c.name.lower() == MM_CATEGORY_NAME.lower()),
            None,
        )
    owner = await utils._get_owner(guild)
    overwrites = utils._private_overwrites(guild, bot_member, owner)

    if category is None:
        # Keep the private Kaplan category below all other categories: if it
        # exists, create MM Tickets just above it instead of underneath it.
        kaplan = next(
            (
                c
                for c in guild.categories
                if c.name.lower() == utils.PRIVATE_CATEGORY_NAME.lower()
            ),
            None,
        )
        create_kwargs: dict = {}
        if kaplan is not None:
            others = [c.position for c in guild.categories if c.id != kaplan.id]
            create_kwargs["position"] = (max(others) + 1) if others else 0
        try:
            category = await guild.create_category(
                MM_CATEGORY_NAME,
                overwrites=overwrites,
                reason="Private category for MM tickets",
                **create_kwargs,
            )
        except discord.HTTPException as exc:
            logger.warning("Could not create the %s category: %s", MM_CATEGORY_NAME, exc)
            return None
    elif owner is not None and not utils._overwrites_match(category.overwrites, overwrites):
        try:
            await category.edit(
                overwrites=overwrites,
                reason="Keep the MM Tickets category private to the owner and the bot",
            )
        except discord.HTTPException:
            logger.warning("Could not update the %s category permissions", MM_CATEGORY_NAME)

    ids[MM_CATEGORY_KEY] = category.id
    utils._save_channel_ids(ids)
    return category


async def ensure_mm_logs_channel(
    guild: discord.Guild,
) -> discord.TextChannel | None:
    """Get or create the private #mm-logs channel inside the private Kaplan category."""
    category = await utils.ensure_private_category(guild, sync=True)
    if category is None:
        return None
    return await utils.ensure_private_channel(
        guild, MM_LOGS_KEY, MM_LOGS_NAME, category=category
    )


def _ticket_overwrites(
    guild: discord.Guild,
    bot_member: discord.Member,
    owner: discord.Member | None,
    requester: discord.Member,
    other: discord.Member | None,
) -> dict:
    overwrites = dict(utils._private_overwrites(guild, bot_member, owner))
    member_overwrites = discord.PermissionOverwrite(**TICKET_ALLOW, **TICKET_DENY)
    overwrites[requester] = member_overwrites
    if other is not None and other != requester:
        overwrites[other] = discord.PermissionOverwrite(**TICKET_ALLOW, **TICKET_DENY)
    if owner is not None:
        overwrites[owner] = discord.PermissionOverwrite(**OWNER_ALLOW)
    return overwrites


def _ticket_channel_name(requester: discord.Member, other: discord.Member | None) -> str:
    raw = f"mm-{requester.name}"
    if other is not None:
        raw += f"-{other.name}"
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", raw.lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    if not cleaned:
        cleaned = f"mm-{requester.id}"
    return cleaned[:95]


def resolve_member(guild: discord.Guild, text: str) -> discord.Member | None:
    """Find a member from a mention, ID, username or display name."""
    value = (text or "").strip()
    if not value:
        return None
    match = _MENTION_RE.fullmatch(value)
    candidate_id = int(match.group(1)) if match else (int(value) if value.isdigit() else None)
    if candidate_id is not None:
        member = guild.get_member(candidate_id)
        if member is not None:
            return member

    needle = value.lstrip("@").strip().lower()
    if not needle:
        return None
    members = list(getattr(guild, "members", None) or [])
    names = {
        m: [
            str(n).lower()
            for n in (
                getattr(m, "name", None),
                getattr(m, "display_name", None),
                getattr(m, "global_name", None),
            )
            if n
        ]
        for m in members
    }
    for member, options in names.items():
        if needle in options:
            return member
    partial = [member for member, options in names.items() if any(needle in o for o in options)]
    return partial[0] if len(partial) == 1 else None


class MMRequestModal(discord.ui.Modal, title="Request a Middleman"):
    def __init__(self) -> None:
        super().__init__(timeout=600)
        self.other_input = discord.ui.TextInput(
            label="Other user's name",
            placeholder="Username, display name, @mention or user ID",
            style=discord.TextStyle.short,
            required=True,
            max_length=100,
            custom_id="mm_other_user",
        )
        self.trade_input = discord.ui.TextInput(
            label="What is the sale/trade?",
            placeholder="What are you buying, selling or trading?",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=1024,
            custom_id="mm_trade",
        )
        self.tip_input = discord.ui.TextInput(
            label="How much are you tipping?",
            placeholder="e.g. $5, 10% or 0",
            style=discord.TextStyle.short,
            required=True,
            max_length=100,
            custom_id="mm_tip",
        )
        self.add_item(self.other_input)
        self.add_item(self.trade_input)
        self.add_item(self.tip_input)
        self.inputs = [self.other_input, self.trade_input, self.tip_input]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        user = interaction.user
        if guild is None or not isinstance(user, discord.Member):
            await utils.deny(interaction, "This only works inside the server.")
            return
        if not utils.is_home_guild(guild):
            await utils.deny(interaction, "This bot is private and only works in its own server.")
            return

        other_name = self.other_input.value.strip()
        trade = self.trade_input.value.strip()
        tip = self.tip_input.value.strip()
        if not other_name or not trade or not tip:
            await utils.deny(
                interaction,
                "Please answer all three questions — press **Request MM** to try again.",
            )
            return

        existing, tickets = requester_open_ticket(guild, user.id)
        if existing is not None:
            await utils.deny(
                interaction,
                f"You already have an MM ticket open: {existing.mention}. "
                "You can only open one ticket at a time — wait for it to finish.",
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        other = resolve_member(guild, other_name)
        category = await ensure_mm_category(guild)
        if category is None:
            await interaction.followup.send(
                "Couldn't create the MM ticket — check that I have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        owner = await utils._get_owner(guild)
        overwrites = _ticket_overwrites(guild, guild.me, owner, user, other)
        channel_name = _ticket_channel_name(user, other)
        try:
            channel = await guild.create_text_channel(
                channel_name,
                category=category,
                overwrites=overwrites,
                reason=f"MM ticket requested by {user}",
            )
        except discord.HTTPException as exc:
            logger.warning("Could not create MM ticket channel: %s", exc)
            await interaction.followup.send(
                "Couldn't create your MM ticket — check that I have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        user_pings = [user.mention]
        pinged_ids = {user.id}
        if other is not None and other.id not in pinged_ids:
            user_pings.append(other.mention)
            pinged_ids.add(other.id)
        content = f"Hey {' & '.join(user_pings)}, welcome! Please be patient for a response."
        owner_ping = ""
        if owner is not None:
            owner_ping = owner.mention
        else:
            owner_id = config.opt_id("owner_id")
            if owner_id:
                owner_ping = f"<@{owner_id}>"
        if owner_ping and (owner.id if owner is not None else config.opt_id("owner_id")) not in pinged_ids:
            content += f" {owner_ping}"
        embed = discord.Embed(
            title=TICKET_TITLE,
            color=BRAND,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Requested by", value=f"{user.mention} ({user})", inline=False)
        if other is not None:
            other_value = f"{other.mention} ({other})"
        else:
            other_value = f"{other_name} — not found in the server"
        embed.add_field(name="Other user", value=other_value, inline=False)
        embed.add_field(name="Sale / Trade", value=utils.short(trade, 1024), inline=False)
        embed.add_field(name="Tip", value=utils.short(tip, 1024), inline=False)

        ticket_message = None
        try:
            ticket_message = await channel.send(content=content, embed=embed)
        except discord.HTTPException:
            logger.warning("Could not post the MM ticket panel in #%s", channel_name)

        info = {
            "requester_id": user.id,
            "requester_name": str(user),
            "other_id": other.id if other is not None else None,
            "other_name": str(other) if other is not None else other_name,
            "created_at": discord.utils.utcnow().isoformat(),
        }
        tickets[str(channel.id)] = info
        _save_tickets(tickets)
        _init_ticket_transcript(channel, info, ticket_message)

        note = ""
        if other is None:
            note = (
                " I couldn't find that other user in the server, so I noted the name — "
                "staff can add them."
            )
        await interaction.followup.send(
            f"Your MM ticket is ready: {channel.mention}{note}", ephemeral=True
        )


class MMRequestButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="Request MM",
            style=discord.ButtonStyle.primary,
            custom_id=REQUEST_BUTTON_ID,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await utils.deny(interaction, "This only works inside the server.")
            return
        if not utils.is_home_guild(guild):
            await utils.deny(interaction, "This bot is private and only works in its own server.")
            return
        await interaction.response.send_modal(MMRequestModal())


class MMRulesButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="Rules",
            style=discord.ButtonStyle.secondary,
            custom_id=RULES_BUTTON_ID,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await utils.deny(interaction, "This only works inside the server.")
            return
        if not utils.is_home_guild(guild):
            await utils.deny(interaction, "This bot is private and only works in its own server.")
            return
        # Ephemeral: only the person who clicked sees it, and it disappears
        # when they dismiss it — never sent as a DM.
        await interaction.response.send_message(embed=rules_embed(), ephemeral=True)


class MMRequestView(discord.ui.View):
    """Persistent view with the Request MM and Rules buttons on the service panel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.add_item(MMRequestButton())
        self.add_item(MMRulesButton())


class Middleman(commands.Cog):
    """Request-MM panel, ticket form and private MM ticket channels."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(MMRequestView())

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self.bot is None:
            return
        for guild in self.bot.guilds:
            if utils.is_home_guild(guild):
                await ensure_mm_panel(guild, self.bot)
                await ensure_mm_logs_channel(guild)
                await load_ticket_transcripts(guild)

    def _is_ticket_channel(self, channel_id: int) -> bool:
        if int(channel_id) in TRANSCRIPTS:
            return True
        return str(channel_id) in _load_tickets()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        guild = getattr(message, "guild", None)
        if guild is None or not utils.is_home_guild(guild):
            return
        channel = getattr(message, "channel", None)
        channel_id = getattr(channel, "id", None)
        if channel_id is None or not self._is_ticket_channel(int(channel_id)):
            return
        _record_ticket_message(int(channel_id), message)

    @commands.Cog.listener()
    async def on_message_edit(
        self, before: discord.Message, after: discord.Message
    ) -> None:
        guild = getattr(after, "guild", None)
        if guild is None or not utils.is_home_guild(guild):
            return
        channel = getattr(after, "channel", None)
        channel_id = getattr(channel, "id", None)
        if channel_id is None or not self._is_ticket_channel(int(channel_id)):
            return
        _record_ticket_message(int(channel_id), after)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        guild = getattr(channel, "guild", None)
        if guild is None or not utils.is_home_guild(guild):
            return
        if getattr(channel, "id", None) is None:
            return
        await close_ticket_channel(guild, channel)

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

    @app_commands.command(
        name="mmpanel", description="Post the MM request panel in the req-mm channel."
    )
    async def mmpanel(self, interaction: discord.Interaction) -> None:
        try:
            await interaction.channel.send(embed=panel_embed(), view=MMRequestView())
        except discord.Forbidden:
            await utils.deny(interaction, "I can't send messages in this channel.")
            return
        await interaction.response.send_message("MM request panel posted.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Middleman(bot))
