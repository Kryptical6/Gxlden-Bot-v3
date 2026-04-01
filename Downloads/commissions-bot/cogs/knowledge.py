"""
cogs/knowledge.py

Handles all public-facing info commands:
  /faq        — Frequently asked questions
  /pricing    — Service pricing
  /process    — Commissioning process steps
  /terms      — Terms info + version
  /help       — Command overview
  /embed      — Staff utility: post a custom embed by prompting for content
  /setup-verify  — Staff utility: post the verification panel

Root cause of /faq and /pricing not responding was that the guild
sync in bot.py uses copy_global_to() which requires commands to be
registered globally first. All commands here are registered globally
(no guild= restriction) and are then copied to the guild on ready,
which is the correct pattern for instant guild-level availability.
"""

import asyncio
import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional

import logging

from core import utils
from views.verification_views import VerifyView

log = logging.getLogger(__name__)


class Knowledge(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    def _ch(self, guild: discord.Guild, key: str) -> str:
        """Return a channel mention or fallback string."""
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
                f"**Start:** Head to {self._ch(guild, 'hire_me')} → click **Start Commission**\n"
                "`/ticket-status` — Check your current ticket\n"
                "`/process` — See how commissioning works"
            ),
            inline=False
        )
        e.add_field(
            name="⭐ Reviews",
            value=(
                "`/create-review` — Submit a review\n"
                "`/reviews` — Browse approved reviews"
            ),
            inline=False
        )
        e.add_field(
            name="📋 Info",
            value=(
                "`/faq` — Frequently asked questions\n"
                "`/pricing` — Pricing information\n"
                "`/process` — Commission process steps\n"
                "`/terms` — Terms & conditions"
            ),
            inline=False
        )
        e.add_field(
            name="✅ Verification",
            value=f"Head to {self._ch(guild, 'verify')} and click **Verify** to gain server access.",
            inline=False
        )
        e.set_footer(text="For direct support, open a ticket in #hire-me.")
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── /faq ──────────────────────────────────────────────────────────────────

    @app_commands.command(name="faq", description="View frequently asked questions.")
    async def faq(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)
        hire_me = self._ch(guild, "hire_me")

        e = discord.Embed(
            title="❓ Frequently Asked Questions",
            colour=utils.COLOUR_PRIMARY
        )

        e.add_field(
            name="⏱️ How long does the process take?",
            value=(
                "The process usually takes anywhere between **2 days and 2 weeks**, "
                "depending on the scale and complexity of the job. Smaller UI tasks are completed "
                "faster, while larger or more detailed projects may take longer."
            ),
            inline=False
        )
        e.add_field(
            name="📩 Where can I contact you?",
            value=f"Head over to {hire_me} and follow the steps provided there to get started.",
            inline=False
        )
        e.add_field(
            name="📦 What is importing?",
            value=(
                "Importing is the **final stage of UI development**. It involves taking UI designs "
                "from tools like **Figma or Photoshop** and implementing them directly into "
                "Roblox Studio, making them functional in-game."
            ),
            inline=False
        )
        e.add_field(
            name="🗂️ Why do you provide original files, and what are they?",
            value=(
                "Original files are provided for:\n"
                "• Backup safety (in case anything goes wrong)\n"
                "• Future edits or improvements\n"
                "• Allowing you to import or modify the UI yourself\n\n"
                "These typically include `.fig` (Figma) and `.psd` (Photoshop) files."
            ),
            inline=False
        )
        e.add_field(
            name="💰 What payment methods do you accept?",
            value=(
                "Payment is typically accepted via:\n"
                "• **Robux**\n"
                "• **PayPal** *(if applicable)*\n\n"
                "Payment details will be discussed during the commission process."
            ),
            inline=False
        )
        e.add_field(
            name="🔄 Do you offer revisions?",
            value=(
                "Yes — revisions are included depending on the scope of the project. "
                "Major changes after completion may require additional payment."
            ),
            inline=False
        )
        e.add_field(
            name="🎨 Can I request custom styles?",
            value="Yes, all UI is **fully customisable** to match your game's theme and branding.",
            inline=False
        )
        e.add_field(
            name="📅 Do you provide updates during the project?",
            value="Yes — you'll receive **daily communication and progress updates** throughout the project.",
            inline=False
        )

        e.set_footer(text="Still have questions? Open a ticket in #hire-me.")
        await interaction.followup.send(embed=e, ephemeral=True)

    # ── /pricing ──────────────────────────────────────────────────────────────

    @app_commands.command(name="pricing", description="View service pricing.")
    async def pricing(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        e = discord.Embed(
            title="💰 Pricing",
            description=(
                "All prices are **per frame**. "
                "Custom quotes available for larger or more complex projects."
            ),
            colour=utils.COLOUR_PRIMARY
        )

        e.add_field(
            name="🖥️ UI + Import — $20 / R$7,500",
            value=(
                "```\n"
                "✔ Style of your choice\n"
                "✔ High quality\n"
                "✔ Fast process (Priority)\n"
                "✔ All files included\n"
                "✔ Daily communication\n"
                "✔ Fully imported into Roblox\n"
                "✔ Custom UI\n"
                "```"
            ),
            inline=False
        )
        e.add_field(
            name="🎨 UI Only — $15 / R$5,000",
            value=(
                "```\n"
                "✔ Style of your choice\n"
                "✔ High quality\n"
                "✔ Fast process\n"
                "✔ All files included\n"
                "✔ Daily communication\n"
                "✔ Import available (optional)\n"
                "✔ Custom UI\n"
                "```"
            ),
            inline=False
        )
        e.add_field(
            name="📥 Import Only — $10 / R$3,500",
            value=(
                "```\n"
                "✔ Style of your choice\n"
                "✔ Fast process\n"
                "✔ All files included\n"
                "✔ Daily communication\n"
                "✔ Full import into Roblox\n"
                "  (UI provided by client)\n"
                "```"
            ),
            inline=False
        )

        e.set_footer(text="Prices are per frame • Open a ticket to get a quote")
        await interaction.followup.send(embed=e, ephemeral=True)

    # ── /process ──────────────────────────────────────────────────────────────

    @app_commands.command(name="process", description="Learn how the commission process works.")
    async def process(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)

        e = discord.Embed(
            title="⚙️ Commission Process",
            description="Here's how a commission works from start to finish:",
            colour=utils.COLOUR_PRIMARY
        )

        steps = [
            ("1️⃣  Open a Ticket",        f"Head to {self._ch(guild, 'hire_me')} and click **Start Commission**."),
            ("2️⃣  Provide Details",       "Share your full requirements: style preferences, features needed, reference images, and your budget."),
            ("3️⃣  Discussion Phase",      "We'll refine the requirements together and clarify any details before work begins."),
            ("4️⃣  Agreement",            "We agree on a final price and timeline before anything starts."),
            ("5️⃣  Work Begins",           "Development starts. You'll receive regular updates and can ask questions at any time."),
            ("6️⃣  Updates & Communication","Daily progress updates are provided throughout the project."),
            ("7️⃣  Final Delivery",        "Your completed UI and all source files are delivered as agreed."),
            ("8️⃣  Revisions *(Optional)*","If needed, revisions are handled at this stage based on the agreed scope."),
            ("9️⃣  Payment Completion",    "If payment wasn't made upfront, final payment is completed upon delivery."),
        ]

        for name, value in steps:
            e.add_field(name=name, value=value, inline=False)

        e.set_footer(text="Ready to start? Open a ticket in #hire-me.")
        await interaction.followup.send(embed=e, ephemeral=True)

    # ── /terms ────────────────────────────────────────────────────────────────

    @app_commands.command(name="terms", description="View the terms and conditions.")
    async def terms(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)

        e = discord.Embed(
            title="📋 Terms & Conditions",
            description=(
                f"Our full terms and conditions are posted in {self._ch(guild, 'terms')}.\n\n"
                f"**Current version:** `{self.cfg.terms_version}`\n\n"
                "By opening a commission ticket, you confirm that you have read and agreed "
                "to our terms. If the terms are updated, you will be asked to re-accept "
                "before opening future tickets."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        await interaction.followup.send(embed=e, ephemeral=True)

    # ── /setup-verify ─────────────────────────────────────────────────────────

    @app_commands.command(
        name="setup-verify",
        description="[Staff] Post the persistent verification panel in #verify."
    )
    async def setup_verify(self, interaction: discord.Interaction):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)
        verify_channel = utils.get_channel(guild, self.cfg.channel("verify"))

        if not verify_channel:
            await interaction.response.send_message(
                embed=utils.embed_error("Config Error", "Could not find the #verify channel. Check your config.json."),
                ephemeral=True
            )
            return

        embed = discord.Embed(
            title="✅ Server Verification",
            description=(
                "Welcome! To gain access to the server, you need to verify your account.\n\n"
                "Click the **Verify** button below to complete verification.\n\n"
                "By verifying, you confirm that you have read and understood the server rules."
            ),
            colour=utils.COLOUR_SUCCESS
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        await verify_channel.send(embed=embed, view=VerifyView())
        await interaction.response.send_message(
            embed=utils.embed_success("Done", f"Verification panel posted in {verify_channel.mention}."),
            ephemeral=True
        )

    # ── /setup-hireme ─────────────────────────────────────────────────────────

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

        guild = interaction.guild or self.bot.get_guild(self.cfg.guild_id)
        channel = utils.get_channel(guild, self.cfg.channel("hire_me"))

        if not channel:
            await interaction.response.send_message(
                embed=utils.embed_error("Config Error", "Could not find the #hire-me channel."), ephemeral=True
            )
            return

        from views.ticket_views import HireMeView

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

    # ── /embed ────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="embed",
        description="[Staff] Post a custom embed in a channel. Bot will ask you what to send."
    )
    @app_commands.describe(
        channel="The channel to post the embed in"
    )
    async def embed_cmd(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        # Step 1 — ask for the content
        await interaction.response.send_message(
            embed=discord.Embed(
                title="📝 Embed Builder",
                description=(
                    f"You're creating an embed for {channel.mention}.\n\n"
                    "**Send your next message** with the content you want embedded.\n"
                    "You can use Discord markdown formatting.\n\n"
                    "*You have 2 minutes. Type `cancel` to abort.*"
                ),
                colour=utils.COLOUR_WARNING
            ),
            ephemeral=True
        )

        def check(m: discord.Message) -> bool:
            return (
                m.author.id == interaction.user.id and
                isinstance(m.channel, discord.DMChannel) or (
                    m.author.id == interaction.user.id and
                    m.channel.id == interaction.channel_id
                )
            )

        try:
            reply = await self.bot.wait_for("message", timeout=120.0, check=check)
        except asyncio.TimeoutError:
            await interaction.followup.send(
                embed=utils.embed_error("Timed Out", "No message received within 2 minutes."),
                ephemeral=True
            )
            return

        if reply.content.strip().lower() == "cancel":
            await interaction.followup.send(
                embed=utils.embed_info("Cancelled", "Embed creation cancelled."),
                ephemeral=True
            )
            try:
                await reply.delete()
            except discord.HTTPException:
                pass
            return

        content = reply.content.strip()

        # Try to delete the user's trigger message to keep channel clean
        try:
            await reply.delete()
        except discord.HTTPException:
            pass

        # Step 2 — post the embed
        embed = discord.Embed(description=content, colour=utils.COLOUR_PRIMARY)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", f"I don't have permission to post in {channel.mention}."),
                ephemeral=True
            )
            return

        await interaction.followup.send(
            embed=utils.embed_success("Posted", f"Your embed has been posted in {channel.mention}."),
            ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Knowledge(bot))
