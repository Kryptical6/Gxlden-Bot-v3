"""
cogs/reminders.py
Background task that checks for stale ticket conversations and sends reminders.

Runs every 30 minutes. Checks:
  - Client hasn't replied in config.client_no_reply_hours
  - Staff hasn't replied in config.staff_no_reply_hours

Each reminder fires once per silence window (client_reminded / staff_reminded flag).
The flag resets when the relevant party sends a new message (handled in tickets.py).
"""

import discord
from discord.ext import commands, tasks

import logging
from datetime import datetime, timezone, timedelta

from core import utils
from database import db

log = logging.getLogger(__name__)


def _hours_since(iso_str: str) -> float:
    """Return how many hours have passed since an ISO timestamp. Returns 0 if None."""
    if not iso_str:
        return 0.0
    try:
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return delta.total_seconds() / 3600
    except Exception:
        return 0.0


class Reminders(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.reminder_loop.start()

    def cog_unload(self):
        self.reminder_loop.cancel()

    @property
    def cfg(self):
        return self.bot.cfg

    @tasks.loop(minutes=30)
    async def reminder_loop(self):
        try:
            await self._check_reminders()
        except Exception as e:
            log.error("Reminder loop error: %s", e, exc_info=True)

    @reminder_loop.before_loop
    async def before_reminder_loop(self):
        await self.bot.wait_until_ready()

    async def _check_reminders(self):
        states = await db.get_all_reminder_states()
        if not states:
            return

        guild = self.bot.get_guild(self.cfg.guild_id)
        if not guild:
            return

        client_threshold = self.cfg.client_no_reply_hours
        staff_threshold  = self.cfg.staff_no_reply_hours

        for state in states:
            ticket_id = state["ticket_id"]

            # Load the ticket to check it's still open
            ticket = await db.get_ticket_by_id(ticket_id)
            if not ticket:
                continue
            if ticket["status"] in ("Closed", "Cancelled", "Completed"):
                continue

            channel = utils.get_channel(guild, ticket["channel_id"])
            if not channel:
                continue

            # ── Client hasn't replied ─────────────────────────────────────
            if not state["client_reminded"] and state["last_staff_message"]:
                hours = _hours_since(state["last_staff_message"])
                if hours >= client_threshold:
                    client_user = self.bot.get_user(ticket["user_id"])
                    if not client_user:
                        try:
                            client_user = await self.bot.fetch_user(ticket["user_id"])
                        except discord.NotFound:
                            pass

                    if client_user:
                        dm_embed = discord.Embed(
                            title="📬 Reminder — Commission Ticket",
                            description=(
                                f"You have an open commission ticket (**#{ticket_id}**) "
                                f"that has been waiting for your reply for over **{int(hours)} hours**.\n\n"
                                "Please reply to this bot to continue your commission."
                            ),
                            colour=utils.COLOUR_WARNING
                        )
                        await utils.safe_send_dm(client_user, embed=dm_embed)

                    # Also notify in ticket channel
                    try:
                        await channel.send(
                            embed=utils.embed_warning(
                                "⏰ Client Reminder Sent",
                                f"<@{ticket['user_id']}> hasn't replied in over {int(hours)} hours. "
                                "A reminder DM has been sent."
                            )
                        )
                    except discord.HTTPException:
                        pass

                    await db.set_client_reminded(ticket_id)
                    log.info("Client reminder sent for ticket %s", ticket_id)

            # ── Staff hasn't replied ──────────────────────────────────────
            if not state["staff_reminded"] and state["last_client_message"]:
                hours = _hours_since(state["last_client_message"])
                if hours >= staff_threshold:
                    try:
                        await channel.send(
                            embed=utils.embed_warning(
                                "⏰ Staff Action Needed",
                                f"The client (<@{ticket['user_id']}>) on ticket **#{ticket_id}** "
                                f"has been waiting for a reply for over **{int(hours)} hours**."
                            )
                        )
                    except discord.HTTPException:
                        pass

                    await db.set_staff_reminded(ticket_id)
                    log.info("Staff reminder sent for ticket %s", ticket_id)


async def setup(bot: commands.Bot):
    await bot.add_cog(Reminders(bot))
