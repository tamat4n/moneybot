# MoneyBot — Project Details

> This document records all major requirements, design decisions, and changes.
> **It must be updated whenever a major change is made.**

## Purpose

A Discord bot for a friend-group challenge: each participant starts with a
fixed amount of real money (e.g. $100) and competes to grow it through any
means possible. The bot is the neutral bookkeeper and referee.

## Requirements

### R1 — Deletion detection
Detect when anyone deletes a message anywhere in the server. On detection:
publicly call it out in the channel where it happened **and** preserve the
message (author, content, attachment names, channel, time) in a locked
`#money-audit` channel.

### R2 — Budget tracking
Track each participant's liquid balance. Balance = starting amount − all
withdrawals + all deposits.

### R3 — Itemized transactions with evidence
- `/withdraw <amount> <justification>` — records spending (e.g. "withdrawing
  $20 to buy pokemon cards"). Response shows the balance change and a button
  to view all previous transactions.
- `/deposit <amount> <justification> <evidence>` — records income (e.g.
  "depositing $30 from selling a rare pull"). The evidence file is a
  **required** command option; it is re-uploaded to a locked
  `#money-evidence` channel and the resulting message is linked to the
  transaction. Response shows the balance change and a history button.
- **Provenance rule:** a deposit cannot exist without a source withdrawal.
  After invoking `/deposit`, the user picks which of their withdrawals the
  money came from. If none match, the bot offers a modal to create the missing
  withdrawal and links it automatically.

### R4 — Weekly leaderboard
- `/leaderboard` — ranks all registered users by total liquid budget, with
  profit/loss vs. starting amount and one button per user that shows that
  user's transaction list.
- `/leaderboard <@user>` — shows that user's transaction list directly.
- Auto-posted every **Sunday at 12:00 AM** (configured timezone) to the
  channel where `/setup` was run.

### R5 — Enrollment
`/register <integer amount>` — enrolls an untracked user with a starting
budget **chosen by the user** (deliberately not defaulted to $100).

### R6 — Challenge reset
`/nuke` — **bot owner only**. Asks for confirmation, then deletes all
registrations and transactions for the server and deletes + recreates the
evidence channel.

## Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | **Python 3.11 + discord.py 2.4** | Engineer's choice (user delegated). First-class slash commands, buttons, modals, attachment options, and scheduled tasks. |
| D2 | **SQLite via aiosqlite** | Zero-setup, single-file DB → plug-and-play. Volume-mounted under Docker. |
| D3 | **Money stored as integer cents** | Commands accept doubles per spec, but floats drift; cents are exact. |
| D4 | **Deletion response: BOTH public callout and audit log** | User choice (asked 2026-07-07). |
| D5 | **Deletion watch scope: whole server** | User choice. Bot's own messages and the audit channel are exempt to prevent loops. |
| D6 | **Deposit↔withdrawal linking is many-to-one** | User choice. One $20 booster-box withdrawal can fund many single-card-sale deposits. Deposits are not capped by the withdrawal amount (profit is the point). |
| D7 | **Overdrafts blocked** | User choice. `/withdraw` fails if amount > liquid balance; also enforced in the create-withdrawal-during-deposit modal. |
| D8 | **Evidence is required** | User choice. Implemented as a required `Attachment` option on `/deposit` — Discord itself refuses the command without a file, so there is no pending/timeout state to manage. |
| D9 | **`/nuke` = full wipe** | User choice. Registrations AND transactions are deleted; everyone re-registers. Channel config survives; evidence channel is cloned + old one deleted. |
| D10 | **Evidence stored in a Discord channel, not on disk** | User's stated preference ("better yet"). `#money-evidence` is bot-post-only; each evidence message's jump URL is saved on the transaction. |
| D11 | **Weekly post = daily task at 00:00 that only fires on Sundays** | discord.py `tasks.loop(time=...)` is restart-safe vs. computing sleep deltas. Timezone via `TIMEZONE` env (default `America/Chicago`, the host machine's zone). |
| D12 | **History buttons are persistent `DynamicItem`s** | State is encoded in the `custom_id` (`mb:tx:<user_id>`), so buttons keep working after bot restarts — critical for the weekly leaderboard posts. |
| D13 | **Owner check via `bot.is_owner()`** | Resolves the Discord application owner automatically; no hardcoded IDs. |
| D14 | **All data is per-guild** | One instance can host independent challenges in multiple servers. |
| D15 | **`/setup` command provisions channels** | Creates `#money-evidence` + `#money-audit` (bot-post-only) and registers the invoking channel for weekly leaderboards. Requires Manage Server. |

## Changelog

- **2026-07-07** — Initial build: schema, all commands (`/register`,
  `/withdraw`, `/deposit`, `/transactions`, `/leaderboard`, `/setup`,
  `/nuke`), deletion auditing, weekly scheduler, Docker packaging, docs.
