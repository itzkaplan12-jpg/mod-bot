"""Middleman (MM) requests: request panel, modal form and private MM ticket channels."""

from __future__ import annotations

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
TICKETS_PATH = os.path.join(config.DATA_DIR, "mm_tickets.json")
PANEL_TITLE = "Middleman Requests"
PANEL_TEXT = (
    "All MMs are completely free of charge and tips are appreciated.\n\n"
    "Press **Request MM** below to open a ticket."
)
TICKET_TITLE = "MM Ticket"
REQUEST_BUTTON_ID = "mm:request"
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

_MENTION_RE = re.compile(r"<@!?(\d+)>")


def panel_embed() -> discord.Embed:
    return discord.Embed(title=PANEL_TITLE, description=PANEL_TEXT, color=BRAND)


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


def _ticket_overwrites(
    guild: discord.Guild,
    bot_member: discord.Member,
    owner: discord.Member | None,
    requester: discord.Member,
    other: discord.Member | None,
) -> dict:
    overwrites = dict(utils._private_overwrites(guild, bot_member, owner))
    allow = discord.PermissionOverwrite(**TICKET_ALLOW)
    overwrites[requester] = allow
    if other is not None and other != requester:
        overwrites[other] = allow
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

        try:
            await channel.send(content=content, embed=embed)
        except discord.HTTPException:
            logger.warning("Could not post the MM ticket panel in #%s", channel_name)

        tickets[str(channel.id)] = {
            "requester_id": user.id,
            "other_id": other.id if other is not None else None,
            "created_at": discord.utils.utcnow().isoformat(),
        }
        _save_tickets(tickets)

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


class MMRequestView(discord.ui.View):
    """Persistent view with the Request MM button on the request panel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.add_item(MMRequestButton())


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
