#!/usr/bin/env bash
# One-time setup for the Market bot on a fresh Debian 12 VM (Google Cloud e2-micro).
# Run as root from inside the cloned repo:  sudo bash bootstrap.sh
# Safe to re-run: it updates the code and restarts the services.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/itzkaplan12-jpg/mod-bot.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="/opt/modbot"
APP_USER="modbot"
ENV_FILE="/etc/modbot.env"
UPDATE_BIN="/usr/local/bin/modbot-update"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this with sudo:  sudo bash bootstrap.sh" >&2
  exit 1
fi

echo "==> Installing packages (git, python3, venv)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git python3 python3-venv python3-pip ca-certificates curl >/dev/null

echo "==> Creating service user..."
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi

echo "==> Fetching bot code..."
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
  git -C "$APP_DIR" reset --hard --quiet "origin/$BRANCH"
else
  mkdir -p "$APP_DIR"
  git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

echo "==> Writing server config (no token inside; the token lives in $ENV_FILE)..."
install -m 644 -o "$APP_USER" -g "$APP_USER" "$APP_DIR/deploy/server-config.json" "$APP_DIR/config.json"

echo "==> Installing Python dependencies..."
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP_DIR/requirements.txt"

if [ -f "$ENV_FILE" ] && grep -q '^DISCORD_TOKEN=' "$ENV_FILE"; then
  echo "==> Keeping the existing bot token in $ENV_FILE."
else
  echo
  read -rsp "Paste the bot token (input is hidden): " BOT_TOKEN
  echo
  BOT_TOKEN="$(printf '%s' "$BOT_TOKEN" | tr -d '[:space:]')"
  if [ -z "$BOT_TOKEN" ]; then
    echo "No token entered - aborting." >&2
    exit 1
  fi
  umask 077
  printf 'DISCORD_TOKEN=%s\n' "$BOT_TOKEN" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
fi

echo "==> Fixing file ownership..."
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

echo "==> Installing auto-update script and systemd services..."
install -m 755 "$APP_DIR/deploy/update.sh" "$UPDATE_BIN"
install -m 644 "$APP_DIR/deploy/systemd/modbot.service" /etc/systemd/system/modbot.service
install -m 644 "$APP_DIR/deploy/systemd/modbot-update.service" /etc/systemd/system/modbot-update.service
install -m 644 "$APP_DIR/deploy/systemd/modbot-update.timer" /etc/systemd/system/modbot-update.timer

systemctl daemon-reload
systemctl enable --now modbot.service
systemctl enable --now modbot-update.timer

echo
echo "==> Done! Waiting a few seconds for the bot to log in..."
sleep 6
systemctl --no-pager --full status modbot.service | sed -n '1,14p' || true
echo
echo "Live logs:  journalctl -u modbot -f"
echo "Update log: journalctl -u modbot-update -n 20 --no-pager"
echo "The VM checks GitHub every minute and restarts the bot when new code is pushed."
