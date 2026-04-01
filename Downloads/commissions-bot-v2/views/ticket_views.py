"""
views/ticket_views.py
Persistent views for ticket interactions:
  - HireMeView: the "Start Commission" button in #hire-me
  - TermsView: accept terms before opening a ticket
  - TicketControlView: the pinned control panel inside a ticket channel
  - CompletionModal: staff completion prompt
  - CancelRequestView: client-side cancel request in DMs
  - StaffCancelApprovalView: staff approves/denies a client cancel request
  - ClientCancelApprovalView: client approves/denies a staff cancel request
"""

import discord
import logging
from core import utils
from database import db

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Commission form modal (shown after terms are accepted)
# ─────────────────────────────────────────────────────────────────────────────

class CommissionFormModal(discord.ui.Modal, title="Commission Request"):
    commission_type = discord.ui.TextInput(
        label="Commission Type",
        placeholder="e.g. GFX, UI design, scripting...",
        max_length=100
    )
    budget = discord.ui.TextInput(
        label="Budget",
        placeholder="e.g. $20–$40 USD",
        max_length=100
    )
    description = discord.ui.TextInput(
        label="Short Description",
        style=discord.TextStyle.paragraph,
        placeholder="Briefly describe what you need...",
        max_length=500
    )
    deadline = discord.ui.TextInput(
        label="Deadline",
        placeholder="e.g. 2 weeks, no rush, by 1st March...",
        max_length=100
    )
    references = discord.ui.TextInput(
        label="References / Links",
        style=discord.TextStyle.paragraph,
        placeholder="Paste any reference images, links, or examples here (optional).",
        required=False,
        max_length=500
    )
    payment_method = discord.ui.TextInput(
        label="Preferred Payment Method",
        placeholder="e.g. PayPal, Robux, Stripe...",
        max_length=100
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        # Delegate to the tickets cog to actually create the ticket
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.open_ticket(interaction, self)
        else:
            await interaction.followup.send(
                embed=utils.embed_error("Internal Error", "Ticket system unavailable. Please contact staff."),
                ephemeral=True
            )


# ─────────────────────────────────────────────────────────────────────────────
# Terms acceptance view
# ─────────────────────────────────────────────────────────────────────────────

class TermsView(discord.ui.View):
    def __init__(self, terms_version: str):
        super().__init__(timeout=300)
        self.terms_version = terms_version

    @discord.ui.button(label="Accept Terms", style=discord.ButtonStyle.success, emoji="📋")
    async def accept_terms(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        cfg = interaction.client.cfg

        await db.upsert_user_terms(interaction.user.id, cfg.terms_version, utils.utcnow())

        # Disable the button after accepting
        for item in self.children:
            item.disabled = True
        await interaction.message.edit(view=self)

        # Proceed to show the commission form
        await interaction.followup.send(
            embed=utils.embed_info(
                "Terms Accepted ✅",
                "Please fill in the commission form below."
            ),
            ephemeral=True
        )
        await interaction.followup.send_modal(CommissionFormModal())

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, emoji="✖")
    async def cancel_terms(self, interaction: discord.Interaction, button: discord.ui.Button):
        for item in self.children:
            item.disabled = True
        await interaction.message.edit(view=self)
        await interaction.response.send_message(
            embed=utils.embed_info("Cancelled", "No problem. You can start a commission any time."),
            ephemeral=True
        )
        self.stop()


# ─────────────────────────────────────────────────────────────────────────────
# #hire-me entry button
# ─────────────────────────────────────────────────────────────────────────────

class HireMeView(discord.ui.View):
    """Persistent. Posted once in #hire-me."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Start Commission",
        style=discord.ButtonStyle.primary,
        custom_id="ticket:start_commission",
        emoji="🎫"
    )
    async def start_commission(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        cfg = interaction.client.cfg
        guild = interaction.guild or interaction.client.get_guild(cfg.guild_id)
        member = guild.get_member(interaction.user.id) if guild else None

        if not member:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Could not verify your membership. Please try again."),
                ephemeral=True
            )
            return

        # Must be verified
        if not utils.has_role(member, cfg.role_newcomers):
            await interaction.followup.send(
                embed=utils.embed_warning(
                    "Not Verified",
                    "You must verify before opening a commission.\n"
                    "Head to **#verify** or check your DMs for the verification message."
                ),
                ephemeral=True
            )
            return

        # Commission ban check
        ban = await db.get_commission_ban(member.id)
        if ban:
            await interaction.followup.send(
                embed=utils.embed_error(
                    "Commission Banned",
                    f"You are currently banned from commissions.\n**Reason:** {ban.get('reason', 'No reason given')}"
                ),
                ephemeral=True
            )
            return

        # Existing open ticket check
        existing = await db.get_open_ticket_for_user(member.id)
        if existing:
            guild_obj = interaction.client.get_guild(cfg.guild_id)
            ch = utils.get_channel(guild_obj, existing["channel_id"]) if guild_obj else None
            mention = ch.mention if ch else f"#{existing['ticket_id']}"
            await interaction.followup.send(
                embed=utils.embed_warning(
                    "Ticket Already Open",
                    f"You already have an open ticket: {mention}\n"
                    "Please resolve it before opening a new one."
                ),
                ephemeral=True
            )
            return

        # Terms check
        user_row = await db.get_user(member.id)
        needs_terms = (
            not user_row or
            not user_row.get("terms_version") or
            user_row["terms_version"] != cfg.terms_version
        )

        if needs_terms:
            terms_ch = utils.get_channel(guild, cfg.channel("terms"))
            terms_link = terms_ch.mention if terms_ch else "#terms"
            view = TermsView(cfg.terms_version)
            await interaction.followup.send(
                embed=utils.embed_info(
                    "📋 Terms & Conditions",
                    f"Before opening a ticket, you must accept the current terms (v{cfg.terms_version}).\n\n"
                    f"Please read them in {terms_link} and then click **Accept Terms** below."
                ),
                view=view,
                ephemeral=True
            )
        else:
            # Terms already accepted — go straight to form
            await interaction.followup.send_modal(CommissionFormModal())


# ─────────────────────────────────────────────────────────────────────────────
# Ticket control panel (pinned in ticket channel)
# ─────────────────────────────────────────────────────────────────────────────

class CompletionModal(discord.ui.Modal, title="Mark Ticket as Completed"):
    completion_note = discord.ui.TextInput(
        label="Completion Note",
        style=discord.TextStyle.paragraph,
        placeholder="Brief summary of what was delivered...",
        max_length=500
    )
    final_amount = discord.ui.TextInput(
        label="Final Amount",
        placeholder="e.g. $35 USD, 1500 Robux, N/A...",
        max_length=100
    )
    proof = discord.ui.TextInput(
        label="Proof / Delivery Links",
        style=discord.TextStyle.paragraph,
        placeholder="Paste delivery links, screenshot URLs, or note 'Sent via DM'.",
        required=False,
        max_length=500
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.complete_ticket(interaction, self)
        else:
            await interaction.followup.send(
                embed=utils.embed_error("Internal Error", "Ticket system unavailable."),
                ephemeral=True
            )


class AddUserModal(discord.ui.Modal, title="Add User to Ticket"):
    user_id_input = discord.ui.TextInput(
        label="User ID",
        placeholder="Right-click a user → Copy ID, then paste it here.",
        max_length=25
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.add_user_to_ticket(interaction, self.user_id_input.value.strip())
        else:
            await interaction.followup.send(
                embed=utils.embed_error("Internal Error", "Ticket system unavailable."),
                ephemeral=True
            )


class CancelReasonModal(discord.ui.Modal, title="Request Cancellation"):
    reason = discord.ui.TextInput(
        label="Reason for Cancellation",
        style=discord.TextStyle.paragraph,
        placeholder="Please explain why you'd like to cancel...",
        max_length=300,
        required=False
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.request_cancellation(interaction, self.reason.value.strip())
        else:
            await interaction.followup.send(
                embed=utils.embed_error("Internal Error", "Ticket system unavailable."),
                ephemeral=True
            )


class TicketControlView(discord.ui.View):
    """
    Persistent. Pinned at the top of every ticket channel.
    Buttons are staff-gated except for 'Request Cancel'.
    """

    def __init__(self):
        super().__init__(timeout=None)

    def _is_staff(self, interaction: discord.Interaction) -> bool:
        cfg = interaction.client.cfg
        member = interaction.user
        if isinstance(member, discord.Member):
            return (
                utils.has_role(member, cfg.role_staff) or
                utils.has_role(member, cfg.role_owner)
            )
        return False

    @discord.ui.button(
        label="Close Ticket",
        style=discord.ButtonStyle.danger,
        custom_id="ticket:close",
        row=0,
        emoji="🔒"
    )
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can close tickets."),
                ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.close_ticket(interaction)

    @discord.ui.button(
        label="Mark Completed",
        style=discord.ButtonStyle.success,
        custom_id="ticket:complete",
        row=0,
        emoji="✅"
    )
    async def mark_completed(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can mark tickets as completed."),
                ephemeral=True
            )
            return
        await interaction.response.send_modal(CompletionModal())

    @discord.ui.button(
        label="Add User",
        style=discord.ButtonStyle.secondary,
        custom_id="ticket:add_user",
        row=0,
        emoji="➕"
    )
    async def add_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can add users to tickets."),
                ephemeral=True
            )
            return
        await interaction.response.send_modal(AddUserModal())

    @discord.ui.button(
        label="Request Cancel",
        style=discord.ButtonStyle.secondary,
        custom_id="ticket:request_cancel",
        row=1,
        emoji="❌"
    )
    async def request_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CancelReasonModal())

    @discord.ui.button(
        label="Get Transcript",
        style=discord.ButtonStyle.secondary,
        custom_id="ticket:transcript",
        row=1,
        emoji="📄"
    )
    async def get_transcript(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can retrieve transcripts."),
                ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.cogs.get("Transcripts")
        if cog:
            ticket = await db.get_ticket_by_channel(interaction.channel.id)
            if ticket:
                await cog.send_transcript(interaction, ticket["ticket_id"], ephemeral=True)
            else:
                await interaction.followup.send(
                    embed=utils.embed_error("Error", "Could not find ticket data for this channel."),
                    ephemeral=True
                )


# ─────────────────────────────────────────────────────────────────────────────
# Cancellation approval views
# ─────────────────────────────────────────────────────────────────────────────

class StaffCancelApprovalView(discord.ui.View):
    """
    Posted in the ticket channel when a CLIENT requests cancellation.
    Staff approve or deny.
    """

    def __init__(self, ticket_id: str):
        super().__init__(timeout=None)
        self.ticket_id = ticket_id
        # Encode ticket_id into custom_ids so this is restart-safe
        self.approve_btn.custom_id = f"cancel_staff:approve:{ticket_id}"
        self.deny_btn.custom_id = f"cancel_staff:deny:{ticket_id}"

    @discord.ui.button(label="Approve Cancellation", style=discord.ButtonStyle.danger, emoji="✅")
    async def approve_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can approve cancellations."),
                ephemeral=True
            )
            return
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.resolve_cancellation(interaction, self.ticket_id, approved=True)
        self._disable_all()
        await interaction.message.edit(view=self)

    @discord.ui.button(label="Deny Cancellation", style=discord.ButtonStyle.secondary, emoji="✖")
    async def deny_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can deny cancellations."),
                ephemeral=True
            )
            return
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.resolve_cancellation(interaction, self.ticket_id, approved=False)
        self._disable_all()
        await interaction.message.edit(view=self)

    def _is_staff(self, interaction: discord.Interaction) -> bool:
        cfg = interaction.client.cfg
        member = interaction.user
        if isinstance(member, discord.Member):
            return (
                utils.has_role(member, cfg.role_staff) or
                utils.has_role(member, cfg.role_owner)
            )
        return False

    def _disable_all(self):
        for item in self.children:
            item.disabled = True


class ClientCancelApprovalView(discord.ui.View):
    """
    Sent in DM to the client when STAFF requests cancellation.
    Client approves or denies.
    """

    def __init__(self, ticket_id: str):
        super().__init__(timeout=86400)  # 24h timeout — not stored, so not restart-safe. Acceptable for DM flows.
        self.ticket_id = ticket_id

    @discord.ui.button(label="Agree to Cancellation", style=discord.ButtonStyle.danger, emoji="✅")
    async def agree(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.resolve_cancellation(interaction, self.ticket_id, approved=True)
        self._disable_all()
        await interaction.message.edit(view=self)

    @discord.ui.button(label="Decline Cancellation", style=discord.ButtonStyle.secondary, emoji="✖")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Tickets")
        if cog:
            await cog.resolve_cancellation(interaction, self.ticket_id, approved=False)
        self._disable_all()
        await interaction.message.edit(view=self)

    def _disable_all(self):
        for item in self.children:
            item.disabled = True


# ─────────────────────────────────────────────────────────────────────────────
# Review prompt (sent to client after ticket completion)
# ─────────────────────────────────────────────────────────────────────────────

class ReviewPromptView(discord.ui.View):
    """Sent via DM to the client after completion. Not restart-safe by design (short-lived)."""

    def __init__(self, ticket_id: str):
        super().__init__(timeout=604800)  # 7 days
        self.ticket_id = ticket_id

    @discord.ui.button(label="Leave a Review", style=discord.ButtonStyle.primary, emoji="⭐")
    async def leave_review(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.cogs.get("Reviews")
        if cog:
            await cog.show_review_modal(interaction, self.ticket_id)
        else:
            await interaction.response.send_message(
                embed=utils.embed_error("Error", "Review system unavailable."),
                ephemeral=True
            )
        self._disable_all()
        await interaction.message.edit(view=self)

    @discord.ui.button(label="No Thanks", style=discord.ButtonStyle.secondary, emoji="✖")
    async def skip_review(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            embed=utils.embed_info("Noted", "No problem. Thank you for your commission!"),
            ephemeral=True
        )
        self._disable_all()
        await interaction.message.edit(view=self)

    def _disable_all(self):
        for item in self.children:
            item.disabled = True
