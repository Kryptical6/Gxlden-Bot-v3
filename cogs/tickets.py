"""
cogs/tickets.py
Core ticket system:
  - open_ticket: called from CommissionFormModal
  - on_message: inbound DM mirroring + outbound channel mirroring
  - close_ticket, complete_ticket, request_cancellation, resolve_cancellation
  - add_user_to_ticket
  - /ticket-status, /ticket-close (slash backups)
"""

import asyncio
import discord
from discord.ext import commands
from discord import app_commands

import logging
from datetime import datetime, timezone

from core import utils
from database import db
from views.ticket_views import (
    TicketControlView, HireMeView, StaffCancelApprovalView,
    ClientCancelApprovalView, ReviewPromptView
)

log = logging.getLogger(__name__)

SUPPRESS_PREFIX = "££"


class Tickets(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    # ── Setup: post #hire-me entry embed ─────────────────────────────────────

    @app_commands.command(
        name="setup-hireme",
        description="[Staff] Post the commission entry embed in #hire-me."
    )
    async def setup_hireme(self, interaction: discord.Interaction):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        channel = utils.get_channel(interaction.guild, self.cfg.channel("hire_me"))
        if not channel:
            await interaction.response.send_message(
                embed=utils.embed_error("Config Error", "Could not find #hire-me channel."), ephemeral=True
            )
            return

        embed = discord.Embed(
            title="🎫 Commission a Service",
            description=(
                "Ready to commission? Click the button below to get started.\n\n"
                "**Before opening a ticket:**\n"
                "• Make sure you've read **#rules** and **#terms**\n"
                "• Have a rough idea of your budget and what you need\n"
                "• You must be verified to open a ticket\n\n"
                "Once you start, you'll be asked to accept our terms and fill in a short form."
            ),
            colour=utils.COLOUR_PRIMARY
        )

        await channel.send(embed=embed, view=HireMeView())
        await interaction.response.send_message(
            embed=utils.embed_success("Done", f"Entry embed posted in {channel.mention}."),
            ephemeral=True
        )

    # ── Ticket creation (called from CommissionFormModal.on_submit) ───────────

    async def open_ticket(self, interaction: discord.Interaction, form):
        """
        Called after the commission form is submitted.
        Creates the ticket channel, stores everything in the DB.
        """
        guild = self.bot.get_guild(self.cfg.guild_id)
        if not guild:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Could not find the server."), ephemeral=True
            )
            return

        member = guild.get_member(interaction.user.id)
        if not member:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Could not find your member data."), ephemeral=True
            )
            return

        # Final pre-creation checks (race condition guard)
        existing = await db.get_open_ticket_for_user(member.id)
        if existing:
            await interaction.followup.send(
                embed=utils.embed_warning(
                    "Already Open",
                    "You opened a ticket while this form was open. Please use your existing ticket."
                ),
                ephemeral=True
            )
            return

        ban = await db.get_commission_ban(member.id)
        if ban:
            await interaction.followup.send(
                embed=utils.embed_error("Commission Banned", "You are banned from commissions."),
                ephemeral=True
            )
            return

        ticket_id = await db.next_ticket_id()
        category = guild.get_channel(self.cfg.category_tickets)

        # Create the ticket channel
        safe_name = member.name.lower().replace(" ", "-")[:20]
        channel_name = f"ticket-{safe_name}-{ticket_id}"

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        staff_role = utils.get_role(guild, self.cfg.role_staff)
        owner_role = utils.get_role(guild, self.cfg.role_owner)
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        if owner_role:
            overwrites[owner_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        try:
            channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                reason=f"Commission ticket #{ticket_id} for {member}"
            )
        except discord.HTTPException as e:
            log.error("Failed to create ticket channel: %s", e)
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Failed to create ticket channel. Please contact staff."),
                ephemeral=True
            )
            return

        # Get accepted terms version
        user_row = await db.get_user(member.id)
        terms_ver = user_row["terms_version"] if user_row else self.cfg.terms_version
        opened_at = utils.utcnow()

        # Store ticket in DB
        ticket = {
            "ticket_id":       ticket_id,
            "channel_id":      channel.id,
            "user_id":         member.id,
            "status":          "Open",
            "opened_at":       opened_at,
            "commission_type": form.commission_type.value,
            "budget":          form.budget.value,
            "description":     form.description.value,
            "deadline":        form.deadline.value,
            "references":      form.references.value or None,
            "payment_method":  form.payment_method.value,
            "terms_version":   terms_ver,
        }
        await db.create_ticket(ticket)
        await db.add_participant(ticket_id, member.id, self.bot.user.id, opened_at)
        await db.init_reminder_state(ticket_id)

        # Post pinned info panel + controls
        panel_embed = utils.build_ticket_panel(ticket, member)
        control_view = TicketControlView()
        panel_msg = await channel.send(embed=panel_embed, view=control_view)
        try:
            await panel_msg.pin()
        except discord.HTTPException:
            pass  # Pinning failure is non-critical

        # Log to #ticket-logs
        log_embed = utils.embed_log(
            f"🎫 Ticket #{ticket_id} Opened",
            [
                ("Client",  f"{member} (`{member.id}`)",  True),
                ("Channel", channel.mention,               True),
                ("Type",    form.commission_type.value,    True),
                ("Budget",  form.budget.value,             True),
            ],
            colour=utils.COLOUR_SUCCESS
        )
        await utils.log_to_channel(guild, self.cfg.channel("ticket_logs"), log_embed)

        # DM the client a confirmation
        dm_embed = discord.Embed(
            title=f"✅ Ticket #{ticket_id} Opened",
            description=(
                "Your commission ticket has been opened! Staff will review it shortly.\n\n"
                "**You can message me (this bot) directly here in DMs** and your messages "
                "will be forwarded to the ticket channel.\n\n"
                "Please be patient — we'll be in touch soon."
            ),
            colour=utils.COLOUR_SUCCESS
        )
        await utils.safe_send_dm(member, embed=dm_embed)

        await interaction.followup.send(
            embed=utils.embed_success(
                f"Ticket #{ticket_id} Created",
                "Your commission has been submitted! Check your DMs for details."
            ),
            ephemeral=True
        )

        log.info("Ticket %s opened for user %s", ticket_id, member.id)

    # ── Message mirroring ─────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        # INBOUND: DM → ticket channel
        if isinstance(message.channel, discord.DMChannel):
            await self._handle_inbound(message)
            return

        # OUTBOUND: ticket channel → client DM
        if (
            isinstance(message.channel, discord.TextChannel) and
            message.channel.category_id == self.cfg.category_tickets
        ):
            await self._handle_outbound(message)

    async def _handle_inbound(self, message: discord.Message):
        """User DM → ticket channel."""
        ticket = await db.get_open_ticket_for_user(message.author.id)
        if not ticket:
            return  # No active ticket for this user — ignore DM

        guild = self.bot.get_guild(self.cfg.guild_id)
        if not guild:
            return

        channel = utils.get_channel(guild, ticket["channel_id"])
        if not channel:
            log.warning("Ticket %s channel %s not found", ticket["ticket_id"], ticket["channel_id"])
            return

        # Build the forwarded message
        attachments = [{"url": a.url, "filename": a.filename} for a in message.attachments]
        content = message.content or ""

        # Format display in the ticket channel
        display = f"**{message.author}** (`{message.author.id}`):\n{content}" if content else f"**{message.author}**:"

        files = []
        for att in message.attachments:
            try:
                files.append(await att.to_file())
            except Exception:
                pass

        try:
            if files:
                sent = await channel.send(content=display, files=files)
            else:
                sent = await channel.send(content=display)
        except discord.HTTPException as e:
            log.error("Failed to mirror inbound message to channel: %s", e)
            return

        # Store in DB
        await db.log_message(
            ticket_id=ticket["ticket_id"],
            user_id=message.author.id,
            direction="inbound",
            content=content,
            attachments=attachments,
            sent_at=utils.utcnow(),
            discord_message_id=message.id,
        )
        await db.update_reminder_last_client(ticket["ticket_id"], utils.utcnow())

    async def _handle_outbound(self, message: discord.Message):
        """Staff message in ticket channel → client DM."""
        ticket = await db.get_ticket_by_channel(message.channel.id)
        if not ticket:
            return
        if ticket["status"] in ("Closed", "Cancelled"):
            return

        content = message.content or ""
        suppressed = utils.is_suppressed(content)

        # Strip the suppress prefix before storing/displaying
        display_content = content[len(utils.SUPPRESS_PREFIX):].strip() if suppressed else content

        attachments = [{"url": a.url, "filename": a.filename} for a in message.attachments]

        # Store the message regardless of suppression
        await db.log_message(
            ticket_id=ticket["ticket_id"],
            user_id=message.author.id,
            direction="outbound",
            content=display_content,
            attachments=attachments,
            sent_at=utils.utcnow(),
            discord_message_id=message.id,
            suppressed=suppressed,
        )

        if suppressed:
            return  # Do not forward to client

        # Forward to the primary client
        guild = self.bot.get_guild(self.cfg.guild_id)
        client_user = self.bot.get_user(ticket["user_id"])
        if not client_user:
            try:
                client_user = await self.bot.fetch_user(ticket["user_id"])
            except discord.NotFound:
                pass

        if not client_user:
            log.warning("Could not find client user %s for ticket %s", ticket["user_id"], ticket["ticket_id"])
            return

        dm_text = f"**{message.author.display_name}:**\n{display_content}" if display_content else f"**{message.author.display_name}:**"

        files = []
        for att in message.attachments:
            try:
                files.append(await att.to_file())
            except Exception:
                pass

        success = False
        try:
            if files:
                await client_user.send(dm_text, files=files)
            else:
                await client_user.send(dm_text)
            success = True
        except (discord.Forbidden, discord.HTTPException) as e:
            log.warning("Could not DM client %s: %s", client_user.id, e)

        if not success:
            try:
                await message.channel.send(
                    embed=utils.embed_warning(
                        "⚠️ DM Delivery Failed",
                        f"Could not deliver this message to <@{ticket['user_id']}>. "
                        "Their DMs may be closed."
                    )
                )
            except discord.HTTPException:
                pass

        await db.update_reminder_last_staff(ticket["ticket_id"], utils.utcnow())

    # ── Close ticket ──────────────────────────────────────────────────────────

    async def close_ticket(self, interaction: discord.Interaction):
        """Called from TicketControlView.close_ticket or /ticket-close."""
        ticket = await db.get_ticket_by_channel(interaction.channel.id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "No ticket found for this channel."), ephemeral=True
            )
            return

        if ticket["status"] == "Closed":
            await interaction.followup.send(
                embed=utils.embed_info("Already Closed", "This ticket is already closed."), ephemeral=True
            )
            return

        await self._do_close_ticket(ticket, interaction.user, interaction.guild)
        await interaction.followup.send(
            embed=utils.embed_success("Closing", "Ticket is being closed and transcript generated..."),
            ephemeral=True
        )

    async def _do_close_ticket(self, ticket: dict, closed_by, guild: discord.Guild):
        """
        Full close sequence:
        1. Update DB status
        2. Generate and post transcript
        3. DM the client
        4. Rename + lock channel
        5. Schedule deletion
        """
        ticket_id = ticket["ticket_id"]
        closed_at = utils.utcnow()

        await db.update_ticket_status(ticket_id, "Closed", closed_by.id, closed_at=closed_at)

        # Generate transcript
        transcripts_cog = self.bot.cogs.get("Transcripts")
        if transcripts_cog:
            await transcripts_cog.generate_and_post(ticket_id)

        # DM client
        client_user = self.bot.get_user(ticket["user_id"])
        if not client_user:
            try:
                client_user = await self.bot.fetch_user(ticket["user_id"])
            except discord.NotFound:
                pass

        if client_user:
            dm_embed = discord.Embed(
                title=f"🔒 Ticket #{ticket_id} Closed",
                description=(
                    "Your commission ticket has been closed.\n"
                    "A transcript has been saved for your records.\n\n"
                    "If you have any questions, please open a new ticket."
                ),
                colour=utils.COLOUR_MUTED
            )
            await utils.safe_send_dm(client_user, embed=dm_embed)

        # Clean up reminder state
        await db.delete_reminder_state(ticket_id)

        # Rename and lock the channel
        channel = utils.get_channel(guild, ticket["channel_id"])
        if channel:
            try:
                await channel.edit(
                    name=f"closed-{ticket_id}",
                    overwrites={
                        guild.default_role: discord.PermissionOverwrite(view_channel=False),
                        guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True),
                        utils.get_role(guild, self.cfg.role_staff): discord.PermissionOverwrite(
                            view_channel=True, send_messages=False
                        ),
                        utils.get_role(guild, self.cfg.role_owner): discord.PermissionOverwrite(
                            view_channel=True, send_messages=False
                        ),
                    }
                )
                await channel.send(
                    embed=utils.embed_info(
                        "🔒 Ticket Closed",
                        f"This ticket has been closed by **{closed_by}**.\n"
                        f"The channel will be deleted in {self.cfg.ticket_delete_delay_minutes} minutes."
                    )
                )
            except discord.HTTPException as e:
                log.error("Failed to rename/lock ticket channel: %s", e)

            # Schedule deletion
            asyncio.create_task(self._delete_channel_after(channel, self.cfg.ticket_delete_delay_minutes * 60))

    async def _delete_channel_after(self, channel: discord.TextChannel, delay_seconds: int):
        await asyncio.sleep(delay_seconds)
        try:
            await channel.delete(reason="Ticket closed — auto-delete after delay")
        except discord.HTTPException as e:
            log.error("Failed to delete ticket channel %s: %s", channel.id, e)

    # ── Complete ticket ───────────────────────────────────────────────────────

    async def complete_ticket(self, interaction: discord.Interaction, form):
        """Called from CompletionModal."""
        ticket = await db.get_ticket_by_channel(interaction.channel.id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "No ticket data found for this channel."), ephemeral=True
            )
            return

        if ticket["status"] in ("Closed", "Cancelled"):
            await interaction.followup.send(
                embed=utils.embed_error("Error", "This ticket is already closed or cancelled."), ephemeral=True
            )
            return

        await db.update_ticket_status(ticket["ticket_id"], "Completed", interaction.user.id)
        await db.update_ticket_completion(
            ticket["ticket_id"],
            note=form.completion_note.value,
            proof=form.proof.value or None,
            final_amount=form.final_amount.value
        )

        # Post completion summary in ticket channel
        comp_embed = discord.Embed(
            title="✅ Ticket Marked as Completed",
            colour=utils.COLOUR_SUCCESS
        )
        comp_embed.add_field(name="Completed By",    value=str(interaction.user), inline=True)
        comp_embed.add_field(name="Final Amount",    value=form.final_amount.value or "N/A", inline=True)
        comp_embed.add_field(name="Completion Note", value=form.completion_note.value, inline=False)
        if form.proof.value:
            comp_embed.add_field(name="Delivery Proof", value=form.proof.value, inline=False)

        await interaction.channel.send(embed=comp_embed)

        # DM client with review prompt
        client_user = self.bot.get_user(ticket["user_id"])
        if not client_user:
            try:
                client_user = await self.bot.fetch_user(ticket["user_id"])
            except discord.NotFound:
                pass

        if client_user:
            review_embed = discord.Embed(
                title="🎉 Commission Completed!",
                description=(
                    "Your commission has been marked as completed!\n\n"
                    "We'd love to hear your feedback. Would you like to leave a review?\n"
                    "It only takes a moment."
                ),
                colour=utils.COLOUR_SUCCESS
            )
            review_prompt = ReviewPromptView(ticket["ticket_id"])
            await utils.safe_send_dm(client_user, embed=review_embed, view=review_prompt)

        await interaction.followup.send(
            embed=utils.embed_success("Completed", "Ticket marked as completed. Client has been notified."),
            ephemeral=True
        )

    # ── Add user to ticket ────────────────────────────────────────────────────

    async def add_user_to_ticket(self, interaction: discord.Interaction, user_id_str: str):
        """Called from AddUserModal."""
        try:
            target_id = int(user_id_str)
        except ValueError:
            await interaction.followup.send(
                embed=utils.embed_error("Invalid ID", "That doesn't look like a valid Discord user ID."),
                ephemeral=True
            )
            return

        guild = interaction.guild
        ticket = await db.get_ticket_by_channel(interaction.channel.id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "No ticket found for this channel."), ephemeral=True
            )
            return

        # Check if already a participant
        participants = await db.get_participants(ticket["ticket_id"])
        if any(p["user_id"] == target_id for p in participants):
            await interaction.followup.send(
                embed=utils.embed_warning("Already Added", "That user is already in this ticket."),
                ephemeral=True
            )
            return

        try:
            target = await self.bot.fetch_user(target_id)
        except discord.NotFound:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", "Could not find a user with that ID."),
                ephemeral=True
            )
            return

        await db.add_participant(ticket["ticket_id"], target_id, interaction.user.id, utils.utcnow())

        # Grant channel access if they're in the guild
        member = guild.get_member(target_id)
        if member:
            await interaction.channel.set_permissions(
                member,
                view_channel=True,
                send_messages=False,  # Participants read-only in channel; they DM the bot
                read_message_history=True
            )

        await interaction.channel.send(
            embed=utils.embed_info(
                "User Added",
                f"**{target}** (`{target_id}`) has been added to this ticket.\n"
                "Their DM messages will now be mirrored here."
            )
        )

        # Notify the added user
        dm_embed = discord.Embed(
            title="Added to a Commission Ticket",
            description=(
                f"You have been added to commission ticket **#{ticket['ticket_id']}** by **{interaction.user}**.\n\n"
                "You can message this bot directly in DMs and your messages will be forwarded to the ticket."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        await utils.safe_send_dm(target, embed=dm_embed)

        await interaction.followup.send(
            embed=utils.embed_success("Added", f"{target} has been added to this ticket."),
            ephemeral=True
        )

    # ── Cancellation ──────────────────────────────────────────────────────────

    async def request_cancellation(self, interaction: discord.Interaction, reason: str):
        """Called from CancelReasonModal. Works for both client and staff initiators."""
        ticket = await db.get_ticket_by_channel(interaction.channel.id)

        # If the interaction is in a DM, find the ticket by user
        if not ticket and isinstance(interaction.channel, discord.DMChannel):
            ticket = await db.get_open_ticket_for_user(interaction.user.id)

        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "No active ticket found."), ephemeral=True
            )
            return

        if ticket["status"] in ("Closed", "Cancelled", "Cancel Requested"):
            await interaction.followup.send(
                embed=utils.embed_warning(
                    "Cannot Cancel",
                    "This ticket is already closed, cancelled, or has a pending cancellation request."
                ),
                ephemeral=True
            )
            return

        await db.create_cancellation_request(
            ticket["ticket_id"], interaction.user.id, utils.utcnow(), reason
        )
        await db.update_ticket_status(
            ticket["ticket_id"], "Cancel Requested", interaction.user.id, reason="Cancellation requested"
        )

        guild = self.bot.get_guild(self.cfg.guild_id)
        ticket_channel = utils.get_channel(guild, ticket["channel_id"])

        is_staff = (
            isinstance(interaction.user, discord.Member) and (
                utils.has_role(interaction.user, self.cfg.role_staff) or
                utils.has_role(interaction.user, self.cfg.role_owner)
            )
        )

        if is_staff:
            # Staff requested — DM client for approval
            client_user = self.bot.get_user(ticket["user_id"])
            if not client_user:
                try:
                    client_user = await self.bot.fetch_user(ticket["user_id"])
                except discord.NotFound:
                    pass

            if client_user:
                dm_embed = discord.Embed(
                    title=f"⚠️ Cancellation Requested — Ticket #{ticket['ticket_id']}",
                    description=(
                        f"Staff has requested to cancel your commission ticket.\n\n"
                        f"**Reason:** {reason or 'No reason given'}\n\n"
                        "Please respond below."
                    ),
                    colour=utils.COLOUR_WARNING
                )
                view = ClientCancelApprovalView(ticket["ticket_id"])
                await utils.safe_send_dm(client_user, embed=dm_embed, view=view)

            if ticket_channel:
                await ticket_channel.send(
                    embed=utils.embed_warning(
                        "Cancellation Requested",
                        f"Cancellation requested by **{interaction.user}**.\n"
                        f"**Reason:** {reason or 'No reason given'}\n\n"
                        "Waiting for client approval."
                    )
                )
        else:
            # Client requested — show approval buttons in ticket channel
            if ticket_channel:
                embed = discord.Embed(
                    title="⚠️ Client Requesting Cancellation",
                    description=(
                        f"**{interaction.user}** has requested to cancel this ticket.\n"
                        f"**Reason:** {reason or 'No reason given'}\n\n"
                        "Please approve or deny this request."
                    ),
                    colour=utils.COLOUR_WARNING
                )
                view = StaffCancelApprovalView(ticket["ticket_id"])
                await ticket_channel.send(embed=embed, view=view)

        await interaction.followup.send(
            embed=utils.embed_info("Cancellation Requested", "Your request has been submitted."),
            ephemeral=True
        )

    async def resolve_cancellation(self, interaction: discord.Interaction, ticket_id: str, approved: bool):
        """Called from StaffCancelApprovalView or ClientCancelApprovalView."""
        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Ticket not found."), ephemeral=True
            )
            return

        outcome = "approved" if approved else "denied"
        await db.resolve_cancellation(ticket_id, interaction.user.id, utils.utcnow(), outcome)

        guild = self.bot.get_guild(self.cfg.guild_id)
        ticket_channel = utils.get_channel(guild, ticket["channel_id"])

        if approved:
            await db.update_ticket_status(ticket_id, "Cancelled", interaction.user.id, reason="Cancellation approved")

            if ticket_channel:
                await ticket_channel.send(
                    embed=utils.embed_info(
                        "Ticket Cancelled",
                        f"Cancellation approved by **{interaction.user}**. Closing ticket..."
                    )
                )
            # Close it
            await self._do_close_ticket(ticket, interaction.user, guild)

            # DM the non-approving party
            cancel_req = await db.get_cancellation_request(ticket_id)
            if cancel_req:
                other_id = (
                    ticket["user_id"]
                    if cancel_req["requested_by"] != ticket["user_id"]
                    else None
                )
                if other_id:
                    other = self.bot.get_user(other_id)
                    if other:
                        await utils.safe_send_dm(
                            other,
                            embed=utils.embed_info(
                                f"Ticket #{ticket_id} Cancelled",
                                "The cancellation request for your ticket has been approved."
                            )
                        )
        else:
            # Denied — revert to Open
            await db.update_ticket_status(ticket_id, "Open", interaction.user.id, reason="Cancellation denied")
            if ticket_channel:
                await ticket_channel.send(
                    embed=utils.embed_info(
                        "Cancellation Denied",
                        f"The cancellation request was denied by **{interaction.user}**. Ticket is now Open."
                    )
                )

    # ── Slash commands ────────────────────────────────────────────────────────

    @app_commands.command(name="ticket-status", description="Check the status of your current ticket.")
    async def ticket_status(self, interaction: discord.Interaction):
        ticket = await db.get_open_ticket_for_user(interaction.user.id)
        if not ticket:
            await interaction.response.send_message(
                embed=utils.embed_info("No Active Ticket", "You don't have an open ticket right now."),
                ephemeral=True
            )
            return

        e = discord.Embed(
            title=f"🎫 Ticket #{ticket['ticket_id']}",
            colour=utils.STATUS_COLOURS.get(ticket["status"], utils.COLOUR_PRIMARY)
        )
        e.add_field(name="Status",         value=ticket["status"],         inline=True)
        e.add_field(name="Payment Status", value=ticket["payment_status"], inline=True)
        e.add_field(name="Opened",         value=utils.fmt_dt(ticket["opened_at"]), inline=True)

        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="ticket-close", description="[Staff] Close a ticket by ID.")
    @app_commands.describe(ticket_id="The ticket ID to close, e.g. 0042")
    async def ticket_close(self, interaction: discord.Interaction, ticket_id: str):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.response.send_message(
                embed=utils.embed_error("Not Found", f"No ticket with ID `{ticket_id}`."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        await self._do_close_ticket(ticket, interaction.user, interaction.guild)
        await interaction.followup.send(
            embed=utils.embed_success("Closing", f"Ticket #{ticket_id} is being closed."), ephemeral=True
        )

    @app_commands.command(name="ticket-add-user", description="[Staff] Add a user to a ticket channel.")
    @app_commands.describe(ticket_id="Ticket ID", user="The user to add")
    async def ticket_add_user(self, interaction: discord.Interaction, ticket_id: str, user: discord.Member):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        ticket = await db.get_ticket_by_id(ticket_id)
        if not ticket:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", f"No ticket with ID `{ticket_id}`."), ephemeral=True
            )
            return

        await self.add_user_to_ticket_direct(interaction, ticket, user)

    async def add_user_to_ticket_direct(self, interaction, ticket, user: discord.Member):
        """Add user to an already-fetched ticket."""
        participants = await db.get_participants(ticket["ticket_id"])
        if any(p["user_id"] == user.id for p in participants):
            await interaction.followup.send(
                embed=utils.embed_warning("Already Added", "That user is already in this ticket."), ephemeral=True
            )
            return

        await db.add_participant(ticket["ticket_id"], user.id, interaction.user.id, utils.utcnow())
        guild = interaction.guild
        channel = utils.get_channel(guild, ticket["channel_id"])
        if channel:
            await channel.set_permissions(user, view_channel=True, read_message_history=True, send_messages=False)
            await channel.send(
                embed=utils.embed_info("User Added", f"{user.mention} has been added to this ticket.")
            )

        await utils.safe_send_dm(
            user,
            embed=utils.embed_info(
                "Added to Ticket",
                f"You've been added to commission ticket **#{ticket['ticket_id']}**.\n"
                "Message this bot in DMs to communicate."
            )
        )
        await interaction.followup.send(
            embed=utils.embed_success("Added", f"{user} added to ticket #{ticket['ticket_id']}."), ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
