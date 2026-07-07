"""/setup (channel provisioning) and /nuke (owner-only full challenge reset)."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..db import Database
from ..views import NukeConfirm

EVIDENCE_CHANNEL_NAME = "money-evidence"
AUDIT_CHANNEL_NAME = "money-audit"


class Admin(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db  # type: ignore[attr-defined]

    @app_commands.command(
        description="One-time setup: create the evidence + audit channels, set the"
        " leaderboard channel."
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def setup(self, interaction: discord.Interaction):
        await interaction.response.defer()
        guild = interaction.guild
        config = await self.db.get_config(guild.id)

        # Bot-only posting; everyone can read.
        locked = {
            guild.default_role: discord.PermissionOverwrite(send_messages=False),
            guild.me: discord.PermissionOverwrite(send_messages=True),
        }

        evidence = (
            guild.get_channel(config["evidence_channel_id"]) if config else None
        )
        if evidence is None:
            evidence = await guild.create_text_channel(
                EVIDENCE_CHANNEL_NAME,
                overwrites=locked,
                topic="📎 Deposit evidence archive — managed by MoneyBot",
            )
        audit = guild.get_channel(config["audit_channel_id"]) if config else None
        if audit is None:
            audit = await guild.create_text_channel(
                AUDIT_CHANNEL_NAME,
                overwrites=locked,
                topic="🕵️ Deleted-message log — managed by MoneyBot",
            )

        await self.db.set_channels(
            guild.id,
            evidence=evidence.id,
            audit=audit.id,
            leaderboard=interaction.channel_id,
        )
        await interaction.followup.send(
            f"✅ Setup complete.\n"
            f"- Evidence archive: {evidence.mention}\n"
            f"- Deletion audit log: {audit.mention}\n"
            f"- Weekly leaderboard will post in {interaction.channel.mention}"
            f" every Sunday at 12:00 AM."
        )

    @app_commands.command(
        description="OWNER ONLY: reset the entire challenge — wipes all data."
    )
    @app_commands.guild_only()
    async def nuke(self, interaction: discord.Interaction):
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message(
                "❌ Only the bot owner can nuke the challenge.", ephemeral=True
            )
            return

        view = NukeConfirm(interaction.user.id)
        await interaction.response.send_message(
            "⚠️ **This will permanently delete every registration and transaction"
            " in this server, and delete + recreate the evidence channel.**\n"
            "Everyone will need to `/register` again. Are you sure?",
            view=view,
            ephemeral=True,
        )
        await view.wait()
        if not view.confirmed:
            return

        guild = interaction.guild
        await self.db.wipe_guild(guild.id)

        # Recreate the evidence channel (clone keeps name/permissions/position).
        config = await self.db.get_config(guild.id)
        summary = ["💥 **Challenge reset.** All balances and transactions wiped."]
        if config and config["evidence_channel_id"]:
            old = guild.get_channel(config["evidence_channel_id"])
            if old:
                fresh = await old.clone(reason="MoneyBot /nuke — evidence purge")
                await old.delete(reason="MoneyBot /nuke — evidence purge")
                await self.db.set_channels(guild.id, evidence=fresh.id)
                summary.append(f"🧾 Evidence channel recreated: {fresh.mention}")
        summary.append("Enroll in the next round with `/register <amount>`.")
        await interaction.followup.send("\n".join(summary))


async def setup(bot: commands.Bot):
    await bot.add_cog(Admin(bot))
