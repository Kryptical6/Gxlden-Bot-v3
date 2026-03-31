"""
views/review_views.py
Review submission modal and staff approval buttons.
"""

import discord
import logging
from core import utils
from database import db

log = logging.getLogger(__name__)


def _parse_star(value: str, field_name: str) -> int | None:
    """Parse and validate a 1–5 star rating input."""
    try:
        v = int(value.strip())
        if 1 <= v <= 5:
            return v
        return None
    except (ValueError, TypeError):
        return None


class ReviewModal(discord.ui.Modal, title="Leave a Review"):
    communication = discord.ui.TextInput(
        label="Communication (1–5)",
        placeholder="How well did we communicate?",
        max_length=1
    )
    speed = discord.ui.TextInput(
        label="Speed (1–5)",
        placeholder="How satisfied were you with the turnaround time?",
        max_length=1
    )
    professionalism = discord.ui.TextInput(
        label="Professionalism (1–5)",
        placeholder="How professional was the experience?",
        max_length=1
    )
    quality = discord.ui.TextInput(
        label="Quality of Work (1–5)",
        placeholder="How satisfied were you with the quality?",
        max_length=1
    )
    overall = discord.ui.TextInput(
        label="Overall Satisfaction (1–5)",
        placeholder="Overall rating (1–5)",
        max_length=1
    )

    def __init__(self, ticket_id: str = None):
        super().__init__()
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        fields = {
            "Communication":     self.communication.value,
            "Speed":             self.speed.value,
            "Professionalism":   self.professionalism.value,
            "Quality of Work":   self.quality.value,
            "Overall":           self.overall.value,
        }

        parsed = {}
        errors = []
        for name, raw in fields.items():
            v = _parse_star(raw, name)
            if v is None:
                errors.append(f"{name} must be a number between 1 and 5.")
            else:
                parsed[name] = v

        if errors:
            await interaction.followup.send(
                embed=utils.embed_error("Invalid Input", "\n".join(errors)),
                ephemeral=True
            )
            return

        cog = interaction.client.cogs.get("Reviews")
        if cog:
            await cog.submit_review(
                interaction,
                ticket_id=self.ticket_id,
                communication=parsed["Communication"],
                speed=parsed["Speed"],
                professionalism=parsed["Professionalism"],
                quality=parsed["Quality of Work"],
                overall=parsed["Overall"],
            )


class ReviewModalWithComment(discord.ui.Modal, title="Leave a Review"):
    """Extended version with optional comment field (used by /create-review)."""
    communication = discord.ui.TextInput(
        label="Communication (1–5)",
        placeholder="How well did we communicate?",
        max_length=1
    )
    speed = discord.ui.TextInput(
        label="Speed (1–5)",
        placeholder="How satisfied were you with the turnaround time?",
        max_length=1
    )
    professionalism = discord.ui.TextInput(
        label="Professionalism (1–5)",
        placeholder="How professional was the experience?",
        max_length=1
    )
    quality = discord.ui.TextInput(
        label="Quality of Work (1–5)",
        placeholder="How satisfied were you with the quality?",
        max_length=1
    )
    overall = discord.ui.TextInput(
        label="Overall Satisfaction (1–5)",
        placeholder="Overall rating (1–5)",
        max_length=1
    )

    def __init__(self, ticket_id: str = None):
        super().__init__()
        self.ticket_id = ticket_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        fields = {
            "Communication":   self.communication.value,
            "Speed":           self.speed.value,
            "Professionalism": self.professionalism.value,
            "Quality of Work": self.quality.value,
            "Overall":         self.overall.value,
        }

        parsed = {}
        errors = []
        for name, raw in fields.items():
            v = _parse_star(raw, name)
            if v is None:
                errors.append(f"{name} must be a number between 1 and 5.")
            else:
                parsed[name] = v

        if errors:
            await interaction.followup.send(
                embed=utils.embed_error("Invalid Input", "\n".join(errors)),
                ephemeral=True
            )
            return

        cog = interaction.client.cogs.get("Reviews")
        if cog:
            await cog.submit_review(
                interaction,
                ticket_id=self.ticket_id,
                communication=parsed["Communication"],
                speed=parsed["Speed"],
                professionalism=parsed["Professionalism"],
                quality=parsed["Quality of Work"],
                overall=parsed["Overall"],
            )


class ReviewApprovalView(discord.ui.View):
    """
    Persistent. Posted in #review-approval for staff to approve/deny reviews.
    review_id is encoded into custom_ids for restart safety.
    """

    def __init__(self, review_id: int):
        super().__init__(timeout=None)
        rid = str(review_id)
        self.approve_btn.custom_id = f"review:approve:{rid}"
        self.deny_btn.custom_id    = f"review:deny:{rid}"
        self._review_id = review_id

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success, emoji="✅")
    async def approve_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can approve reviews."),
                ephemeral=True
            )
            return
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Reviews")
        if cog:
            await cog.resolve_review(interaction, self._review_id, approved=True)
        self._disable_all()
        await interaction.message.edit(view=self)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger, emoji="✖")
    async def deny_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Only staff can deny reviews."),
                ephemeral=True
            )
            return
        await interaction.response.defer()
        cog = interaction.client.cogs.get("Reviews")
        if cog:
            await cog.resolve_review(interaction, self._review_id, approved=False)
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


def stars(n: int) -> str:
    """Return a star string for display, e.g. ★★★★☆"""
    n = max(1, min(5, n))
    return "★" * n + "☆" * (5 - n)


def build_review_embed(review: dict, user: discord.User | discord.Member = None) -> discord.Embed:
    e = discord.Embed(
        title="⭐ Review",
        colour=utils.COLOUR_WARNING
    )
    if user:
        e.set_author(name=str(user), icon_url=user.display_avatar.url)
    e.add_field(name="Communication",    value=stars(review["communication"]),   inline=True)
    e.add_field(name="Speed",            value=stars(review["speed"]),            inline=True)
    e.add_field(name="Professionalism",  value=stars(review["professionalism"]),  inline=True)
    e.add_field(name="Quality of Work",  value=stars(review["quality"]),          inline=True)
    e.add_field(name="Overall",          value=stars(review["overall"]),          inline=True)
    if review.get("comment"):
        e.add_field(name="Comment", value=review["comment"], inline=False)
    if review.get("ticket_id"):
        e.set_footer(text=f"Ticket #{review['ticket_id']} • User {review['user_id']}")
    else:
        e.set_footer(text=f"User {review['user_id']}")
    return e
