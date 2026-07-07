"""Interactive components: transaction history buttons, deposit linking, pagination."""

from __future__ import annotations

import io
import re
from typing import TYPE_CHECKING

import discord

from .db import fmt, to_cents

if TYPE_CHECKING:
    from .db import Database


PAGE_SIZE = 8


def build_history_embeds(
    member_name: str, rows: list, balance_cents: int | None
) -> list[discord.Embed]:
    """Render a user's transactions into paginated embeds, newest first."""
    if not rows:
        embed = discord.Embed(
            title=f"Transactions — {member_name}",
            description="No transactions yet.",
            color=discord.Color.blurple(),
        )
        return [embed]

    pages = [rows[i : i + PAGE_SIZE] for i in range(0, len(rows), PAGE_SIZE)]
    embeds = []
    for page_num, page in enumerate(pages, start=1):
        embed = discord.Embed(
            title=f"Transactions — {member_name}", color=discord.Color.blurple()
        )
        if balance_cents is not None:
            embed.description = f"Current liquid balance: **{fmt(balance_cents)}**"
        for row in page:
            if row["type"] == "withdraw":
                name = f"🔻 #{row['id']} Withdrawal — -{fmt(row['amount_cents'])}"
                value = row["justification"]
            else:
                name = f"🔹 #{row['id']} Deposit — +{fmt(row['amount_cents'])}"
                value = row["justification"]
                if row["linked_withdrawal_id"]:
                    value += f"\n↳ linked to withdrawal #{row['linked_withdrawal_id']}"
                if row["evidence_url"]:
                    value += f"\n[evidence]({row['evidence_url']})"
            value += f"\n-# {row['created_at']} UTC"
            embed.add_field(name=name, value=value, inline=False)
        embed.set_footer(text=f"Page {page_num}/{len(pages)}")
        embeds.append(embed)
    return embeds


class HistoryPaginator(discord.ui.View):
    def __init__(self, embeds: list[discord.Embed]):
        super().__init__(timeout=600)
        self.embeds = embeds
        self.index = 0
        if len(embeds) <= 1:
            self.clear_items()

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, _: discord.ui.Button):
        self.index = (self.index - 1) % len(self.embeds)
        await interaction.response.edit_message(embed=self.embeds[self.index], view=self)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, _: discord.ui.Button):
        self.index = (self.index + 1) % len(self.embeds)
        await interaction.response.edit_message(embed=self.embeds[self.index], view=self)


async def send_history(interaction: discord.Interaction, user_id: int) -> None:
    """Shared entry point: reply (ephemerally) with a user's transaction history."""
    db: Database = interaction.client.db  # type: ignore[attr-defined]
    guild = interaction.guild
    assert guild is not None
    rows = await db.get_transactions(guild.id, user_id)
    user_row = await db.get_user(guild.id, user_id)
    member = guild.get_member(user_id)
    name = member.display_name if member else f"user {user_id}"
    embeds = build_history_embeds(
        name, rows, user_row["balance_cents"] if user_row else None
    )
    view = HistoryPaginator(embeds)
    await interaction.response.send_message(embed=embeds[0], view=view, ephemeral=True)


class TxHistoryButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"mb:tx:(?P<user_id>[0-9]+)",
):
    """Persistent button that shows a user's transaction history.

    Survives bot restarts because state lives in the custom_id.
    """

    def __init__(self, user_id: int, label: str = "View transactions"):
        super().__init__(
            discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.secondary,
                custom_id=f"mb:tx:{user_id}",
            )
        )
        self.user_id = user_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["user_id"]), label=item.label or "View transactions")

    async def callback(self, interaction: discord.Interaction) -> None:
        await send_history(interaction, self.user_id)


# ---------------------------------------------------------------------------
# Deposit flow: pick a source withdrawal (or create one), then finalize.
# ---------------------------------------------------------------------------


class PendingDeposit:
    """Everything needed to finalize a deposit once a withdrawal is linked."""

    def __init__(
        self,
        amount_cents: int,
        justification: str,
        file_bytes: bytes,
        filename: str,
        is_image: bool,
    ):
        self.amount_cents = amount_cents
        self.justification = justification
        self.file_bytes = file_bytes
        self.filename = filename
        self.is_image = is_image

    def make_file(self) -> discord.File:
        return discord.File(io.BytesIO(self.file_bytes), filename=self.filename)


class WithdrawalPicker(discord.ui.View):
    """Ephemeral view shown after /deposit: select the withdrawal this money came from."""

    def __init__(self, pending: PendingDeposit, withdrawals: list, invoker_id: int):
        super().__init__(timeout=300)
        self.pending = pending
        self.invoker_id = invoker_id

        if withdrawals:
            options = [
                discord.SelectOption(
                    label=f"#{w['id']} — -{fmt(w['amount_cents'])}"[:100],
                    description=w["justification"][:100],
                    value=str(w["id"]),
                )
                for w in withdrawals[:25]
            ]
            select = discord.ui.Select(
                placeholder="Which withdrawal did this money come from?",
                options=options,
            )
            select.callback = self._on_select  # type: ignore[method-assign]
            self._select = select
            self.add_item(select)

        create = discord.ui.Button(
            label="Create a new linked withdrawal",
            style=discord.ButtonStyle.primary,
            emoji="🆕",
        )
        create.callback = self._on_create  # type: ignore[method-assign]
        self.add_item(create)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.invoker_id

    async def _on_select(self, interaction: discord.Interaction) -> None:
        withdrawal_id = int(self._select.values[0])
        cog = interaction.client.get_cog("Economy")  # type: ignore[attr-defined]
        await cog.finalize_deposit(interaction, self.pending, withdrawal_id)
        self.stop()

    async def _on_create(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(NewWithdrawalModal(self.pending))
        self.stop()


class NewWithdrawalModal(discord.ui.Modal, title="Create the source withdrawal"):
    """Offered when no matching withdrawal exists for an attempted deposit."""

    amount = discord.ui.TextInput(
        label="Withdrawal amount (dollars)", placeholder="20.00", max_length=15
    )
    justification = discord.ui.TextInput(
        label="What was it spent on?",
        placeholder="Bought a pokemon booster box",
        style=discord.TextStyle.paragraph,
        max_length=300,
    )

    def __init__(self, pending: PendingDeposit):
        super().__init__()
        self.pending = pending

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            amount_cents = to_cents(float(self.amount.value.replace("$", "").strip()))
        except ValueError:
            await interaction.response.send_message(
                "❌ That's not a valid dollar amount.", ephemeral=True
            )
            return
        if amount_cents <= 0:
            await interaction.response.send_message(
                "❌ The withdrawal amount must be positive.", ephemeral=True
            )
            return

        cog = interaction.client.get_cog("Economy")  # type: ignore[attr-defined]
        await cog.create_withdrawal_and_finalize(
            interaction, self.pending, amount_cents, str(self.justification.value)
        )


# ---------------------------------------------------------------------------
# Nuke confirmation
# ---------------------------------------------------------------------------


class NukeConfirm(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=60)
        self.owner_id = owner_id
        self.confirmed: bool | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    @discord.ui.button(label="💣 NUKE IT", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button):
        self.confirmed = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button):
        self.confirmed = False
        await interaction.response.edit_message(
            content="Nuke cancelled. The challenge lives on.", view=None
        )
        self.stop()
