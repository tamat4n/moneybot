"""MoneyBot entry point. Run with: python bot.py"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

from moneybot.db import Database
from moneybot.views import TxHistoryButton

load_dotenv()

COGS = ("moneybot.cogs.economy", "moneybot.cogs.leaderboard",
        "moneybot.cogs.admin", "moneybot.cogs.audit")


class MoneyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # read deleted message content
        intents.members = True  # resolve display names on the leaderboard
        super().__init__(command_prefix="!", intents=intents)
        db_path = os.getenv("DB_PATH", "data/moneybot.db")
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = Database(db_path)

    async def setup_hook(self):
        await self.db.connect()
        for cog in COGS:
            await self.load_extension(cog)
        # History buttons keep working across restarts.
        self.add_dynamic_items(TxHistoryButton)

        guild_id = os.getenv("GUILD_ID")
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    async def close(self):
        await self.db.close()
        await super().close()


async def main():
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("DISCORD_TOKEN")
    if not token or token == "your-token-here":
        raise SystemExit(
            "DISCORD_TOKEN is not set. Copy .env.example to .env and paste your"
            " bot token from https://discord.com/developers/applications"
        )
    async with MoneyBot() as bot:
        await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
