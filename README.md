# Kaplan (Market mod bot)

Private slash-command moderation + utility bot for **Kaplan's Market**, built with Python and discord.py.

## Private bot

Only the server owner can add this bot. It ignores every server except the one set as `guild_id` (commands, AutoMod, verification, welcome, buttons), and the old `/invite` command has been removed.

If you ever need to invite it again, use this link (owner only once **Public Bot** is off):

https://discord.com/oauth2/authorize?client_id=1587991604474413140&scope=bot+applications.commands&permissions=1099847265303

That asks for: View Channels, Send Messages, Embed Links, Read Message History,
Ban Members, Kick Members, Timeout Members, Manage Messages, Manage Roles,
Manage Channels, Create Invite, Change Nickname.

After inviting it, drag the bot's role **above** any role it should be able to
moderate or hand out (Server Settings → Roles).

Two things only the Discord owner can do in the Developer Portal / server settings:

- **Developer Portal → your app → Bot:** turn **OFF Public Bot** (so nobody else can add it) and set the bot's username to **Kaplan**.
- **Server Settings → Roles → bot's role:** make sure **Create Invite** and **Change Nickname** are on. Rename the role to **Kaplan Bot** if the bot couldn't rename its own managed role (Discord often blocks that).

## Configure `config.json`

| Key | What it is |
| --- | --- |
| `token` | Bot token (already filled in locally). Never share or commit this file. On the server the token comes from the `DISCORD_TOKEN` environment variable instead. |
| `owner_id` | Your Discord user ID. Always allowed to run every command, never moderated. |
| `guild_id` | Your server's ID. When set, slash commands sync **instantly** on startup, and the bot ignores every other server (private bot). |
| `mod_role_id` | **Kaplan** role ID (already filled in: `1587774026829267115`). Only members with this role can use any command, and they're exempt from AutoMod. |
| `automod.banned_words` | Words/phrases AutoMod deletes. Whole-word, case-insensitive. |
| `automod.block_invites` | Delete Discord invite links (default `true`). |
| `automod.mass_mention_limit` | Delete messages pinging this many users/roles at once (`0` disables). `@everyone`/`@here` is always caught when this is > 0. |
| `automod.spam` | Delete a burst of `messages` within `seconds`, then timeout for `timeout_seconds` (`0` = no timeout). |
| `welcome` | Set `enabled` to `true` and fill `channel_id` to greet new members. Placeholders: `{user}`, `{name}`, `{server}`, `{count}`. |
| `verification.enabled` | Turn the join → Unverified → ✅ → Verified flow on/off (default `true`). |
| `verification.channel_id` | The `#verify-here` channel ID. |
| `verification.unverified_role_id` | Role given automatically on join (`Unverified`). |
| `verification.verified_role_id` | Role given when someone clicks ✅ (`Verified`). |

### Getting IDs

In Discord: Settings → Advanced → turn on **Developer Mode**. Then right-click
a server / channel / role / user → **Copy ID**.

Or just start the bot once — it prints your server's name and ID in the console
(`Server: Your Server (id 123456789)`), then paste that into `guild_id`.

## Run it on your PC

Double-click `run.bat`, or from a terminal in this folder:

```
python bot.py
```

`config.json` supplies the token when running locally.

## Current host: Wispbyte (free, no card)

The bot currently runs 24/7 on Wispbyte: $0, no card, 512 MB RAM, 1 GB disk, Python 3.11. The only upkeep is signing in to https://wispbyte.com/client **once every 2 weeks** or the server stops (after 30 days it moves to storage — nothing is deleted, signing in restores it).

### Setup (already done for this repo)

1. Create a **Free** server with the **Python** image (ours is called "Market").
2. Server → **General → GitHub**: Git Repo Address `https://github.com/itzkaplan12-jpg/mod-bot`, Git Branch `main`, **Auto Update** on. Click **Clone** on an empty server, **Pull** afterwards. The repo card reads `main · pulls on every start`.
3. **Configuration → Startup**: leave the startup command as it is (it pulls the repo, installs `requirements.txt`, then runs `${PY_FILE}`). Docker image `Python 3.11`. Change **App.py file** (`PY_FILE`) from `main.py` to **`bot.py`**.
4. **Configuration → Environment**: click **Create it** for `/.env`, add variable `DISCORD_TOKEN` with the bot token as its value, then **Save changes**. The bot loads `.env` automatically (`BOT_TOKEN` also works).
5. **Logs** → **Start** (or Restart). Logs end with `Logged in as Kaplan`.

### Updating and hosted settings

- Push to `main` on GitHub — the running bot checks GitHub every 2 minutes, pulls the new code, installs `requirements.txt` if it changed, and restarts itself in place. No panel Restart needed (pressing **Restart** in the panel still works and pulls on startup too). This self-update only runs on the host (no local `config.json`); local runs on your PC are never auto-updated.
- There is no `config.json` in the repo; the hosted bot falls back to `deploy/server-config.json` (token blank). Change settings there, commit, and restart the server. The local `config.json` is only for running on your PC.
- The token is never in the repo: it lives in the panel's `/.env` file on the server.
- Everything the bot saves (`data/cases.json`, `data/appeals.json`, `data/channels.json`) lives on the server disk and survives restarts/updates.

## Alternative host: Google Cloud Always Free (no check-ins)

The same repo can run on a free Google Cloud `e2-micro` VM instead. It starts on boot, restarts itself if it crashes, and checks GitHub every minute so pushing new code updates the bot without touching a panel. A debit/credit card is required for identity checks only (temporary hold of about $0–1, not a charge).

### One-time setup

1. **Create a Google Cloud account** at https://console.cloud.google.com/freetrial. A debit/credit card is required for identity checks (temporary hold of about $0–1, not a charge).
2. **Create the VM** — open [Cloud Shell](https://console.cloud.google.com/) (terminal icon in the top-right toolbar) and run:

   ```bash
   gcloud services enable compute.googleapis.com
   gcloud compute instances create modbot \
     --zone=us-central1-a --machine-type=e2-micro \
     --image-family=debian-12 --image-project=debian-cloud \
     --boot-disk-type=pd-standard --boot-disk-size=30GB
   ```

3. **Connect to the VM** — in the console go to **Compute Engine → VM instances** and click **SSH** next to `modbot` (or run `gcloud compute ssh modbot --zone=us-central1-a` in Cloud Shell).
4. **Install the bot** — in the VM's SSH terminal run:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/itzkaplan12-jpg/mod-bot/main/deploy/bootstrap.sh -o bootstrap.sh
   sudo bash bootstrap.sh
   ```

   When prompted, paste the bot token (the `token` value from your local `config.json`; it's hidden while typing and stored only in `/etc/modbot.env` on the VM).
5. **Check it's up** — run `journalctl -u modbot -n 20 --no-pager`; you should see `Logged in as Kaplan`.

> **Before the 90-day free trial ends:** upgrade the billing account to a paid account (Billing → Activate/Upgrade). Google stops and deletes trial resources when the trial ends. On a paid billing account the `e2-micro` + 30 GB standard disk stays **$0/month** inside the Always Free limits (1 GB/month outbound from North America — text-only Discord traffic is far below that). Adding a budget alert under Billing → Budgets & alerts is a good safeguard.

### How updates and config work on the VM

- Push to `main` on GitHub → within a minute the VM pulls the commit, installs `requirements.txt` if it changed, refreshes `config.json` and restarts the bot. Force an update right away with `sudo systemctl start modbot-update.service`.
- Hosted settings live in `deploy/server-config.json` (same format as `config.json`, token left blank). Commit changes there; the VM copies it to `/opt/modbot/config.json` on every update. Your local `config.json` is only used when running on your PC.
- The bot token is never in the repo. On the VM it lives in `/etc/modbot.env` (`DISCORD_TOKEN=...`); local runs use the token in `config.json`.
- Useful commands on the VM:
  - `journalctl -u modbot -f` — live bot logs
  - `journalctl -u modbot-update -n 20 --no-pager` — update log
  - `sudo systemctl restart modbot` — restart the bot
  - `sudo nano /etc/modbot.env` — change the token, then restart
- Mod cases and appeals persist in `/opt/modbot/data/` across updates.

## Commands

### Moderation
| Command | What it does |
| --- | --- |
| `/ban member [reason] [delete_days]` | Ban a member, optionally wiping their last 0–7 days of messages. Posts a public silver "Member Banned" notice in the channel styled like Discord's own (avatar, mention + username, **Reason:** line, `ID: … • time`), then DMs them the ban reason with an **Appeal** button (or a final no-appeal notice if they already won an appeal once). No case numbers are shown. |
| `/unban user [reason]` | Unban a user by ID. |
| `/kick member [reason]` | Kick a member. |
| `/timeout member duration [reason]` | Time out a member. Durations like `10m`, `1h`, `2d`, `1h30m` (max 28 days). |
| `/untimeout member [reason]` | Remove a timeout. |
| `/warn member reason` | Save a warning on the member's record (DMs them and logs it in `#mod-history`). |
| `/delwarn member` | Pick one of the member's warnings from a dropdown to remove it. |
| `/purge amount [member]` | Delete up to 1000 recent messages (or only one member's). |
| `/slowmode seconds [channel] [reason]` | Set slowmode (0 turns it off). |
| `/lock [channel] [reason]` | Stop `@everyone` from sending messages in a channel. |
| `/unlock [channel] [reason]` | Undo `/lock`. |

### Utility
| Command | What it does |
| --- | --- |
| `/ping` | Bot latency. |
| `/help` | List all commands in Discord. |
| `/serverinfo` | Server details. |
| `/userinfo [member]` | Member details, roles and warning count. |
| `/avatar [member]` | Show a member's avatar with download links. |
| `/role add member role` | Give a member a role. |
| `/role remove member role` | Take a role from a member. |
| `/verifypanel` | Post the silver ✅ verification panel in the verify channel (Kaplan only). |
| `/mmpanel` | Post the MM request panel with the **Request MM** button in `#req-mm` (Kaplan only). |

### Verification flow

1. A human joins → the bot automatically gives them **Unverified**.
2. **Unverified** members only see `#verify-here`; every other channel and category denies them View Channel. New channels created later also get that deny automatically.
3. In `#verify-here` nobody except **Kaplan** (and the bot) can send messages. Kaplan can run `/verifypanel` there to post the silver embed with a ✅ button: *"Verify to access the rest of the server and channels."* On startup the bot also checks `#verify-here` and posts a fresh panel automatically if it's missing or outdated, deleting the old bot panel.
4. When an Unverified member clicks ✅ the bot checks their Discord account age. **Accounts younger than 30 days are refused** with a private message saying how many days are left, and they stay Unverified. Members 30 days or older get **Verified** and lose **Unverified** — they lose sight of `#verify-here` and gain access to the rest of the server.
5. Each verification is posted in the private `#mod-history` channel.

The ✅ button is persistent — it still works after the bot restarts. The startup panel check needs **Read Message History** and **Send Messages** in `#verify-here`.

### Middleman (MM) tickets

1. In `#req-mm` the bot posts a **Middleman Service** panel: *"All MMs are completely free of charge and tips are appreciated."* and *"By requesting an MM you agree to our rules."* with a **Request MM** button and a **Rules** button. `/mmpanel` posts it manually, and on startup the bot keeps the panel in `#req-mm` updated automatically (if a channel named `req-mm` exists). Clicking **Rules** opens an ephemeral (private, goes-away) message listing the MM rules — never a DM. The rules cover free service, keeping everything inside the ticket, agreeing on the trade, the MM holding items first, no fake proof/impersonation (scammers get banned from the server), no wasting time, ticket privacy, following the MM, the MM only holding items (duped items/take-backs/chargebacks/losses are on the traders), no loopholes, and final MM/owner decisions.
2. Clicking **Request MM** opens a form with three questions: **Other user's name** (username, display name, @mention or user ID), **What is the sale/trade?**, and **How much are you tipping?**
3. Submitting creates the private **MM Tickets** category (only you and the bot can see it) if needed, then creates a ticket channel inside it, e.g. `#mm-requester-otheruser`, with both users added.
4. The bot posts a silver **MM Ticket** panel with the requester, other user, sale/trade and tip amount, and pings both users plus you: *"Hey @requester & @other, welcome! Please be patient for a response. @you"*. The requester gets a private link to the ticket.
5. If the other user's name can't be found in the server, the ticket is still created with the typed name noted so you can add them manually.
6. **One open ticket per requester:** someone who already has an open MM ticket can't open another one (the bot replies with a link to their existing ticket). They can still be the *other user* in other people's tickets. Deleting the ticket channel closes it and lets the requester open a new one.
7. **Only you can delete tickets:** the requester and other user explicitly can't Manage Channels, Manage Roles or Manage Webhooks in the ticket, so they can't delete or unlock it (even if one of their roles normally allows it). You have Manage Channels, or can delete it as the server owner.
8. **Transcripts (`#mm-logs`):** the bot records every ticket message (and edits) on disk as they happen, and rebuilds them from channel history after a restart. When you delete a ticket channel, the bot removes the ticket so the requester can open a new one and posts the full transcript as a silver **MM Ticket Transcript** embed plus a `.txt` file in the private **`#mm-logs`** channel (inside the private Kaplan category, only you and the bot can see it). Old open tickets are backfilled on startup.

Needs **Manage Channels** (to create the category/ticket channels and repair `#mm-logs`), plus **Send Messages**, **Embed Links**, **Attach Files**, and **Read Message History** in `#req-mm`.

### Ban appeals

1. `/ban` DMs the banned member a silver embed: *"You were banned from Kaplan's Market"*, the reason, and a blurple **Appeal** button.
2. Clicking **Appeal** opens a **Ban Appeal** form with three required questions (each answer needs at least 10 characters): *Why should we unban you?*, *Rule acknowledgment*, *Final-chance warning*.
3. The answers are posted in the private **`#appeals`** channel (only you and the bot can see it) with a green **Accept** and red **Deny** button. The member's Appeal button turns grey ("Appeal submitted") and they can only appeal that ban once.
4. **Accept** → the bot unbans them, creates a **fresh single-use invite that expires after 24 hours** (preferring `#verify-here`, so they can see it as Unverified), and DMs:
   *"Your ban appeal was accepted. You have been unbanned from Kaplan's Market."*
   *"Rejoin here: <invite link>"*
   **Deny** → DMs *"Your ban appeal was denied."*
5. Anyone who was unbanned through an appeal once before gets a **permanent, final** ban if they're banned again — the DM says so and has **no** Appeal button.
6. If a banned member has DMs closed, a note is posted in `#appeals` so you know they never got the message. If you accept and their DMs are closed, the bot tells you privately (ephemeral note) and includes the unused invite link so you can send it another way.
7. If the bot is missing **Create Invite** (or no suitable public channel exists), it still unbans and DMs them, and tells you it couldn't create the rejoin link.

Accept/Deny buttons keep working after the bot restarts. Both private channels are created automatically on startup if missing.

### Private category, branding & privacy

- On startup the bot creates or repairs a private category named **Kaplan**, placed **under all other categories**, and puts `#appeals`, `#mod-history` and `#mm-logs` inside it. `@everyone` (including the Kaplan role) can't see the category; only you and the bot can view and use it. Channels inside it are given the same private overwrites as the category, and any channel whose permissions were cleared or changed (which would make it public) is repaired on startup and whenever the bot posts a log. If someone changes the category's permissions or adds categories below it, the next startup fixes it.
- Channel IDs (including the category) are remembered in `data/channels.json`, so renaming a channel or category keeps working.
- The bot sets its server nickname to **Kaplan** and tries to rename its own managed role to **Kaplan Bot**. If it lacks **Change Nickname**, or Discord blocks a bot from editing its own role, a warning is logged and the bot carries on — rename them by hand once.
- The bot username (**Kaplan**) and the **Public Bot** toggle are owner-only settings in the Discord Developer Portal (Bot page). At startup the bot logs a reminder if **Public Bot** is still on.
- Outside the server set as `guild_id`, all slash commands are refused and AutoMod/verification/welcome ignore events. `/invite` was removed so nobody can grab an invite link from the bot.

### Private history channel (`#mod-history`)

Only you and the bot can see **`#mod-history`**. Every mod action is posted there automatically — bans, unbans, kicks, timeouts, untimeouts, warnings, warning removals, purges, locks/unlocks, slowmode changes, verifications, AutoMod hits and appeal decisions. Each entry shows the username at the time of the action, the clickable mention (which updates if they rename) and the raw user ID, so **Ctrl+F** finds everything for a person by current name, old name or ID. There is no `/history` command — the channel replaces it.

### Who can use it

- **Only members with the Kaplan role** can use the bot. Everyone else gets
  "Only members with the **Kaplan** role can use this." The server owner (you)
  is also allowed as a safety net.
- **Only this server** — commands, buttons and automatic moderation are refused/ignored in any other server (private bot).
- Role hierarchy is still enforced: a Kaplan member can't act on someone whose
  highest role is at or above theirs (the owner bypasses this), and the bot
  can't act on anyone at or above its own highest role. The configured owner and
  the bot itself are never moderated.

## AutoMod

Runs on every message, no setup needed:

- **Banned words** from `automod.banned_words` (whole-word, case-insensitive).
- **Invite links** (`discord.gg/...`, `discord.com/invite/...`).
- **Mass mentions** — at or above `mass_mention_limit` user/role pings, or any `@everyone`/`@here`.
- **Spam** — `messages` messages within `seconds`, then removes them and applies a `timeout_seconds` timeout if possible.

Violations are deleted, DMed to the author, and posted in the private
`#mod-history` channel (saved as an `automod` case, searchable with Ctrl+F).
Only Kaplan members and the server owner are exempt.

## Files

```
mod-bot/
├─ bot.py            entry point, logging, command sync, error handler
├─ config.py         reads config.json once
├─ utils.py          durations, case store, hierarchy checks, private Kaplan category + channels, history log, bot branding
├─ appeals.py        ban DMs, Appeal button/form, #appeals review, Accept/Deny + rejoin invite
├─ updater.py        hosted self-update: checks GitHub, pulls, restarts in place
├─ cogs/
│  ├─ verification.py join auto-role, ✅ button, /verifypanel, channel hiding
│  ├─ mm.py          middleman panel, Request MM form, private MM ticket channels
│  ├─ moderation.py  ban/kick/timeout/warn/purge/slowmode/lock
│  ├─ automod.py     banned words, invites, mass mentions, spam
│  ├─ welcome.py     optional join message
│  └─ utility.py     ping/help/serverinfo/userinfo/avatar/role
├─ config.json       your local settings + token (keep private, not on GitHub)
├─ config.example.json
├─ deploy/
│  ├─ server-config.json  settings for the hosted bot (no token)
│  ├─ bootstrap.sh        one-time VM setup script
│  ├─ update.sh           auto-update script (pull + restart)
│  └─ systemd/            service + timer that keep the bot running
├─ data/             created at runtime: cases.json, appeals.json, channels.json, bot.log
├─ requirements.txt
└─ run.bat
```

## Troubleshooting

- **Slash commands don't show up** — set `guild_id` in `config.json` and restart;
  without it Discord syncs globally, which can take up to an hour.
- **Commands appear twice** — a global copy and a guild copy both exist. The bot
  clears global copies on every startup when `guild_id` is set; press Ctrl+R in
  Discord to refresh the client.
- **"Discord refused"** — the bot's role is below the target's role, or it's
  missing a permission in that channel. Move the bot's role higher.
- **Accepted appeal says no rejoin invite** — give the bot's role **Create Invite** on a public channel (or the verify channel) and try again.
- **Bot nickname / role didn't change** — give the bot's role **Change Nickname**, rename the username in Developer Portal → Bot, and rename the role to **Kaplan Bot** in Server Settings → Roles if Discord blocked the automatic rename.
- **"Enable Message Content Intent"** — Developer Portal → your app → Bot →
  turn on Message Content Intent and Server Members Intent → Save.
- **"Discord rejected the bot token"** — the token was reset or copied wrong;
  reset it in the Developer Portal and paste the new one into `config.json`.
- Errors are written to `data/bot.log`.

## After changing code

On your PC: restart the bot. If you added or renamed a command, it re-syncs on startup
(instant with `guild_id` set).

Hosted bot: commit and push to `main` on GitHub. The Wispbyte bot picks the change up within about 2 minutes and restarts itself (pressing **Restart** in the panel also pulls the latest code immediately).
