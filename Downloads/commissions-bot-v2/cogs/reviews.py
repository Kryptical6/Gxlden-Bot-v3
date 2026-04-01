"""
cogs/reviews.py
Review submission, staff approval, and public /reviews browser.
"""

import discord
from discord.ext import commands
from discord import app_commands

import logging
import math

from core import utils
from database import db
from views.review_views import (
    ReviewModal, ReviewModalWithComment, ReviewApprovalView,
    build_review_embed, stars
)

log = logging.getLogger(__name__)

PAGE_SIZE = 5  # Reviews per page in /reviews


class Reviews(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    async def show_review_modal(self, interaction: discord.Interaction, ticket_id: str = None):
        """Called from ReviewPromptView — show the modal."""
        await interaction.response.send_modal(ReviewModalWithComment(ticket_id=ticket_id))

    async def submit_review(
        self,
        interaction: discord.Interaction,
        ticket_id: str = None,
        communication: int = 5,
        speed: int = 5,
        professionalism: int = 5,
        quality: int = 5,
        overall: int = 5,
        comment: str = None,
    ):
        """
        Validate, store, and send the review to #review-approval.
        Called from review modals.
        """
        user_id = interaction.user.id

        # One review per completed ticket
        if ticket_id:
            already = await db.has_approved_review_for_ticket(user_id, ticket_id)
            if already:
                await interaction.followup.send(
                    embed=utils.embed_warning(
                        "Already Reviewed",
                        "You've already submitted an approved review for this ticket."
                    ),
                    ephemeral=True
                )
                return

            pending = await db.has_pending_review_for_ticket(user_id, ticket_id)
            if pending:
                await interaction.followup.send(
                    embed=utils.embed_warning(
                        "Review Pending",
                        "You already have a review pending approval for this ticket."
                    ),
                    ephemeral=True
                )
                return

        review_id = await db.create_review({
            "user_id":        user_id,
            "ticket_id":      ticket_id,
            "communication":  communication,
            "speed":          speed,
            "professionalism": professionalism,
            "quality":        quality,
            "overall":        overall,
            "comment":        comment,
            "submitted_at":   utils.utcnow(),
        })

        # Post to #review-approval
        guild = self.bot.get_guild(self.cfg.guild_id)
        if guild:
            review_data = {
                "id":             review_id,
                "user_id":        user_id,
                "ticket_id":      ticket_id,
                "communication":  communication,
                "speed":          speed,
                "professionalism": professionalism,
                "quality":        quality,
                "overall":        overall,
                "comment":        comment,
            }
            embed = build_review_embed(review_data, interaction.user)
            embed.title = f"⭐ New Review — Pending Approval (#{review_id})"
            embed.colour = utils.COLOUR_WARNING

            view = ReviewApprovalView(review_id)
            channel = utils.get_channel(guild, self.cfg.channel("review_approval"))
            if channel:
                try:
                    msg = await channel.send(embed=embed, view=view)
                    await db.set_review_approval_msg(review_id, msg.id)
                except discord.HTTPException as e:
                    log.error("Failed to post review to approval channel: %s", e)

        await interaction.followup.send(
            embed=utils.embed_success(
                "Review Submitted ✅",
                "Your review has been submitted and is pending staff approval. Thank you!"
            ),
            ephemeral=True
        )

    async def resolve_review(self, interaction: discord.Interaction, review_id: int, approved: bool):
        """Called from ReviewApprovalView buttons."""
        review = await db.get_review(review_id)
        if not review:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", f"Review #{review_id} not found."), ephemeral=True
            )
            return

        if review["status"] != "Pending":
            await interaction.followup.send(
                embed=utils.embed_warning("Already Resolved", f"Review #{review_id} has already been {review['status'].lower()}."),
                ephemeral=True
            )
            return

        status = "Approved" if approved else "Denied"
        await db.update_review_status(review_id, status, interaction.user.id, utils.utcnow())

        # Notify reviewer
        reviewer = self.bot.get_user(review["user_id"])
        if not reviewer:
            try:
                reviewer = await self.bot.fetch_user(review["user_id"])
            except discord.NotFound:
                pass

        if reviewer:
            if approved:
                dm = utils.embed_success(
                    "Review Approved ✅",
                    "Your review has been approved and is now publicly visible via `/reviews`. Thank you!"
                )
            else:
                dm = utils.embed_warning(
                    "Review Not Approved",
                    "Your review submission was not approved by staff. If you have questions, please contact us."
                )
            await utils.safe_send_dm(reviewer, embed=dm)

        # Update the approval embed
        colour = utils.COLOUR_SUCCESS if approved else utils.COLOUR_DANGER
        embed = build_review_embed(review, reviewer)
        embed.title = f"{'✅ Approved' if approved else '❌ Denied'} — Review #{review_id}"
        embed.colour = colour
        embed.set_footer(text=f"Resolved by {interaction.user} | {utils.utcnow()[:19]}")

        try:
            await interaction.message.edit(embed=embed)
        except discord.HTTPException:
            pass

        await interaction.followup.send(
            embed=utils.embed_success(
                "Review Resolved",
                f"Review #{review_id} has been {status.lower()}."
            ),
            ephemeral=True
        )

        log.info("Review #%s %s by %s", review_id, status, interaction.user.id)

    # ── Slash commands ────────────────────────────────────────────────────────

    @app_commands.command(name="create-review", description="Submit a review for a commission.")
    @app_commands.describe(ticket_id="Optional: the ticket ID this review is for")
    async def create_review(self, interaction: discord.Interaction, ticket_id: str = None):
        # Commission ban optionally blocks reviews
        ban = await db.get_commission_ban(interaction.user.id)
        if ban:
            await interaction.response.send_message(
                embed=utils.embed_error("Commission Banned", "You are not permitted to submit reviews."),
                ephemeral=True
            )
            return

        await interaction.response.send_modal(ReviewModalWithComment(ticket_id=ticket_id))

    @app_commands.command(name="reviews", description="Browse approved reviews.")
    @app_commands.describe(page="Page number")
    async def reviews(self, interaction: discord.Interaction, page: int = 1):
        await interaction.response.defer(ephemeral=False)

        total = await db.count_approved_reviews()
        if total == 0:
            await interaction.followup.send(
                embed=utils.embed_info("No Reviews", "No approved reviews yet. Be the first!"),
            )
            return

        total_pages = max(1, math.ceil(total / PAGE_SIZE))
        page = max(1, min(page, total_pages))
        offset = (page - 1) * PAGE_SIZE

        reviews_list = await db.get_approved_reviews(limit=PAGE_SIZE, offset=offset)
        avgs = await db.get_review_averages()

        # Summary embed
        summary = discord.Embed(
            title="⭐ Reviews",
            colour=utils.COLOUR_WARNING
        )
        if avgs and avgs["total"]:
            summary.description = (
                f"**{avgs['total']} approved review(s)**\n\n"
                f"Communication:    {stars(round(avgs['avg_comm'] or 0))}\n"
                f"Speed:            {stars(round(avgs['avg_speed'] or 0))}\n"
                f"Professionalism:  {stars(round(avgs['avg_prof'] or 0))}\n"
                f"Quality of Work:  {stars(round(avgs['avg_qual'] or 0))}\n"
                f"Overall:          {stars(round(avgs['avg_overall'] or 0))}\n\n"
                f"Avg Overall: **{avgs['avg_overall']:.1f} / 5**"
            )

        summary.set_footer(text=f"Page {page} of {total_pages} • Use /reviews page:<n> to navigate")

        for r in reviews_list:
            user = self.bot.get_user(r["user_id"])
            name = str(user) if user else f"User {r['user_id']}"
            ticket_ref = f" — Ticket #{r['ticket_id']}" if r.get("ticket_id") else ""
            field_val = (
                f"Communication: {stars(r['communication'])}  "
                f"Speed: {stars(r['speed'])}\n"
                f"Professionalism: {stars(r['professionalism'])}  "
                f"Quality: {stars(r['quality'])}\n"
                f"Overall: {stars(r['overall'])}"
            )
            if r.get("comment"):
                field_val += f"\n*\"{r['comment']}\"*"
            summary.add_field(
                name=f"⭐ {name}{ticket_ref}",
                value=field_val,
                inline=False
            )

        await interaction.followup.send(embed=summary)


async def setup(bot: commands.Bot):
    await bot.add_cog(Reviews(bot))
