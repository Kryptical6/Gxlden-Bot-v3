"""
core/utils.py
Shared utilities: embed builders, role/channel helpers, formatting.
"""

import discord
import logging
from datetime import datetime, timezone
from typing import Optional

log = logging.getLogger(__name__)

# ── Colour palette ────────────────────────────────────────────────────────────
COLOUR_PRIMARY  = 0x5865F2   # Discord blurple — general info
COLOUR_SUCCESS  = 0x57F287   # Green — completed / approved
COLOUR_WARNING  = 0xFEE75C   # Yellow — pending / waiting
COLOUR_DANGER   = 0xED4245   # Red — error / banned / denied
COLOUR_NEUTRAL  = 0x2B2D31   # Dark — transcripts / logs
COLOUR_MUTED    = 0x99AAB5   # Grey — secondary info

SUPPRESS_PREFIX = "££"


def utcnow() -> str:
    """Return current UTC time as ISO string."""
    return datetime.now(timezone.utc).isoformat()


def fmt_dt(iso: Optional[str]) -> str:
    """Format an ISO timestamp for display, or return 'N/A'."""
    if not iso:
        return "N/A"
    try:
        dt = datetime.fromisoformat(iso)
        return discord.utils.format_dt(dt, style="f")
    except Exception:
        return iso


def is_suppressed(content: str) -> bool:
    """Return True if the message should NOT be mirrored to the client."""
    return content.startswith(SUPPRESS_PREFIX)


# ── Embed builders ────────────────────────────────────────────────────────────

def embed_info(title: str, description: str = "", colour: int = COLOUR_PRIMARY) -> discord.Embed:
    e = discord.Embed(title=title, description=description, colour=colour)
    e.timestamp = datetime.now(timezone.utc)
    return e


def embed_success(title: str, description: str = "") -> discord.Embed:
    return embed_info(title, description, COLOUR_SUCCESS)


def embed_warning(title: str, description: str = "") -> discord.Embed:
    return embed_info(title, description, COLOUR_WARNING)


def embed_error(title: str, description: str = "") -> discord.Embed:
    return embed_info(title, description, COLOUR_DANGER)


def embed_log(title: str, fields: list, colour: int = COLOUR_NEUTRAL) -> discord.Embed:
    """Build a structured log embed from a list of (name, value, inline) tuples."""
    e = discord.Embed(title=title, colour=colour)
    e.timestamp = datetime.now(timezone.utc)
    for name, value, inline in fields:
        e.add_field(name=name, value=str(value) if value else "N/A", inline=inline)
    return e


# ── Guild helpers ─────────────────────────────────────────────────────────────

def get_role(guild: discord.Guild, role_id: int) -> Optional[discord.Role]:
    return guild.get_role(role_id)


def get_channel(guild: discord.Guild, channel_id: int) -> Optional[discord.TextChannel]:
    return guild.get_channel(channel_id)


def has_role(member: discord.Member, role_id: int) -> bool:
    return any(r.id == role_id for r in member.roles)


async def safe_send_dm(user: discord.User | discord.Member, **kwargs) -> bool:
    """
    Try to send a DM. Returns True on success, False if DMs are closed.
    Caller is responsible for any fallback logic.
    """
    try:
        await user.send(**kwargs)
        return True
    except (discord.Forbidden, discord.HTTPException) as e:
        log.warning("Could not DM user %s: %s", user.id, e)
        return False


async def log_to_channel(
    guild: discord.Guild,
    channel_id: int,
    embed: discord.Embed,
    file: Optional[discord.File] = None
) -> Optional[discord.Message]:
    """Post an embed (and optional file) to a log channel. Silently fails if channel missing."""
    channel = get_channel(guild, channel_id)
    if not channel:
        log.warning("Log channel %s not found in guild", channel_id)
        return None
    try:
        if file:
            return await channel.send(embed=embed, file=file)
        return await channel.send(embed=embed)
    except discord.HTTPException as e:
        log.error("Failed to post to log channel %s: %s", channel_id, e)
        return None


# ── Ticket formatting ─────────────────────────────────────────────────────────

STATUS_COLOURS = {
    "Open":             COLOUR_SUCCESS,
    "Waiting":          COLOUR_WARNING,
    "Completed":        COLOUR_PRIMARY,
    "Cancel Requested": COLOUR_WARNING,
    "Cancelled":        COLOUR_DANGER,
    "Closed":           COLOUR_MUTED,
}

PAYMENT_STATUS_LIST = [
    "Not Discussed",
    "Quote Sent",
    "Awaiting Payment",
    "Partially Paid",
    "Paid",
    "Refunded",
    "Cancelled",
]

TICKET_STATUS_LIST = [
    "Open",
    "Waiting",
    "Completed",
    "Cancel Requested",
    "Cancelled",
    "Closed",
]


def build_ticket_panel(ticket: dict, client: discord.Member | discord.User) -> discord.Embed:
    """Build the pinned info panel embed for a ticket channel."""
    colour = STATUS_COLOURS.get(ticket["status"], COLOUR_PRIMARY)
    e = discord.Embed(
        title=f"🎫 Ticket #{ticket['ticket_id']}",
        colour=colour
    )
    e.add_field(name="Client",          value=f"<@{ticket['user_id']}> (`{ticket['user_id']}`)", inline=True)
    e.add_field(name="Status",          value=ticket["status"],           inline=True)
    e.add_field(name="Payment Status",  value=ticket["payment_status"],   inline=True)
    e.add_field(name="Opened",          value=fmt_dt(ticket["opened_at"]), inline=True)
    e.add_field(name="Terms Accepted",  value=f"v{ticket['terms_version']}" if ticket.get("terms_version") else "No", inline=True)
    e.add_field(name="\u200b",          value="\u200b",                   inline=True)
    e.add_field(name="Commission Type", value=ticket.get("commission_type") or "N/A", inline=True)
    e.add_field(name="Budget",          value=ticket.get("budget") or "N/A",          inline=True)
    e.add_field(name="Deadline",        value=ticket.get("deadline") or "N/A",        inline=True)
    e.add_field(name="Payment Method",  value=ticket.get("payment_method") or "N/A",  inline=True)
    e.add_field(name="Description",     value=ticket.get("description") or "N/A",     inline=False)
    if ticket.get("references"):
        e.add_field(name="References",  value=ticket["references"], inline=False)
    e.set_footer(text=f"Ticket ID: {ticket['ticket_id']}")
    return e
