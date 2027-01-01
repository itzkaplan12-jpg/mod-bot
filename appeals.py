"""Ban appeals: DM with an Appeal button, popup form, private #appeals review."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading

import discord

import config
import utils

logger = logging.getLogger("modbot.appeals")

APPEALS_PATH = os.path.join(config.DATA_DIR, "appeals.json")

MIN_ANSWER = 10
MODAL_TITLE = "Ban Appeal"
# (custom_id, label, placeholder) — Discord caps labels at 45 and placeholders at 100 chars.
QUESTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "appeal_q1",
        "Why should we unban you?",
        "Explain why you believe this ban was a mistake or what you will do differently if unbanned.",
    ),
    (
        "appeal_q2",
        "Rule acknowledgment",
        "From now on will you follow all rules in Kaplan's Market? What rule will you be more careful about?",
    ),
    (
        "appeal_q3",
        "Final-chance warning",
        "Do you understand that if you are banned once more, there will be no chance to appeal?",
    ),
)

APPEAL_PARAGRAPH = (
    "If you believe this was a mistake or would like a second chance, you can submit a ban "
    "appeal using the button below. Please answer honestly—appeals that are rushed or dishonest "
    "will be automatically denied."
)
PERMANENT_PARAGRAPH = (
    "Because you were already unbanned via an appeal once before, this ban is permanent and "
    "final. There are no more appeals."
)


# ---------------------------------------------------------------- storage


class AppealStore:
    """Ban appeals persisted to data/appeals.json."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.next_id = 1
        self.appeals: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.next_id = int(data.get("next_id", 1))
            self.appeals = list(data.get("appeals", []))
        except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError):
            try:
                os.replace(self.path, self.path + ".broken")
            except OSError:
                pass

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"next_id": self.next_id, "appeals": self.appeals}, fh, indent=2)
        os.replace(tmp, self.path)

    def add(
        self,
        user_id: int,
        username: str,
        ban_reason: str,
        answers: dict[str, str],
        avatar_url: str = "",
        ban_case_id: int | None = None,
    ) -> dict:
        with self._lock:
            appeal = {
                "id": self.next_id,
                "user_id": int(user_id),
                "username": username,
                "avatar_url": avatar_url,
                "ban_case_id": ban_case_id,
                "ban_reason": ban_reason,
                "answers": dict(answers),
                "status": "pending",
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                "reviewed_by_id": None,
                "reviewed_by": None,
                "reviewed_at": None,
            }
            self.next_id += 1
            self.appeals.append(appeal)
            self._save()
            return appeal

    def get(self, appeal_id: int) -> dict | None:
        return next((a for a in self.appeals if a["id"] == appeal_id), None)

    def remove(self, appeal_id: int) -> dict | None:
        with self._lock:
            for i, appeal in enumerate(self.appeals):
                if appeal["id"] == appeal_id:
                    removed = self.appeals.pop(i)
                    self._save()
                    return removed
            return None

    def for_user(self, user_id: int) -> list[dict]:
        return [a for a in self.appeals if a["user_id"] == int(user_id)]

    def pending_for(self, user_id: int) -> dict | None:
        return next((a for a in self.for_user(user_id) if a.get("status") == "pending"), None)

    def ever_accepted(self, user_id: int) -> bool:
        return any(a.get("status") == "accepted" for a in self.for_user(user_id))

    def existing_for(self, user_id: int, ban_case_id: int | None) -> dict | None:
        """Any appeal already using the user's one chance for this ban.

        One appeal per ban: a pending appeal blocks a second one, and once a
        ban has been appealed (accepted or denied) that same ban can't be
        appealed again. A brand new ban gets a new case ID, so it starts fresh
        (unless the user already won an appeal before — handled separately).
        """
        pending = self.pending_for(user_id)
        if pending is not None:
            return pending
        if ban_case_id is None:
            return None
        return next(
            (a for a in self.for_user(user_id) if a.get("ban_case_id") == ban_case_id),
            None,
        )

    def set_status(
        self, appeal_id: int, status: str, reviewer_id: int, reviewer_name: str
    ) -> dict | None:
        with self._lock:
            appeal = self.get(appeal_id)
            if appeal is None:
                return None
            appeal["status"] = status
            appeal["reviewed_by_id"] = int(reviewer_id)
            appeal["reviewed_by"] = reviewer_name
            appeal["reviewed_at"] = dt.datetime.now(dt.timezone.utc).isoformat(
                timespec="seconds"
            )
            self._save()
            return appeal


APPEALS = AppealStore(APPEALS_PATH)


# ---------------------------------------------------------------- embeds


def _clip(text: str, limit: int) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def ban_dm_embed(guild_name: str, reason: str) -> discord.Embed:
    """DM sent to a banned member (with an Appeal button below it)."""
    return discord.Embed(
        title=f"You were banned from {guild_name}",
        description=(
            f"**Reason:** {utils.short(reason, 500) or 'No reason given'}\n\n{APPEAL_PARAGRAPH}"
        ),
        color=utils.BRAND,
    )


def permanent_ban_embed(guild_name: str, reason: str) -> discord.Embed:
    """DM for someone who already won an appeal once — no button, final."""
    return discord.Embed(
        title=f"You were banned from {guild_name}",
        description=(
            f"**Reason:** {utils.short(reason, 500) or 'No reason given'}\n\n"
            f"{PERMANENT_PARAGRAPH}"
        ),
        color=utils.BRAND,
    )


def review_embed(appeal: dict) -> discord.Embed:
    """Embed posted in the private #appeals channel."""
    embed = discord.Embed(
        title=MODAL_TITLE,
        color=utils.BRAND,
        timestamp=dt.datetime.fromisoformat(appeal["created_at"]),
    )
    embed.description = (
        f"**User:** <@{appeal['user_id']}> · {appeal['username']}\n"
        f"**ID:** `{appeal['user_id']}`\n"
        f"**Ban reason:** {utils.short(appeal['ban_reason'], 500) or 'No reason given'}"
    )
    if appeal.get("avatar_url"):
        embed.set_thumbnail(url=appeal["avatar_url"])
    for custom_id, label, _ in QUESTIONS:
        answer = _clip(appeal.get("answers", {}).get(custom_id, ""), 1024) or "—"
        embed.add_field(name=label, value=answer, inline=False)
    if appeal.get("status") in ("accepted", "denied"):
        verdict = "✅ Accepted" if appeal["status"] == "accepted" else "❌ Denied"
        reviewed_at = dt.datetime.fromisoformat(appeal["reviewed_at"])
        embed.add_field(
            name="Decision",
            value=(
                f"{verdict} by <@{appeal['reviewed_by_id']}> · "
                f"<t:{int(reviewed_at.timestamp())}:f>"
            ),
            inline=False,
        )
    embed.set_footer(text=MODAL_TITLE)
    return embed


# ---------------------------------------------------------------- sending


async def send_ban_dm(
    target: discord.abc.Messageable,
    guild: discord.Guild,
    reason: str,
    *,
    permanent: bool,
) -> bool:
    """DM the banned member. Returns False when their DMs can't be reached."""
    if permanent:
        embed: discord.Embed = permanent_ban_embed(guild.name, reason)
        view: discord.ui.View | None = None
    else:
        embed = ban_dm_embed(guild.name, reason)
        view = AppealStartView()
    try:
        await target.send(embed=embed, view=view)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


async def note_dm_failed(guild: discord.Guild, user_id: int, username: str) -> None:
    """Tell the owner in #appeals that a banned member couldn't be DM'd."""
    category = await utils.ensure_private_category(guild)
    channel = await utils.ensure_private_channel(
        guild, "appeals", "appeals", category=category
    )
    if channel is None:
        return
    embed = discord.Embed(
        title="Ban message not delivered",
        description=(
            f"Couldn't DM <@{user_id}> ({username}) — their DMs are closed, so they "
            "didn't get the ban message or an Appeal button."
        ),
        color=utils.BRAND,
        timestamp=discord.utils.utcnow(),
    )
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass


INVITE_MAX_AGE = 24 * 60 * 60  # 24 hours
INVITE_MAX_USES = 1  # single-use, so the link can't be shared/reused


async def create_rejoin_invite(guild: discord.Guild) -> discord.Invite | None:
    """Fresh single-use 24h invite for an accepted appeal.

    Prefers the verify channel, then the system channel, then the first channel
    that both the rejoining member (Unverified, or @everyone) and the bot can
    see. Needs the bot's **Create Invite** permission; returns None if it can't.
    """
    me = guild.me
    if me is None:
        return None
    # The person rejoins as Unverified (when verification is on), so the invite
    # should land on a channel that role can see.
    verification_on = bool(config.CONFIG.get("verification", {}).get("enabled", True))
    unverified_id = (
        config.opt_id("verification", "unverified_role_id") if verification_on else None
    )
    unverified = guild.get_role(unverified_id) if unverified_id else None
    rejoining_role = unverified or guild.default_role

    candidates: list[discord.TextChannel] = []
    # Prefer the verify channel: a rejoin invite lands on a channel the new
    # member (who starts as Unverified again) can actually see.
    verify_id = config.opt_id("verification", "channel_id")
    verify_channel = guild.get_channel(verify_id) if verify_id else None
    if isinstance(verify_channel, discord.TextChannel):
        candidates.append(verify_channel)
    system = guild.system_channel
    if isinstance(system, discord.TextChannel):
        candidates.append(system)
    candidates.extend(sorted(guild.text_channels, key=lambda c: c.position))
    seen: set[int] = set()
    for channel in candidates:
        if channel.id in seen:
            continue
        seen.add(channel.id)
        perms = channel.permissions_for(me)
        if not perms.create_instant_invite or not perms.view_channel:
            continue
        if not channel.permissions_for(rejoining_role).view_channel:
            continue  # private/staff channel — not a useful place to send them
        try:
            return await channel.create_invite(
                max_age=INVITE_MAX_AGE,
                max_uses=INVITE_MAX_USES,
                unique=True,
                reason="Ban appeal accepted — rejoin link",
            )
        except discord.HTTPException:
            continue
    return None


# ---------------------------------------------------------------- UI


def _latest_ban(user_id: int) -> dict | None:
    """The user's most recent /ban case, if there is one."""
    bans = utils.STORE.for_user(user_id, "ban")
    return bans[-1] if bans else None


def _already_appealed_text(existing: dict) -> str:
    if existing.get("status") == "pending":
        return "You already have an appeal pending — please wait for staff to review it."
    if existing.get("status") == "accepted":
        return "You've already been unbanned through an appeal once before — there are no more appeals."
    return "You already appealed this ban and it was denied — there are no more appeals for it."


async def _disable_appeal_button(message: discord.Message | None) -> None:
    """Swap the Appeal button on a ban DM for the greyed-out version."""
    if message is None:
        return
    try:
        await message.edit(view=disabled_appeal_view())
    except discord.HTTPException:
        pass


class AppealStartButton(discord.ui.Button):
    def __init__(self, label: str = "Appeal", dm_message_id: int | None = None) -> None:
        super().__init__(label=label, style=discord.ButtonStyle.primary, custom_id="appeal:start")
        self.dm_message_id = dm_message_id

    def _ban_dm_id(self, interaction: discord.Interaction) -> int | None:
        if self.dm_message_id is not None:
            return self.dm_message_id
        message = getattr(interaction, "message", None)
        if message is not None and getattr(message, "guild", None) is None:
            return message.id
        return None

    async def callback(self, interaction: discord.Interaction) -> None:
        user_id = interaction.user.id
        message = getattr(interaction, "message", None)
        if APPEALS.ever_accepted(user_id):
            await interaction.response.send_message(
                "You've already been unbanned through an appeal once before — there are no more appeals."
            )
            await _disable_appeal_button(message)
            return
        ban = _latest_ban(user_id)
        existing = APPEALS.existing_for(user_id, ban["id"] if ban else None)
        if existing is not None:
            await interaction.response.send_message(_already_appealed_text(existing))
            await _disable_appeal_button(message)
            return
        await interaction.response.send_modal(
            BanAppealModal(dm_message_id=self._ban_dm_id(interaction))
        )


class AppealStartView(discord.ui.View):
    """Persistent view with the blurple Appeal button in ban DMs."""

    def __init__(self, label: str = "Appeal", dm_message_id: int | None = None) -> None:
        super().__init__(timeout=None)
        self.add_item(AppealStartButton(label, dm_message_id=dm_message_id))


def disabled_appeal_view() -> discord.ui.View:
    """The ban DM's button after the member submitted their appeal."""
    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Button(
            label="Appeal submitted",
            style=discord.ButtonStyle.secondary,
            custom_id="appeal:start",
            disabled=True,
        )
    )
    return view


class BanAppealModal(discord.ui.Modal, title=MODAL_TITLE):
    def __init__(self, dm_message_id: int | None = None) -> None:
        super().__init__(timeout=600)
        self.dm_message_id = dm_message_id
        self.inputs: list[discord.ui.TextInput] = []
        for custom_id, label, placeholder in QUESTIONS:
            item = discord.ui.TextInput(
                label=label,
                placeholder=placeholder,
                style=discord.TextStyle.paragraph,
                required=True,
                min_length=MIN_ANSWER,
                custom_id=custom_id,
            )
            self.inputs.append(item)
            self.add_item(item)

    async def _disable_original_dm(self, interaction: discord.Interaction) -> None:
        if self.dm_message_id is None:
            return
        message = getattr(interaction, "message", None)
        if message is not None and getattr(message, "id", None) == self.dm_message_id:
            await _disable_appeal_button(message)
            return
        channel = getattr(interaction, "channel", None)
        if channel is None or not hasattr(channel, "fetch_message"):
            return
        try:
            original = await channel.fetch_message(self.dm_message_id)
        except discord.HTTPException:
            return
        await _disable_appeal_button(original)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        values = [item.value.strip() for item in self.inputs]
        too_short = [
            label
            for (_, label, _), value in zip(QUESTIONS, values)
            if len(value) < MIN_ANSWER
        ]
        if too_short:
            listed = ", ".join(f"**{label}**" for label in too_short)
            await interaction.response.send_message(
                f"Please use at least {MIN_ANSWER} characters for: {listed}. "
                "Click below to fill the form again.",
                view=AppealStartView(label="Try again", dm_message_id=self.dm_message_id),
            )
            return

        user_id = interaction.user.id
        if APPEALS.ever_accepted(user_id):
            await interaction.response.send_message(
                "You've already been unbanned through an appeal once before — there are no more appeals."
            )
            await self._disable_original_dm(interaction)
            return
        latest_ban = _latest_ban(user_id)
        ban_case_id = latest_ban["id"] if latest_ban else None
        existing = APPEALS.existing_for(user_id, ban_case_id)
        if existing is not None:
            await interaction.response.send_message(_already_appealed_text(existing))
            await self._disable_original_dm(interaction)
            return

        client = interaction.client
        guild = client.get_guild(config.opt_id("guild_id") or 0)
        if guild is None:
            guild = client.guilds[0] if client.guilds else None
        if guild is not None:
            category = await utils.ensure_private_category(guild)
            channel = await utils.ensure_private_channel(
                guild, "appeals", "appeals", category=category
            )
        else:
            channel = None
        if channel is None:
            logger.error("Appeals channel is unavailable; cannot accept appeal")
            await interaction.response.send_message(
                "Your appeal couldn't be submitted right now — please try again later."
            )
            return

        ban_reason = latest_ban["reason"] if latest_ban else "No reason given"
        answers = {custom_id: value for (custom_id, _, _), value in zip(QUESTIONS, values)}
        appeal = APPEALS.add(
            user_id,
            str(interaction.user),
            ban_reason,
            answers,
            avatar_url=interaction.user.display_avatar.url,
            ban_case_id=ban_case_id,
        )
        view = ReviewView(appeal["id"])
        try:
            await channel.send(embed=review_embed(appeal), view=view)
        except discord.HTTPException:
            logger.exception("Could not post appeal to #appeals")
            APPEALS.remove(appeal["id"])
            await interaction.response.send_message(
                "Your appeal couldn't be submitted right now — please try again later."
            )
            return
        client.add_view(view)

        await interaction.response.send_message(
            "Your ban appeal has been submitted — staff will review it soon."
        )
        await self._disable_original_dm(interaction)


class ReviewButton(discord.ui.Button):
    def __init__(
        self,
        label: str,
        style: discord.ButtonStyle,
        custom_id: str,
        action: str,
        appeal_id: int,
        *,
        disabled: bool = False,
    ) -> None:
        super().__init__(label=label, style=style, custom_id=custom_id, disabled=disabled)
        self.action = action
        self.appeal_id = appeal_id

    async def callback(self, interaction: discord.Interaction) -> None:
        await _review(interaction, self.appeal_id, accept=self.action == "accept")


class ReviewView(discord.ui.View):
    """Accept (green) / Deny (red) buttons on each appeal in #appeals."""

    def __init__(self, appeal_id: int, status: str = "pending") -> None:
        super().__init__(timeout=None)
        decided = status != "pending"
        accept_label = "Accepted" if status == "accepted" else "Accept"
        deny_label = "Denied" if status == "denied" else "Deny"
        self.add_item(
            ReviewButton(
                accept_label,
                discord.ButtonStyle.success,
                f"appeal:accept:{appeal_id}",
                "accept",
                appeal_id,
                disabled=decided,
            )
        )
        self.add_item(
            ReviewButton(
                deny_label,
                discord.ButtonStyle.danger,
                f"appeal:deny:{appeal_id}",
                "deny",
                appeal_id,
                disabled=decided,
            )
        )


async def _review(interaction: discord.Interaction, appeal_id: int, *, accept: bool) -> None:
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        await utils.deny(interaction, "This only works inside the server.")
        return
    if not utils.is_home_guild(guild):
        await utils.deny(interaction, "This bot is private and only works in its own server.")
        return
    if not utils.has_access(member):
        await utils.deny_no_access(interaction)
        return

    appeal = APPEALS.get(appeal_id)
    if appeal is None:
        await utils.deny(interaction, "This appeal no longer exists.")
        return
    if appeal.get("status") != "pending":
        await utils.deny(interaction, f"This appeal was already {appeal.get('status')}.")
        return

    notes: list[str] = []
    invite: discord.Invite | None = None
    if accept:
        try:
            await guild.unban(
                discord.Object(id=appeal["user_id"]),
                reason=f"Ban appeal accepted by {member}",
            )
        except discord.NotFound:
            notes.append("They had already been unbanned.")
        except discord.Forbidden:
            await utils.deny(
                interaction,
                "Discord refused the unban — check my **Ban Members** permission and role position.",
            )
            return
        invite = await create_rejoin_invite(guild)
        if invite is None:
            notes.append(
                "Unbanned them, but couldn't create a rejoin invite — give me the "
                "**Create Invite** permission on a public channel (or send them an invite yourself)."
            )

    updated = APPEALS.set_status(
        appeal_id, "accepted" if accept else "denied", member.id, str(member)
    )
    if updated is None:
        await utils.deny(interaction, "This appeal no longer exists.")
        return

    await interaction.response.edit_message(
        embed=review_embed(updated), view=ReviewView(appeal_id, updated["status"])
    )

    # Keep the private history complete: every appeal decision gets an entry.
    case = utils.STORE.add(
        "unban" if accept else "appeal_denied",
        appeal["user_id"],
        appeal["username"],
        member.id,
        str(member),
        "Ban appeal accepted" if accept else "Ban appeal denied",
    )
    await utils.send_log(guild, utils.case_embed(case, utils.GOOD if accept else utils.BAD))

    # Tell the member what was decided.
    user = interaction.client.get_user(appeal["user_id"])
    if user is None:
        try:
            user = await interaction.client.fetch_user(appeal["user_id"])
        except discord.HTTPException:
            user = None
    if accept:
        text = f"Your ban appeal was accepted. You have been unbanned from {guild.name}."
        if invite is not None:
            text += f"\nRejoin here: {invite.url}"
    else:
        text = "Your ban appeal was denied."
    delivered = False
    if user is not None:
        try:
            await user.send(text)
            delivered = True
        except (discord.Forbidden, discord.HTTPException):
            pass
    if not delivered:
        note = "Couldn't DM them — their DMs are closed."
        if invite is not None:
            note += f" Their unused rejoin invite: {invite.url}"
        notes.append(note)

    if notes:
        try:
            await interaction.followup.send(" ".join(notes), ephemeral=True)
        except discord.HTTPException:
            pass


# ---------------------------------------------------------------- startup


def register_persistent_views(bot: discord.Client) -> None:
    """Re-attach the Appeal button and pending review buttons after a restart."""
    bot.add_view(AppealStartView())
    for appeal in APPEALS.appeals:
        if appeal.get("status") == "pending":
            bot.add_view(ReviewView(appeal["id"]))


async def ensure_channels(guild: discord.Guild) -> None:
    """Make sure the private Kaplan category and its #appeals / #mod-history exist."""
    category = await utils.ensure_private_category(guild, sync=True)
    await utils.ensure_private_channel(guild, "appeals", "appeals", category=category)
    await utils.ensure_private_channel(
        guild, "mod-history", "mod-history", category=category
    )
