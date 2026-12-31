#!/usr/bin/env bash
# Installed on the server as /usr/local/bin/modbot-update and run every minute
# by modbot-update.timer. Pulls new commits from GitHub; if anything changed,
# refreshes the config, installs dependencies when needed, and restarts the bot.
set -euo pipefail

APP_DIR="/opt/modbot"
APP_USER="modbot"
BRANCH="main"
export GIT_TERMINAL_PROMPT=0

cd "$APP_DIR"
OLD="$(git rev-parse HEAD)"

if ! timeout 60 git fetch --quiet origin "$BRANCH"; then
  logger -t modbot-update "git fetch failed - will retry next minute"
  exit 0
fi

NEW="$(git rev-parse "origin/$BRANCH")"
if [ "$OLD" = "$NEW" ]; then
  exit 0
fi

logger -t modbot-update "new commit ${NEW:0:7} - updating and restarting the bot"
git reset --hard --quiet "$NEW"

# Refresh the non-secret server config (the token always comes from /etc/modbot.env).
install -m 644 -o "$APP_USER" -g "$APP_USER" deploy/server-config.json config.json
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

if ! git diff --quiet "$OLD" "$NEW" -- requirements.txt; then
  logger -t modbot-update "requirements.txt changed - installing dependencies"
  runuser -u "$APP_USER" -- "$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP_DIR/requirements.txt"
fi

# Keep the updater itself current if deploy/update.sh changed.
if ! git diff --quiet "$OLD" "$NEW" -- deploy/update.sh; then
  cp -f deploy/update.sh /usr/local/bin/modbot-update.new
  chmod 755 /usr/local/bin/modbot-update.new
  mv -f /usr/local/bin/modbot-update.new /usr/local/bin/modbot-update
fi

systemctl restart modbot.service
logger -t modbot-update "updated to ${NEW:0:7} and restarted modbot"
