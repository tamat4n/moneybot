"""/leaderboard plus the automatic Sunday 12:00 AM weekly posting."""

from __future__ import annotations

import datetime
import os
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..db import Database, fmt
from ..views import TxHistoryButton, send_history

MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Chicago"))
POST_TIME = datetime.time(hour=0, minute=0, tzinfo=TZ)


async def build_leaderboard(
    db: Database, guild: discord.Guild
) -> tuple[discord.Embed, discord.ui.View | None]:
    rows = await db.leaderboard(guild.id)
    embed = discord.Embed(title="🏆 Money Challenge Leaderboard", color=discord.Color.gold())
    if not rows:
        embed.description = "Nobody is enrolled yet. Join with `/register <amount>`."
        return embed, None

    lines = []
    view = discord.ui.View(timeout=None)
    for rank, row in enumerate(rows, start=1):
        member = guild.get_member(row["user_id"])
        name = member.display_name if member else f"<departed user {row['user_id']}>"
        profit = row["balance_cents"] - row["starting_cents"]
        arrow = "📈" if profit > 0 else ("📉" if profit < 0 else "➖")
        sign = "+" if profit >= 0 else ""
        lines.append(
            f"{MEDALS.get(rank, f'`#{rank}`')} **{name}** — {fmt(row['balance_cents'])}"
            f"  ({arrow} {sign}{fmt(profit)} vs {fmt(row['starting_cents'])} start)"
        )
        # One button per challenger jumps straight to their filtered history.
        if rank <= 25:
            view.add_item(TxHistoryButton(row["user_id"], label=name[:80]))
    embed.description = "\n".join(lines)
    embed.set_footer(text="Ranked by total liquid budget • buttons show each player's transactions")
    embed.timestamp = datetime.datetime.now(tz=TZ)
    return embed, view


class Leaderboard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.weekly_post.start()

    def cog_unload(self):
        self.weekly_post.cancel()

    @property
    def db(self) -> Database:
        return self.bot.db  # type: ignore[attr-defined]

    @app_commands.command(
        description="Show the challenge ranking, or one player's transactions."
    )
    @app_commands.describe(user="Show this player's transaction list instead of the ranking.")
    @app_commands.guild_only()
    async def leaderboard(
        self, interaction: discord.Interaction, user: discord.Member | None = None
    ):
        if user is not None:
            await send_history(interaction, user.id)
            return
        embed, view = await build_leaderboard(self.db, interaction.guild)
        if view:
            await interaction.response.send_message(embed=embed, view=view)
        else:
            await interaction.response.send_message(embed=embed)

    # Fires daily at midnight in the configured timezone; posts only on Sundays.
    @tasks.loop(time=POST_TIME)
    async def weekly_post(self):
        now = datetime.datetime.now(tz=TZ)
        if now.weekday() != 6:  # Sunday
            return
        for config in await self.db.all_configs():
            channel_id = config["leaderboard_channel_id"]
            if not channel_id:
                continue
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                continue
            embed, view = await build_leaderboard(self.db, channel.guild)
            embed.title = "🗓️ Weekly Money Challenge Leaderboard"
            try:
                if view:
                    await channel.send(embed=embed, view=view)
                else:
                    await channel.send(embed=embed)
            except discord.HTTPException:
                continue

    @weekly_post.before_loop
    async def before_weekly_post(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Leaderboard(bot))
