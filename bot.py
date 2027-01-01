"""Moderation + utility Discord bot.

    python bot.py

Everything is configured in config.json next to this file.
"""

from __future__ import annotations

import logging
import os
import sys

import discord
from discord import app_commands
from discord.ext import commands

import appeals
import config
import updater
import utils

LOG_PATH = os.path.join(config.DATA_DIR, "bot.log")
COGS = ("verification", "moderation", "automod", "welcome", "utility", "mm")

logger = logging.getLogger("modbot")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
        ],
    )
    logging.getLogger("discord.http").setLevel(logging.WARNING)


class ModBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
            owner_id=config.opt_id("owner_id"),
            allowed_mentions=discord.AllowedMentions(
                everyone=False, roles=False, users=True
            ),
        )

    async def setup_hook(self) -> None:
        for name in COGS:
            await self.load_extension(f"cogs.{name}")
        logger.info("Loaded cogs: %s", ", ".join(COGS))
        appeals.register_persistent_views(self)

        guild_id = config.opt_id("guild_id")
        if guild_id:
            guild = discord.Object(id=guild_id)
            self.tree.copy_global_to(guild=guild)
            # Guild commands replace global ones; leaving global copies registered
            # makes Discord show some commands twice. Push an empty global list
            # to delete any global copies, then sync the guild set.
            self.tree.clear_commands(guild=None)
            await self.tree.sync()
            synced = await self.tree.sync(guild=guild)
            logger.info(
                "Synced %d slash commands to guild %s (instant).", len(synced), guild_id
            )
        else:
            synced = await self.tree.sync()
            logger.info(
                "Synced %d slash commands globally. Discord can take up to an hour "
                'to show them; set "guild_id" in config.json and restart for '
                "instant commands.",
                len(synced),
            )

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (%s)", self.user, self.user.id)
        for guild in self.guilds:
            logger.info(
                "  Server: %s (id %s, %d members)",
                guild.name,
                guild.id,
                guild.member_count or 0,
            )
        if not config.opt_id("guild_id"):
            logger.info(
                'Tip: paste your server id into "guild_id" in config.json so '
                "commands sync instantly."
            )
        guild = self.get_guild(config.opt_id("guild_id") or 0)
        if guild is not None:
            await appeals.ensure_channels(guild)
            await utils.ensure_bot_branding(guild)
        else:
            logger.warning(
                "I'm not in the server set as guild_id (%s) — check that I was invited there.",
                config.opt_id("guild_id"),
            )
        try:
            app_info = await self.application_info()
            if app_info.bot_public:
                logger.warning(
                    "This bot is still public — turn OFF 'Public Bot' in the Discord "
                    "Developer Portal (your app → Bot) so only you can add it to servers."
                )
        except discord.HTTPException:
            pass
        updater.start()


bot = ModBot()


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
) -> None:
    if isinstance(error, app_commands.CheckFailure):
        if interaction.response.is_done():
            return  # The check already explained itself.
        await utils.deny(interaction, "You can't use this command here.")
        return

    original = getattr(error, "original", error)
    if isinstance(original, discord.Forbidden):
        msg = "Discord refused that — I'm missing a permission or my role sits too low."
    elif isinstance(original, discord.HTTPException):
        msg = f"Discord returned an error ({original.status}). Try again in a moment."
    else:
        name = getattr(interaction.command, "qualified_name", "?")
        logger.error("Command /%s failed", name, exc_info=original)
        msg = "Something went wrong — details are in `data/bot.log`."
    try:
        await utils.deny(interaction, msg)
    except discord.HTTPException:
        pass


def main() -> None:
    setup_logging()
    try:
        bot.run(config.token(), log_handler=None)
    except discord.LoginFailure:
        logger.error(
            "Discord rejected the bot token. Reset it in the Developer Portal "
            "and update the token (config.json locally, /etc/modbot.env on the server)."
        )
    except discord.PrivilegedIntentsRequired:
        logger.error(
            "Enable Message Content Intent and Server Members Intent in the "
            "Developer Portal → Bot."
        )
    except discord.ConnectionClosed as exc:
        logger.error("Connection to Discord closed: %s", exc)


if __name__ == "__main__":
    main()
