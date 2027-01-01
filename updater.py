"""Auto-update for the hosted bot.

The Wispbyte panel only runs `git pull` when the server starts, so code pushed
to GitHub would otherwise wait for a manual Restart. On hosted deployments
(no local config.json, running from a git checkout) this task checks GitHub
every couple of minutes, fast-forwards the checkout, installs requirements if
they changed, and restarts the bot in place. Local runs on your PC are never
touched.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys

from discord.ext import tasks

import config

logger = logging.getLogger("modbot.updater")

HERE = config.HERE
BRANCH = "main"
CHECK_SECONDS = 120
_GIT_TIMEOUT = 90
_PIP_TIMEOUT = 300

_restarting = False


def enabled() -> bool:
    """Only hosted checkouts (no config.json) on a git repo with git installed."""
    if not config.HOSTED:
        return False
    if not os.path.isdir(os.path.join(HERE, ".git")):
        return False
    return shutil.which("git") is not None


async def _run(cmd: list[str], *, timeout: int, cwd: str | None = None) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd or HERE,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "timed out"
    except asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, out.decode("utf-8", "replace").strip()


async def _git(*args: str) -> tuple[int, str]:
    return await _run(["git", *args], timeout=_GIT_TIMEOUT)


async def _install_requirements(text: str) -> bool:
    path = os.path.join(config.DATA_DIR, "requirements-next.txt")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    except OSError as exc:
        logger.error("Auto-update: could not save requirements: %s", exc)
        return False
    pip_args = [
        "install",
        "--disable-pip-version-check",
        "-U",
        "--prefix",
        os.path.join(HERE, ".local"),
        "-r",
        path,
    ]
    code, out = await _run(
        [sys.executable, "-m", "pip", *pip_args], timeout=_PIP_TIMEOUT
    )
    if code != 0:
        pip = shutil.which("pip")
        if pip:
            code, out = await _run([pip, *pip_args], timeout=_PIP_TIMEOUT)
    if code != 0:
        logger.error("Auto-update: pip install failed (%s): %s", code, out[-500:])
        return False
    return True


async def check_once() -> None:
    """Check GitHub once; update + restart if there is a newer commit."""
    global _restarting
    if _restarting:
        return

    code, out = await _git("fetch", "--quiet", "origin", BRANCH)
    if code != 0:
        logger.warning("Auto-update: git fetch failed (%s): %s", code, out[-300:])
        return

    code, ahead = await _git("rev-list", "--count", f"HEAD..origin/{BRANCH}")
    if code != 0 or not ahead.isdigit() or int(ahead) == 0:
        return

    logger.info("Auto-update: %s new commit(s) on GitHub — updating…", ahead)

    # Install new dependencies from the remote requirements.txt before pulling,
    # so a failed install leaves the old code running untouched.
    code, changed = await _git(
        "diff", "--name-only", f"HEAD..origin/{BRANCH}", "--", "requirements.txt"
    )
    if code == 0 and changed.strip():
        code, reqs = await _git("show", f"origin/{BRANCH}:requirements.txt")
        if code == 0 and reqs.strip():
            logger.info("Auto-update: requirements.txt changed — installing…")
            if not await _install_requirements(reqs):
                return

    code, out = await _git("pull", "--quiet", "--ff-only", "origin", BRANCH)
    if code != 0:
        logger.error("Auto-update: git pull failed (%s): %s", code, out[-300:])
        return

    _, new_head = await _git("rev-parse", "--short", "HEAD")
    logger.info("Auto-update: updated to %s — restarting…", new_head or "new commit")
    _restarting = True
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, *sys.argv])
    except OSError as exc:
        logger.error("Auto-update: could not restart (%s); restart the server manually.", exc)
        _restarting = False


@tasks.loop(seconds=CHECK_SECONDS)
async def check_for_updates() -> None:
    try:
        await check_once()
    except Exception:
        logger.exception("Auto-update check failed")


def start() -> bool:
    """Start the background check loop if this is an auto-updating deployment."""
    if not enabled():
        return False
    if not check_for_updates.is_running():
        check_for_updates.start()
        logger.info(
            "Auto-update: watching GitHub (%s) every %ds.", BRANCH, CHECK_SECONDS
        )
    return True
