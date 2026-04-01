"""
cogs/transcripts.py
Generates HTML transcripts and provides retrieval commands.
"""

import discord
from discord.ext import commands
from discord import app_commands

import json
import logging
from datetime import datetime, timezone

from core import utils
from database import db

log = logging.getLogger(__name__)


def _stars_html(n: int) -> str:
    n = max(1, min(5, n))
    return "★" * n + "☆" * (5 - n)


def _build_html_transcript(ticket: dict, messages: list, participants: list) -> str:
    """Render an HTML transcript for a ticket."""

    def esc(s):
        if not s:
            return ""
        return (
            str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    # Header metadata
    opened   = ticket.get("opened_at", "N/A")
    closed   = ticket.get("closed_at", "N/A")
    status   = ticket.get("status", "N/A")
    pay_st   = ticket.get("payment_status", "N/A")
    has_proof = "Yes" if ticket.get("completion_proof") else "No"
    t_id     = ticket.get("ticket_id", "?")
    client   = ticket.get("user_id", "?")

    participant_ids = ", ".join(str(p["user_id"]) for p in participants) if participants else str(client)

    rows_html = ""
    for msg in messages:
        direction  = msg.get("direction", "")
        suppressed = msg.get("suppressed", 0)
        content    = esc(msg.get("content", ""))
        sent_at    = msg.get("sent_at", "")
        user_id    = msg.get("user_id", "")

        badge = "CLIENT" if direction == "inbound" else "STAFF"
        badge_class = "badge-client" if direction == "inbound" else "badge-staff"
        if suppressed:
            badge = "STAFF (INTERNAL)"
            badge_class = "badge-internal"

        # Attachments
        att_html = ""
        try:
            atts = json.loads(msg.get("attachments") or "[]")
            for att in atts:
                att_html += f'<a href="{esc(att["url"])}" target="_blank">📎 {esc(att["filename"])}</a> '
        except Exception:
            pass

        rows_html += f"""
        <tr class="{'suppressed' if suppressed else ''}">
            <td class="ts">{esc(sent_at[:19].replace("T", " "))}</td>
            <td><span class="badge {badge_class}">{badge}</span></td>
            <td class="uid">{esc(str(user_id))}</td>
            <td class="msg">{content}{(' <span class="atts">' + att_html + '</span>') if att_html else ''}</td>
        </tr>
        """

    completion_section = ""
    if ticket.get("completion_note"):
        completion_section = f"""
        <div class="section">
            <h2>Completion</h2>
            <table class="meta">
                <tr><th>Note</th><td>{esc(ticket['completion_note'])}</td></tr>
                <tr><th>Final Amount</th><td>{esc(ticket.get('final_amount') or 'N/A')}</td></tr>
                <tr><th>Proof</th><td>{esc(ticket.get('completion_proof') or 'N/A')}</td></tr>
            </table>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Ticket #{esc(t_id)} Transcript</title>
<style>
  body {{ font-family: 'Segoe UI', sans-serif; background: #1e1e2e; color: #cdd6f4; margin: 0; padding: 20px; }}
  h1 {{ color: #89b4fa; border-bottom: 2px solid #313244; padding-bottom: 8px; }}
  h2 {{ color: #a6e3a1; margin-top: 30px; }}
  .section {{ background: #24273a; border-radius: 8px; padding: 16px; margin: 16px 0; }}
  table {{ width: 100%; border-collapse: collapse; }}
  table.meta th {{ text-align: left; color: #a6adc8; width: 180px; padding: 4px 8px; }}
  table.meta td {{ padding: 4px 8px; }}
  table.msgs th {{ background: #313244; padding: 8px; text-align: left; color: #a6adc8; }}
  table.msgs td {{ padding: 8px; border-bottom: 1px solid #313244; vertical-align: top; }}
  .badge {{ padding: 2px 8px; border-radius: 12px; font-size: 11px; font-weight: bold; }}
  .badge-client {{ background: #89b4fa; color: #1e1e2e; }}
  .badge-staff  {{ background: #a6e3a1; color: #1e1e2e; }}
  .badge-internal {{ background: #f38ba8; color: #1e1e2e; }}
  .ts  {{ white-space: nowrap; font-size: 12px; color: #6c7086; width: 160px; }}
  .uid {{ font-size: 11px; color: #6c7086; width: 120px; }}
  .msg {{ word-break: break-word; }}
  .atts {{ font-size: 12px; color: #89dceb; }}
  tr.suppressed {{ opacity: 0.5; }}
  a {{ color: #89dceb; }}
</style>
</head>
<body>
<h1>📄 Ticket #{esc(t_id)} — Transcript</h1>

<div class="section">
  <table class="meta">
    <tr><th>Ticket ID</th>         <td>{esc(t_id)}</td></tr>
    <tr><th>Client (User ID)</th>  <td>{esc(str(client))}</td></tr>
    <tr><th>Participants</th>      <td>{esc(participant_ids)}</td></tr>
    <tr><th>Opened</th>            <td>{esc(str(opened)[:19].replace("T"," "))}</td></tr>
    <tr><th>Closed</th>            <td>{esc(str(closed)[:19].replace("T"," ")) if closed else 'N/A'}</td></tr>
    <tr><th>Final Status</th>      <td>{esc(status)}</td></tr>
    <tr><th>Payment Status</th>    <td>{esc(pay_st)}</td></tr>
    <tr><th>Completion Proof</th>  <td>{esc(has_proof)}</td></tr>
    <tr><th>Commission Type</th>   <td>{esc(ticket.get('commission_type',''))}</td></tr>
    <tr><th>Budget</th>            <td>{esc(ticket.get('budget',''))}</td></tr>
    <tr><th>Final Amount</th>      <td>{esc(ticket.get('final_amount','') or 'N/A')}</td></tr>
    <tr><th>Terms Version</th>     <td>{esc(ticket.get('terms_version',''))}</td></tr>
  </table>
</div>

{completion_section}

<div class="section">
  <h2>Messages</h2>
  <table class="msgs">
    <tr>
      <th>Timestamp (UTC)</th>
      <th>From</th>
      <th>User ID</th>
      <th>Content</th>
    </tr>
    {rows_html if rows_html else '<tr><td colspan="4" style="color:#6c7086">No messages recorded.</td></tr>'}
  </table>
  <p style="font-size:11px;color:#6c7086;">
    Rows marked with red badge are internal staff-only messages (££ prefix) and were not sent to the client.
  </p>
</div>

<footer style="margin-top:40px;font-size:11px;color:#6c7086;">
  Generated by Commission Bot • {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}
</footer>
</body>
</html>"""


class Transcripts(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    async def generate_and_post(self, ticket_id: str) -> None:
        """Generate HTML transcript and post to #ticket-transcripts."""
        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            log.error("generate_and_post: ticket %s not found", ticket_id)
            return

        messages     = await db.get_messages(ticket_id)
        participants = await db.get_participants(ticket_id)

        html = _build_html_transcript(ticket, messages, participants)
        filename = f"transcript-{ticket_id}.html"

        guild = self.bot.get_guild(self.cfg.guild_id)
        if not guild:
            return

        # Build summary embed
        summary = discord.Embed(
            title=f"📄 Transcript — Ticket #{ticket_id}",
            colour=utils.COLOUR_NEUTRAL
        )
        summary.add_field(name="Client",         value=f"<@{ticket['user_id']}> (`{ticket['user_id']}`)", inline=True)
        summary.add_field(name="Status",         value=ticket["status"],          inline=True)
        summary.add_field(name="Payment",        value=ticket["payment_status"],  inline=True)
        summary.add_field(name="Opened",         value=utils.fmt_dt(ticket["opened_at"]),  inline=True)
        summary.add_field(name="Closed",         value=utils.fmt_dt(ticket.get("closed_at")), inline=True)
        summary.add_field(name="Messages Logged",value=str(len(messages)),        inline=True)
        if ticket.get("final_amount"):
            summary.add_field(name="Final Amount", value=ticket["final_amount"], inline=True)
        summary.set_footer(text=f"Ticket ID: {ticket_id}")

        file = discord.File(
            fp=__import__("io").BytesIO(html.encode("utf-8")),
            filename=filename
        )

        channel = utils.get_channel(guild, self.cfg.channel("ticket_transcripts"))
        if channel:
            try:
                msg = await channel.send(embed=summary, file=file)
                await db.update_ticket_transcript_msg(ticket_id, msg.id)
            except discord.HTTPException as e:
                log.error("Failed to post transcript: %s", e)

        # Also post a summary line to #ticket-logs
        log_embed = utils.embed_log(
            f"🔒 Ticket #{ticket_id} Closed",
            [
                ("Client",  f"<@{ticket['user_id']}>",   True),
                ("Status",  ticket["status"],             True),
                ("Payment", ticket["payment_status"],     True),
                ("Opened",  utils.fmt_dt(ticket["opened_at"]),         True),
                ("Closed",  utils.fmt_dt(ticket.get("closed_at")),     True),
                ("Proof",   "Yes" if ticket.get("completion_proof") else "No", True),
            ]
        )
        await utils.log_to_channel(guild, self.cfg.channel("ticket_logs"), log_embed)

    async def send_transcript(self, interaction: discord.Interaction, ticket_id: str, ephemeral: bool = False) -> None:
        """Send transcript directly in response to an interaction."""
        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", f"No ticket with ID `{ticket_id}`."),
                ephemeral=True
            )
            return

        messages     = await db.get_messages(ticket_id)
        participants = await db.get_participants(ticket_id)

        html = _build_html_transcript(ticket, messages, participants)
        filename = f"transcript-{ticket_id}.html"

        file = discord.File(
            fp=__import__("io").BytesIO(html.encode("utf-8")),
            filename=filename
        )

        summary = discord.Embed(
            title=f"📄 Transcript — Ticket #{ticket_id}",
            colour=utils.COLOUR_NEUTRAL
        )
        summary.add_field(name="Client",          value=f"<@{ticket['user_id']}>", inline=True)
        summary.add_field(name="Status",          value=ticket["status"],           inline=True)
        summary.add_field(name="Messages Logged", value=str(len(messages)),         inline=True)

        await interaction.followup.send(embed=summary, file=file, ephemeral=ephemeral)

    # ── Slash commands ────────────────────────────────────────────────────────

    @app_commands.command(name="transcript", description="[Staff] Retrieve a ticket transcript.")
    @app_commands.describe(ticket_id="Ticket ID, e.g. 0042")
    async def transcript_by_id(self, interaction: discord.Interaction, ticket_id: str):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        await self.send_transcript(interaction, ticket_id, ephemeral=True)

    @app_commands.command(name="transcripts-for", description="[Staff] List all transcripts for a user.")
    @app_commands.describe(user="The user to look up")
    async def transcripts_for_user(self, interaction: discord.Interaction, user: discord.Member):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        tickets = await db.get_tickets_by_user(user.id)

        if not tickets:
            await interaction.followup.send(
                embed=utils.embed_info("No Tickets", f"No tickets found for {user}."),
                ephemeral=True
            )
            return

        e = discord.Embed(
            title=f"Tickets for {user}",
            colour=utils.COLOUR_NEUTRAL
        )
        for t in tickets[:15]:  # Discord embed cap — show last 15
            e.add_field(
                name=f"#{t['ticket_id']} — {t['status']}",
                value=f"Opened: {utils.fmt_dt(t['opened_at'])} | Payment: {t['payment_status']}",
                inline=False
            )

        e.set_footer(text="Use /transcript <id> to get the full file for any ticket.")
        await interaction.followup.send(embed=e, ephemeral=True)

    @app_commands.command(name="recent-tickets", description="[Staff] List recent tickets.")
    @app_commands.describe(count="How many tickets to show (max 15)")
    async def recent_tickets(self, interaction: discord.Interaction, count: int = 10):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        count = min(count, 15)
        await interaction.response.defer(ephemeral=True)
        tickets = await db.get_recent_tickets(count)

        if not tickets:
            await interaction.followup.send(
                embed=utils.embed_info("No Tickets", "No tickets found."), ephemeral=True
            )
            return

        e = discord.Embed(title=f"Last {len(tickets)} Tickets", colour=utils.COLOUR_NEUTRAL)
        for t in tickets:
            e.add_field(
                name=f"#{t['ticket_id']} — {t['status']}",
                value=f"<@{t['user_id']}> | {utils.fmt_dt(t['opened_at'])} | {t['payment_status']}",
                inline=False
            )
        await interaction.followup.send(embed=e, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Transcripts(bot))
