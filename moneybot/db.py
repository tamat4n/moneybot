"""SQLite persistence layer for MoneyBot.

All money values are stored as integer cents to avoid floating point drift.
"""

from __future__ import annotations

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS guild_config (
    guild_id                INTEGER PRIMARY KEY,
    evidence_channel_id     INTEGER,
    audit_channel_id        INTEGER,
    leaderboard_channel_id  INTEGER
);

CREATE TABLE IF NOT EXISTS users (
    guild_id        INTEGER NOT NULL,
    user_id         INTEGER NOT NULL,
    starting_cents  INTEGER NOT NULL,
    balance_cents   INTEGER NOT NULL,
    registered_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS transactions (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id              INTEGER NOT NULL,
    user_id               INTEGER NOT NULL,
    type                  TEXT NOT NULL CHECK (type IN ('withdraw', 'deposit')),
    amount_cents          INTEGER NOT NULL,
    justification         TEXT NOT NULL,
    linked_withdrawal_id  INTEGER REFERENCES transactions(id),
    evidence_url          TEXT,
    created_at            TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tx_guild_user ON transactions (guild_id, user_id);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn is not None, "Database.connect() was never called"
        return self._conn

    # ---- guild config -------------------------------------------------

    async def get_config(self, guild_id: int) -> aiosqlite.Row | None:
        cur = await self.conn.execute(
            "SELECT * FROM guild_config WHERE guild_id = ?", (guild_id,)
        )
        return await cur.fetchone()

    async def all_configs(self) -> list[aiosqlite.Row]:
        cur = await self.conn.execute("SELECT * FROM guild_config")
        return list(await cur.fetchall())

    async def set_channels(
        self,
        guild_id: int,
        *,
        evidence: int | None = None,
        audit: int | None = None,
        leaderboard: int | None = None,
    ) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)", (guild_id,)
        )
        for column, value in (
            ("evidence_channel_id", evidence),
            ("audit_channel_id", audit),
            ("leaderboard_channel_id", leaderboard),
        ):
            if value is not None:
                await self.conn.execute(
                    f"UPDATE guild_config SET {column} = ? WHERE guild_id = ?",
                    (value, guild_id),
                )
        await self.conn.commit()

    # ---- users ---------------------------------------------------------

    async def get_user(self, guild_id: int, user_id: int) -> aiosqlite.Row | None:
        cur = await self.conn.execute(
            "SELECT * FROM users WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        return await cur.fetchone()

    async def register_user(self, guild_id: int, user_id: int, starting_cents: int) -> bool:
        """Returns False if the user was already registered."""
        if await self.get_user(guild_id, user_id):
            return False
        await self.conn.execute(
            "INSERT INTO users (guild_id, user_id, starting_cents, balance_cents)"
            " VALUES (?, ?, ?, ?)",
            (guild_id, user_id, starting_cents, starting_cents),
        )
        await self.conn.commit()
        return True

    async def leaderboard(self, guild_id: int) -> list[aiosqlite.Row]:
        cur = await self.conn.execute(
            "SELECT * FROM users WHERE guild_id = ? ORDER BY balance_cents DESC",
            (guild_id,),
        )
        return list(await cur.fetchall())

    # ---- transactions ---------------------------------------------------

    async def add_withdrawal(
        self, guild_id: int, user_id: int, amount_cents: int, justification: str
    ) -> tuple[int, int]:
        """Returns (transaction_id, new_balance_cents). Caller must pre-check overdraft."""
        cur = await self.conn.execute(
            "INSERT INTO transactions (guild_id, user_id, type, amount_cents, justification)"
            " VALUES (?, ?, 'withdraw', ?, ?)",
            (guild_id, user_id, amount_cents, justification),
        )
        tx_id = cur.lastrowid
        await self.conn.execute(
            "UPDATE users SET balance_cents = balance_cents - ?"
            " WHERE guild_id = ? AND user_id = ?",
            (amount_cents, guild_id, user_id),
        )
        await self.conn.commit()
        user = await self.get_user(guild_id, user_id)
        return tx_id, user["balance_cents"]

    async def add_deposit(
        self,
        guild_id: int,
        user_id: int,
        amount_cents: int,
        justification: str,
        linked_withdrawal_id: int,
    ) -> tuple[int, int]:
        """Returns (transaction_id, new_balance_cents)."""
        cur = await self.conn.execute(
            "INSERT INTO transactions"
            " (guild_id, user_id, type, amount_cents, justification, linked_withdrawal_id)"
            " VALUES (?, ?, 'deposit', ?, ?, ?)",
            (guild_id, user_id, amount_cents, justification, linked_withdrawal_id),
        )
        tx_id = cur.lastrowid
        await self.conn.execute(
            "UPDATE users SET balance_cents = balance_cents + ?"
            " WHERE guild_id = ? AND user_id = ?",
            (amount_cents, guild_id, user_id),
        )
        await self.conn.commit()
        user = await self.get_user(guild_id, user_id)
        return tx_id, user["balance_cents"]

    async def set_evidence(self, tx_id: int, evidence_url: str) -> None:
        await self.conn.execute(
            "UPDATE transactions SET evidence_url = ? WHERE id = ?",
            (evidence_url, tx_id),
        )
        await self.conn.commit()

    async def get_transaction(self, tx_id: int) -> aiosqlite.Row | None:
        cur = await self.conn.execute(
            "SELECT * FROM transactions WHERE id = ?", (tx_id,)
        )
        return await cur.fetchone()

    async def get_transactions(self, guild_id: int, user_id: int) -> list[aiosqlite.Row]:
        cur = await self.conn.execute(
            "SELECT * FROM transactions WHERE guild_id = ? AND user_id = ?"
            " ORDER BY id DESC",
            (guild_id, user_id),
        )
        return list(await cur.fetchall())

    async def get_withdrawals(self, guild_id: int, user_id: int) -> list[aiosqlite.Row]:
        cur = await self.conn.execute(
            "SELECT * FROM transactions WHERE guild_id = ? AND user_id = ?"
            " AND type = 'withdraw' ORDER BY id DESC",
            (guild_id, user_id),
        )
        return list(await cur.fetchall())

    # ---- nuke ------------------------------------------------------------

    async def wipe_guild(self, guild_id: int) -> None:
        """Full challenge reset: transactions and registrations. Config survives."""
        await self.conn.execute(
            "DELETE FROM transactions WHERE guild_id = ?", (guild_id,)
        )
        await self.conn.execute("DELETE FROM users WHERE guild_id = ?", (guild_id,))
        await self.conn.commit()


def fmt(cents: int) -> str:
    """Format integer cents as a signed-friendly dollar string, e.g. $1,234.56."""
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


def to_cents(amount: float) -> int:
    return round(amount * 100)
