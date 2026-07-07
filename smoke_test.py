"""Offline smoke test: imports, cog loading, DB round-trip. No Discord connection."""

import asyncio
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))

import bot as bot_module  # noqa: E402
from moneybot.db import Database, fmt, to_cents  # noqa: E402


async def main():
    # Bot constructs, cogs load, dynamic items register — without logging in.
    b = bot_module.MoneyBot()
    await b.db.connect()
    for cog in bot_module.COGS:
        await b.load_extension(cog)
    # The weekly task needs a logged-in client; there isn't one in this test.
    b.get_cog("Leaderboard").weekly_post.cancel()
    assert b.get_cog("Economy") and b.get_cog("Leaderboard")
    assert b.get_cog("Admin") and b.get_cog("Audit")
    print("cogs OK:", [c for c in b.cogs])
    cmds = sorted(c.name for c in b.tree.get_commands())
    print("slash commands:", cmds)
    assert cmds == sorted(
        ["register", "withdraw", "deposit", "transactions", "leaderboard", "setup", "nuke"]
    )

    # DB round-trip
    db: Database = b.db
    g, u = 1, 42
    assert await db.register_user(g, u, 10000)
    assert not await db.register_user(g, u, 5000), "double-register must fail"

    wid, bal = await db.add_withdrawal(g, u, to_cents(20.00), "pokemon cards")
    assert bal == 8000, bal
    did, bal = await db.add_deposit(g, u, to_cents(30.00), "sold rare pull", wid)
    assert bal == 11000, bal
    did2, bal = await db.add_deposit(g, u, to_cents(5.50), "sold commons", wid)
    assert bal == 11550, bal  # many-to-one linking works

    txs = await db.get_transactions(g, u)
    assert len(txs) == 3
    assert txs[0]["linked_withdrawal_id"] == wid

    await db.set_evidence(did, "https://discord.com/channels/1/2/3")
    tx = await db.get_transaction(did)
    assert tx["evidence_url"].endswith("/3")

    lb = await db.leaderboard(g)
    assert lb[0]["user_id"] == u and lb[0]["balance_cents"] == 11550

    await db.wipe_guild(g)
    assert await db.get_user(g, u) is None
    assert await db.get_transactions(g, u) == []

    assert fmt(11550) == "$115.50" and fmt(-2000) == "-$20.00"
    assert to_cents(19.99) == 1999

    # Leaderboard embed builder handles empty guilds
    from moneybot.views import build_history_embeds
    embeds = build_history_embeds("tester", [], None)
    assert embeds[0].description == "No transactions yet."

    await b.db.close()
    print("ALL SMOKE TESTS PASSED")


asyncio.run(main())
