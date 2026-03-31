"""
cogs/knowledge.py
Lightweight knowledge base commands that point users to the right channels,
plus a staff /embed utility for posting custom embeds.
"""

import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional

import logging

from core import utils

log = logging.getLogger(__name__)


class Knowledge(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    def _channel_mention(self, guild: discord.Guild, key: str) -> str:
        ch = utils.get_channel(guild, self.cfg.channel(key))
        return ch.mention if ch else f"#{key.replace('_', '-')}"

    # ── /help ─────────────────────────────────────────────────────────────────

    @app_commands.command(name="help", description="Show available commands and how to get started.")
    async def help_cmd(self, interaction: discord.Interaction):
        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)

        e = discord.Embed(
            title="📖 Help — Commission Bot",
            colour=utils.COLOUR_PRIMARY
        )

        e.add_field(
            name="🎫 Commissions",
            value=(
                f"**Start a commission:** Head to {self._channel_mention(guild, 'hire_me')} "
                "and click **Start Commission**.\n"
                "**Check your ticket:** `/ticket-status`\n"
                "**Request cancel:** Use the button in your ticket channel or DM the bot."
            ),
            inline=False
        )
        e.add_field(
            name="⭐ Reviews",
            value=(
                "`/create-review` — Submit a review for a completed commission.\n"
                "`/reviews` — Browse all approved reviews."
            ),
            inline=False
        )
        e.add_field(
            name="📋 Info",
            value=(
                f"`/faq` — Frequently asked questions\n"
                f"`/pricing` — Pricing information\n"
                f"`/process` — How commissions work\n"
                f"`/terms` — Terms & conditions"
            ),
            inline=False
        )
        e.add_field(
            name="✅ Verification",
            value=f"Not verified yet? Head to {self._channel_mention(guild, 'verify')} and click **Verify**.",
            inline=False
        )
        e.set_footer(text="For direct support, open a ticket in #hire-me.")

        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /faq ──────────────────────────────────────────────────────────────────

    @app_commands.command(name="faq", description="View frequently asked questions.")
    async def faq(self, interaction: discord.Interaction):
        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)

        e = discord.Embed(
            title="❓ Frequently Asked Questions",
            colour=utils.COLOUR_PRIMARY
        )
        e.add_field(
            name="How do I start a commission?",
            value=f"Go to {self._channel_mention(guild, 'hire_me')} and click **Start Commission**. "
                  "You'll need to be verified and accept our terms first.",
            inline=False
        )
        e.add_field(
            name="How do I pay?",
            value=f"Payment methods are discussed inside your ticket. Check {self._channel_mention(guild, 'pricing')} for accepted methods.",
            inline=False
        )
        e.add_field(
            name="What happens after I submit the form?",
            value="Staff will review your request and respond in your ticket channel via DM.",
            inline=False
        )
        e.add_field(
            name="Can I cancel my commission?",
            value="Yes. Use the **Request Cancel** button in your ticket. "
                  "Cancellations require agreement from both sides.",
            inline=False
        )
        e.add_field(
            name="How do I leave a review?",
            value="After your ticket is completed, you'll be prompted via DM. "
                  "You can also run `/create-review` at any time.",
            inline=False
        )
        e.set_footer(text="More details in the server channels above.")

        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /pricing ──────────────────────────────────────────────────────────────

    @app_commands.command(name="pricing", description="View pricing information.")
    async def pricing(self, interaction: discord.Interaction):
        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)
        channel = self._channel_mention(guild, "pricing")

        e = discord.Embed(
            title="💰 Pricing",
            description=(
                f"Full pricing details can be found in {channel}.\n\n"
                "Prices vary depending on the type and complexity of the commission. "
                "A quote will be provided inside your ticket after you describe your project.\n\n"
                "**To get started:** Open a ticket in "
                f"{self._channel_mention(guild, 'hire_me')}."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /process ──────────────────────────────────────────────────────────────

    @app_commands.command(name="process", description="Learn how the commission process works.")
    async def process(self, interaction: discord.Interaction):
        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)

        e = discord.Embed(
            title="⚙️ Commission Process",
            colour=utils.COLOUR_PRIMARY
        )
        steps = [
            ("1. Verify", f"Complete verification in {self._channel_mention(guild, 'verify')}."),
            ("2. Read Terms", f"Read and accept the terms in {self._channel_mention(guild, 'terms')}."),
            ("3. Open a Ticket", f"Click **Start Commission** in {self._channel_mention(guild, 'hire_me')} and fill in the form."),
            ("4. Discussion", "Staff will review your request and discuss scope, timeline, and payment via DM/ticket."),
            ("5. Payment", "Agree on a price and pay as instructed. Payment status is tracked in your ticket."),
            ("6. Delivery", "Work is delivered as agreed. You can review the delivery proof inside the ticket."),
            ("7. Review", "After completion, you'll be invited to leave a review. Optional but appreciated!"),
        ]
        for name, value in steps:
            e.add_field(name=name, value=value, inline=False)

        full = utils.get_channel(guild, self.cfg.channel("hire_me"))
        if full:
            e.set_footer(text="Questions? Open a ticket.")

        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /terms ────────────────────────────────────────────────────────────────

    @app_commands.command(name="terms", description="View the terms and conditions.")
    async def terms(self, interaction: discord.Interaction):
        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)
        channel = self._channel_mention(guild, "terms")
        cfg = self.cfg

        e = discord.Embed(
            title="📋 Terms & Conditions",
            description=(
                f"Our full terms and conditions are posted in {channel}.\n\n"
                f"**Current version:** `{cfg.terms_version}`\n\n"
                "By opening a commission ticket, you confirm that you have read and agreed "
                "to our terms. If the terms are updated, you will be asked to re-accept before "
                "opening future tickets."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /embed (staff utility) ────────────────────────────────────────────────

    @app_commands.command(
        name="embed",
        description="[Staff] Post a custom embed in a channel."
    )
    @app_commands.describe(
        channel="The channel to post in",
        title="Embed title",
        description="Embed body text",
        colour="Hex colour code, e.g. 5865F2 (optional, default blue)"
    )
    async def embed_cmd(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        title: str,
        description: str,
        colour: Optional[str] = None
    ):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."),
                ephemeral=True
            )
            return

        # Parse colour
        embed_colour = utils.COLOUR_PRIMARY
        if colour:
            try:
                embed_colour = int(colour.strip("#"), 16)
            except ValueError:
                await interaction.response.send_message(
                    embed=utils.embed_error(
                        "Invalid Colour",
                        "Colour must be a valid hex code, e.g. `5865F2`."
                    ),
                    ephemeral=True
                )
                return

        e = discord.Embed(title=title, description=description, colour=embed_colour)

        try:
            await channel.send(embed=e)
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=utils.embed_error("Failed", f"I don't have permission to post in {channel.mention}."),
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            embed=utils.embed_success("Posted", f"Embed posted in {channel.mention}."),
            ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Knowledge(bot))
