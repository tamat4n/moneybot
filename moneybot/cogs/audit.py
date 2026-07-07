"""Deleted-message detection: public callout + permanent audit-channel log."""

from __future__ import annotations

import datetime

import discord
from discord.ext import commands

from ..db import Database


class Audit(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db  # type: ignore[attr-defined]

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if payload.guild_id is None:
            return
        config = await self.db.get_config(payload.guild_id)
        if config is None:
            return  # /setup not run yet — nothing to log to

        message = payload.cached_message
        # Never react to the bot's own messages (evidence posts, callouts, logs).
        if message and message.author.bot:
            return
        # Deletions inside the audit channel itself would loop forever.
        if payload.channel_id == config["audit_channel_id"]:
            return

        channel = self.bot.get_channel(payload.channel_id)
        if channel is None:
            return

        if message:
            who = message.author.mention
            author_name = message.author.display_name
            icon = message.author.display_avatar.url
            content = message.content or "*<no text content>*"
            attachments = ", ".join(a.filename for a in message.attachments) or None
        else:
            # Message predates the bot's cache (e.g. posted before last restart).
            who = "someone"
            author_name = "Unknown (message not in cache)"
            icon = None
            content = "*<content unrecoverable — message was sent before the bot's last restart>*"
            attachments = None

        # Public callout in the channel where it happened.
        try:
            await channel.send(
                f"🚨 {who} deleted a message here. It's been preserved in the audit log."
            )
        except discord.HTTPException:
            pass

        # Permanent record in the audit channel.
        audit_channel = self.bot.get_channel(config["audit_channel_id"])
        if audit_channel is None:
            return
        embed = discord.Embed(
            title="🗑️ Message deleted",
            description=content[:4000],
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.set_author(name=author_name, icon_url=icon)
        embed.add_field(name="Channel", value=channel.mention)
        if attachments:
            embed.add_field(name="Attachments (now gone)", value=attachments[:1000])
        try:
            await audit_channel.send(embed=embed)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Audit(bot))
