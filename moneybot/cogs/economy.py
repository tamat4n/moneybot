"""/register, /withdraw, /deposit, /transactions."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from ..db import Database, fmt, to_cents
from ..views import (
    PendingDeposit,
    TxHistoryButton,
    WithdrawalPicker,
    send_history,
)

MAX_EVIDENCE_BYTES = 20 * 1024 * 1024  # stay under Discord's default upload cap


class Economy(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db  # type: ignore[attr-defined]

    # ---- helpers -----------------------------------------------------

    async def require_registration(
        self, interaction: discord.Interaction
    ) -> discord.Member | None:
        """Returns the member if registered, else replies with an error and returns None."""
        user = await self.db.get_user(interaction.guild_id, interaction.user.id)
        if user is None:
            await interaction.response.send_message(
                "❌ You're not enrolled in the challenge yet."
                " Join with `/register <starting amount>`.",
                ephemeral=True,
            )
            return None
        return user

    def result_view(self, user_id: int) -> discord.ui.View:
        view = discord.ui.View(timeout=None)
        view.add_item(TxHistoryButton(user_id))
        return view

    # ---- /register -----------------------------------------------------

    @app_commands.command(description="Enroll in the money challenge.")
    @app_commands.describe(amount="Your starting budget in whole dollars.")
    @app_commands.guild_only()
    async def register(
        self, interaction: discord.Interaction, amount: app_commands.Range[int, 1]
    ):
        created = await self.db.register_user(
            interaction.guild_id, interaction.user.id, amount * 100
        )
        if not created:
            await interaction.response.send_message(
                "❌ You're already registered. Finish the challenge (or wait for a"
                " `/nuke`) before re-enrolling.",
                ephemeral=True,
            )
            return
        embed = discord.Embed(
            title="🎉 Challenger enrolled",
            description=(
                f"{interaction.user.mention} enters the arena with"
                f" **{fmt(amount * 100)}** of liquid capital.\n"
                "Grow it by any means necessary. Good luck."
            ),
            color=discord.Color.green(),
        )
        await interaction.response.send_message(embed=embed)

    # ---- /withdraw -------------------------------------------------------

    @app_commands.command(description="Withdraw money from your budget to spend on a venture.")
    @app_commands.describe(
        amount="How many dollars you're withdrawing (e.g. 20 or 19.99).",
        justification="What are you spending it on?",
    )
    @app_commands.guild_only()
    async def withdraw(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[float, 0.01],
        justification: app_commands.Range[str, 1, 300],
    ):
        user = await self.require_registration(interaction)
        if user is None:
            return
        cents = to_cents(amount)
        if cents > user["balance_cents"]:
            await interaction.response.send_message(
                f"❌ Overdraft blocked: you tried to withdraw **{fmt(cents)}** but"
                f" only have **{fmt(user['balance_cents'])}** liquid.",
                ephemeral=True,
            )
            return

        tx_id, new_balance = await self.db.add_withdrawal(
            interaction.guild_id, interaction.user.id, cents, justification
        )
        embed = discord.Embed(
            title=f"🔻 Withdrawal #{tx_id}",
            description=f"**{justification}**",
            color=discord.Color.red(),
        )
        embed.add_field(name="Amount", value=f"-{fmt(cents)}")
        embed.add_field(
            name="Balance",
            value=f"{fmt(user['balance_cents'])} → **{fmt(new_balance)}**",
        )
        embed.set_author(
            name=interaction.user.display_name,
            icon_url=interaction.user.display_avatar.url,
        )
        await interaction.response.send_message(
            embed=embed, view=self.result_view(interaction.user.id)
        )

    # ---- /deposit ---------------------------------------------------------

    @app_commands.command(
        description="Deposit earnings back into your budget, with photo evidence."
    )
    @app_commands.describe(
        amount="How many dollars you're depositing (e.g. 30 or 34.50).",
        justification="Where did this money come from?",
        evidence="Photo/file proving the sale or income.",
    )
    @app_commands.guild_only()
    async def deposit(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[float, 0.01],
        justification: app_commands.Range[str, 1, 300],
        evidence: discord.Attachment,
    ):
        user = await self.require_registration(interaction)
        if user is None:
            return

        config = await self.db.get_config(interaction.guild_id)
        if config is None or not config["evidence_channel_id"]:
            await interaction.response.send_message(
                "❌ The evidence channel isn't set up yet. Ask an admin to run `/setup`.",
                ephemeral=True,
            )
            return
        if evidence.size > MAX_EVIDENCE_BYTES:
            await interaction.response.send_message(
                "❌ That file is too large (20 MB max).", ephemeral=True
            )
            return

        file_bytes = await evidence.read()
        pending = PendingDeposit(
            amount_cents=to_cents(amount),
            justification=justification,
            file_bytes=file_bytes,
            filename=evidence.filename,
            is_image=(evidence.content_type or "").startswith("image/"),
        )

        withdrawals = await self.db.get_withdrawals(
            interaction.guild_id, interaction.user.id
        )
        if withdrawals:
            prompt = (
                f"Depositing **{fmt(pending.amount_cents)}** — *{justification}*\n"
                "Every deposit must trace back to a withdrawal. Pick the one this"
                " money came from, or create a new one:"
            )
        else:
            prompt = (
                f"Depositing **{fmt(pending.amount_cents)}** — *{justification}*\n"
                "⚠️ You have no withdrawals on record, and every deposit must trace"
                " back to one. Create the missing withdrawal now to link it:"
            )
        await interaction.response.send_message(
            prompt,
            view=WithdrawalPicker(pending, withdrawals, interaction.user.id),
            ephemeral=True,
        )

    async def create_withdrawal_and_finalize(
        self,
        interaction: discord.Interaction,
        pending: PendingDeposit,
        withdrawal_cents: int,
        withdrawal_justification: str,
    ) -> None:
        """Modal path: record the missing withdrawal, then complete the deposit."""
        user = await self.db.get_user(interaction.guild_id, interaction.user.id)
        if withdrawal_cents > user["balance_cents"]:
            await interaction.response.send_message(
                f"❌ Overdraft blocked: that withdrawal of **{fmt(withdrawal_cents)}**"
                f" exceeds your **{fmt(user['balance_cents'])}** balance, so the"
                " deposit was not recorded either.",
                ephemeral=True,
            )
            return
        withdrawal_id, _ = await self.db.add_withdrawal(
            interaction.guild_id,
            interaction.user.id,
            withdrawal_cents,
            withdrawal_justification,
        )
        await self.finalize_deposit(interaction, pending, withdrawal_id)

    async def finalize_deposit(
        self,
        interaction: discord.Interaction,
        pending: PendingDeposit,
        withdrawal_id: int,
    ) -> None:
        """Record the deposit, archive evidence, announce the balance change."""
        await interaction.response.defer(ephemeral=True)
        guild_id = interaction.guild_id
        user_id = interaction.user.id

        old = await self.db.get_user(guild_id, user_id)
        tx_id, new_balance = await self.db.add_deposit(
            guild_id, user_id, pending.amount_cents, pending.justification, withdrawal_id
        )

        # Archive the evidence in the dedicated channel and link it to the transaction.
        config = await self.db.get_config(guild_id)
        evidence_channel = interaction.guild.get_channel(config["evidence_channel_id"])
        evidence_url = None
        if evidence_channel:
            withdrawal = await self.db.get_transaction(withdrawal_id)
            ev_embed = discord.Embed(
                title=f"🧾 Evidence — Deposit #{tx_id}",
                description=(
                    f"**{pending.justification}**\n"
                    f"+{fmt(pending.amount_cents)} by {interaction.user.mention}\n"
                    f"↳ from withdrawal #{withdrawal_id}"
                    f" (-{fmt(withdrawal['amount_cents'])} — {withdrawal['justification']})"
                ),
                color=discord.Color.gold(),
            )
            file = pending.make_file()
            if pending.is_image:
                ev_embed.set_image(url=f"attachment://{pending.filename}")
            ev_message = await evidence_channel.send(embed=ev_embed, file=file)
            evidence_url = ev_message.jump_url
            await self.db.set_evidence(tx_id, evidence_url)

        embed = discord.Embed(
            title=f"🔹 Deposit #{tx_id}",
            description=f"**{pending.justification}**\n↳ linked to withdrawal #{withdrawal_id}",
            color=discord.Color.green(),
        )
        embed.add_field(name="Amount", value=f"+{fmt(pending.amount_cents)}")
        embed.add_field(
            name="Balance",
            value=f"{fmt(old['balance_cents'])} → **{fmt(new_balance)}**",
        )
        if evidence_url:
            embed.add_field(name="Evidence", value=f"[view]({evidence_url})", inline=False)
        else:
            embed.add_field(
                name="Evidence",
                value="⚠️ evidence channel missing — file not archived",
                inline=False,
            )
        embed.set_author(
            name=interaction.user.display_name,
            icon_url=interaction.user.display_avatar.url,
        )
        # Public announcement so the whole server sees the balance change.
        await interaction.channel.send(embed=embed, view=self.result_view(user_id))
        await interaction.followup.send("✅ Deposit recorded.", ephemeral=True)

    # ---- /transactions --------------------------------------------------

    @app_commands.command(description="See someone's full transaction history.")
    @app_commands.describe(user="Whose history to view (defaults to you).")
    @app_commands.guild_only()
    async def transactions(
        self, interaction: discord.Interaction, user: discord.Member | None = None
    ):
        target = user or interaction.user
        await send_history(interaction, target.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(Economy(bot))
