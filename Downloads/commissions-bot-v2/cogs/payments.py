"""
cogs/payments.py
Payment state management for tickets.
Staff can update payment status and view the payment log.
"""

import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional

import logging

from core import utils
from database import db

log = logging.getLogger(__name__)


class Payments(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    def _is_staff(self, interaction: discord.Interaction) -> bool:
        return (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        )

    @app_commands.command(
        name="ticket-payment",
        description="[Staff] Update the payment status of a ticket."
    )
    @app_commands.describe(
        ticket_id="The ticket ID, e.g. 0042",
        status="New payment status",
        note="Optional note about this payment update"
    )
    @app_commands.choices(status=[
        app_commands.Choice(name=s, value=s) for s in utils.PAYMENT_STATUS_LIST
    ])
    async def ticket_payment(
        self,
        interaction: discord.Interaction,
        ticket_id: str,
        status: str,
        note: Optional[str] = None
    ):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."),
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", f"No ticket with ID `{ticket_id}`."),
                ephemeral=True
            )
            return

        old_status = ticket["payment_status"]
        await db.update_payment_status(
            ticket_id, status, interaction.user.id, utils.utcnow(), note
        )

        # Post update in the ticket channel if it still exists
        guild = interaction.guild
        channel = utils.get_channel(guild, ticket["channel_id"])
        if channel:
            e = discord.Embed(
                title="💳 Payment Status Updated",
                colour=utils.COLOUR_PRIMARY
            )
            e.add_field(name="Previous", value=old_status, inline=True)
            e.add_field(name="New Status", value=status, inline=True)
            e.add_field(name="Updated By", value=str(interaction.user), inline=True)
            if note:
                e.add_field(name="Note", value=note, inline=False)
            try:
                await channel.send(embed=e)
            except discord.HTTPException:
                pass

        # Log to mod/bot logs
        log_embed = utils.embed_log(
            f"💳 Payment Update — Ticket #{ticket_id}",
            [
                ("Ticket",   ticket_id,              True),
                ("From",     old_status,             True),
                ("To",       status,                 True),
                ("By",       str(interaction.user),  True),
                ("Note",     note or "None",         False),
            ]
        )
        await utils.log_to_channel(guild, self.cfg.channel("bot_logs"), log_embed)

        await interaction.followup.send(
            embed=utils.embed_success(
                "Payment Updated",
                f"Ticket `#{ticket_id}` payment status updated from **{old_status}** → **{status}**."
            ),
            ephemeral=True
        )

    @app_commands.command(
        name="payment-log",
        description="[Staff] View the payment history for a ticket."
    )
    @app_commands.describe(ticket_id="The ticket ID, e.g. 0042")
    async def payment_log(self, interaction: discord.Interaction, ticket_id: str):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."),
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", f"No ticket with ID `{ticket_id}`."),
                ephemeral=True
            )
            return

        log_entries = await db.get_payment_log(ticket_id)
        if not log_entries:
            await interaction.followup.send(
                embed=utils.embed_info("No Log", f"No payment history for ticket `#{ticket_id}`."),
                ephemeral=True
            )
            return

        e = discord.Embed(
            title=f"💳 Payment History — Ticket #{ticket_id}",
            colour=utils.COLOUR_NEUTRAL
        )
        for entry in log_entries:
            val = f"**{entry['old_status'] or 'N/A'} → {entry['new_status']}**\nBy <@{entry['updated_by']}>"
            if entry.get("note"):
                val += f"\n*{entry['note']}*"
            e.add_field(
                name=entry["updated_at"][:16].replace("T", " "),
                value=val,
                inline=False
            )

        await interaction.followup.send(embed=e, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Payments(bot))
