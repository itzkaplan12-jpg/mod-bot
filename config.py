"""Loads config.json once; every cog reads settings through here."""

from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
# Hosted deployments (Wispbyte, etc.) don't have config.json in the repo; they
# use the committed non-secret settings and get the token from DISCORD_TOKEN.
SERVER_CONFIG_PATH = os.path.join(HERE, "deploy", "server-config.json")
DATA_DIR = os.path.join(HERE, "data")
# True when there is no local config.json (i.e. running on a host panel).
HOSTED = not os.path.isfile(CONFIG_PATH)

DEFAULTS: dict = {
    "token": "",
    "owner_id": "",
    "guild_id": "",
    "mod_role_id": "",
    "log_channel_id": "",
    "automod": {
        "enabled": True,
        "banned_words": [],
        "block_invites": True,
        "mass_mention_limit": 6,
        "spam": {
            "enabled": True,
            "messages": 6,
            "seconds": 5,
            "timeout_seconds": 60,
        },
    },
    "welcome": {
        "enabled": False,
        "channel_id": "",
        "message": "Welcome {user} to **{server}**! You're member #{count}.",
    },
    "verification": {
        "enabled": True,
        "channel_id": "",
        "unverified_role_id": "",
        "verified_role_id": "",
    },
}


def _load_dotenv(path: str) -> None:
    """Load KEY=VALUE lines from a .env file into os.environ.

    Host panels (like Wispbyte's Environment tab) store secrets in `.env`
    rather than injecting them as real environment variables.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _merge(base: dict, override: dict) -> dict:
    """Recursively fill in defaults without dropping user values."""
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config() -> dict:
    path = CONFIG_PATH if os.path.isfile(CONFIG_PATH) else SERVER_CONFIG_PATH
    if not os.path.isfile(path):
        raise SystemExit(
            "config.json is missing. Copy config.example.json to config.json and fill it in."
        )
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"config.json could not be read: {exc}")
    if not isinstance(raw, dict):
        raise SystemExit("config.json must be a JSON object.")
    return _merge(DEFAULTS, raw)


_load_dotenv(os.path.join(HERE, ".env"))
CONFIG = load_config()
os.makedirs(DATA_DIR, exist_ok=True)


def token() -> str:
    # Hosted deployments keep the token in the DISCORD_TOKEN environment
    # variable; running on your PC uses the token in config.json.
    raw = str(
        os.environ.get("DISCORD_TOKEN")
        or os.environ.get("BOT_TOKEN")
        or CONFIG.get("token")
        or ""
    ).strip()
    if not raw or "PASTE" in raw.upper():
        raise SystemExit(
            'No bot token. Set the DISCORD_TOKEN environment variable or paste '
            'your bot token into "token" in config.json.'
        )
    return raw


def opt_id(*path: str) -> int | None:
    """Read a numeric ID from config at the given nested keys. Empty -> None."""
    node: object = CONFIG
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    raw = str(node or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(
            f"config.json: {'.'.join(path)} must be a numeric ID, got {raw!r}"
        )
