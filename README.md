# 💰 MoneyBot

A Discord bot for running a **money challenge**: everyone starts with a fixed
budget and tries to grow it by any means possible — flipping cards, reselling,
side hustles, whatever. MoneyBot keeps everyone honest with evidence-backed
transactions, deletion detection, and a weekly leaderboard.

## Features

- **💵 Budget tracking** — every player has a liquid balance; withdrawals and
  deposits are itemized with justifications. Money is stored as integer cents,
  so no floating-point rounding errors.
- **🧾 Evidence-backed deposits** — every `/deposit` **requires** a photo/file
  attachment proving the income. Evidence is archived in a locked
  `#money-evidence` channel and permanently linked to the transaction.
- **🔗 Provenance enforcement** — you can't deposit money out of thin air.
  Every deposit must link to the withdrawal that funded it (one withdrawal can
  fund many deposits). If no withdrawal exists, the bot offers to create and
  link one on the spot.
- **🚫 No overdrafts** — you can only withdraw what you actually have.
- **🕵️ Deletion detection** — deleting any message in the server triggers a
  public callout *and* a permanent record (author, content, attachments) in a
  locked `#money-audit` channel.
- **🏆 Leaderboard** — `/leaderboard` ranks everyone by liquid balance with
  profit/loss vs. their starting amount, plus one button per player that jumps
  straight to their transaction history. Auto-posts **every Sunday at
  12:00 AM** (timezone configurable).
- **💣 `/nuke`** — bot-owner-only full reset: wipes all registrations and
  transactions and recreates the evidence channel for the next round.

## Commands

| Command | Description |
|---|---|
| `/register <amount>` | Enroll in the challenge with a starting budget (whole dollars — you pick, not the bot). |
| `/withdraw <amount> <justification>` | Take money out to spend on a venture. Replies with your balance change + a **View transactions** button. |
| `/deposit <amount> <justification> <evidence>` | Put earnings back in. Requires a file attachment; then prompts you to pick the source withdrawal (or create one). |
| `/transactions [user]` | Full itemized history for you or another player. |
| `/leaderboard [user]` | Server ranking by liquid balance; with a user, shows their transactions instead. |
| `/setup` | *(Manage Server)* Creates `#money-evidence` + `#money-audit`, and sets the current channel as the weekly leaderboard channel. Run this once. |
| `/nuke` | *(Bot owner)* Confirm-to-reset the whole challenge. |

## Setup (plug-and-play)

### 1. Create the Discord application

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. Under **Bot**:
   - Copy the **token** (you'll need it below).
   - Enable **Message Content Intent** and **Server Members Intent**
     (required for deletion logging and leaderboard names).
3. Under **OAuth2 → URL Generator**: select scopes `bot` + `applications.commands`,
   and bot permissions **Manage Channels, View Channels, Send Messages,
   Embed Links, Attach Files, Read Message History**. Open the generated URL
   to invite the bot to your server.

### 2. Configure

```bash
cp .env.example .env   # then edit .env
```

| Variable | Required | Description |
|---|---|---|
| `DISCORD_TOKEN` | ✅ | Your bot token. |
| `GUILD_ID` | — | Your server ID; makes slash commands appear instantly instead of within ~1 hour. |
| `TIMEZONE` | — | IANA timezone for the Sunday 12:00 AM leaderboard (default `America/Chicago`). |
| `DB_PATH` | — | SQLite location (default `data/moneybot.db`). |

### 3. Run

**With Docker (recommended for 24/7 hosting):**

```bash
docker compose up -d --build
```

**Or directly with Python 3.11+:**

```bash
pip install -r requirements.txt
python bot.py
```

### 4. In Discord

1. In the channel where you want weekly leaderboards, run `/setup` (needs
   Manage Server permission).
2. Everyone joins with `/register <amount>`.
3. Hustle. 📈

## Notes & limitations

- Balances/transactions are **per server** — one bot instance can run
  challenges in multiple servers independently.
- The bot must stay online 24/7 to catch deletions and post the weekly
  leaderboard (that's what the Docker setup is for). Deleted messages sent
  *before the bot's last restart* are detected, but their content can't be
  recovered (Discord doesn't provide it) — the audit log will say so.
- The deposit flow's withdrawal picker shows your 25 most recent withdrawals
  (Discord's dropdown limit).
- The leaderboard shows per-player buttons for up to 25 players.
- Evidence files are capped at 20 MB (Discord upload limit).

## Project structure

```
bot.py                     # entry point
moneybot/
  db.py                    # SQLite layer (money stored as integer cents)
  views.py                 # buttons, dropdowns, modals, pagination
  cogs/
    economy.py             # /register /withdraw /deposit /transactions
    leaderboard.py         # /leaderboard + weekly Sunday post
    admin.py               # /setup /nuke
    audit.py               # deleted-message detection
```

See [ProjectDetails.md](ProjectDetails.md) for requirements and design decisions.
