"""
cogs/verification.py
Handles member join events and the verification flow.
"""

import discord
from discord.ext import commands
from discord import app_commands

import logging
from core import utils
from database import db
from views.verification_views import VerifyView

log = logging.getLogger(__name__)


class Verification(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    # ── Member join ───────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.guild.id != self.cfg.guild_id:
            return
        if member.bot:
            return

        # Try to DM the user a verify button
        dm_embed = discord.Embed(
            title=f"👋 Welcome to {member.guild.name}!",
            description=(
                "To gain access to the server, you need to verify your account.\n\n"
                "Click the **Verify** button below to complete verification.\n\n"
                "If the button doesn't work, head to the **#verify** channel in the server."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        dm_embed.set_thumbnail(url=member.guild.icon.url if member.guild.icon else discord.Embed.Empty)

        sent = await utils.safe_send_dm(member, embed=dm_embed, view=VerifyView())

        if not sent:
            # DMs are closed — post a fallback in #verify mentioning the user
            verify_channel = utils.get_channel(member.guild, self.cfg.channel("verify"))
            if verify_channel:
                fallback_embed = discord.Embed(
                    title="Verification Required",
                    description=(
                        f"{member.mention}, welcome! Your DMs appear to be closed.\n\n"
                        "Please click the **Verify** button below to gain access to the server."
                    ),
                    colour=utils.COLOUR_WARNING
                )
                try:
                    await verify_channel.send(embed=fallback_embed, view=VerifyView())
                except discord.HTTPException as e:
                    log.error("Failed to post fallback verify message: %s", e)

        log.info("Member joined: %s (%s)", member, member.id)

    # ── Setup: post the persistent verify embed in #verify ───────────────────

    @app_commands.command(
        name="setup-verify",
        description="[Staff] Post the persistent verification embed in #verify."
    )
    @app_commands.guilds(discord.Object(id=0))  # replaced dynamically in bot.py
    async def setup_verify(self, interaction: discord.Interaction):
        if not (
            utils.has_role(interaction.user, self.cfg.role_staff) or
            utils.has_role(interaction.user, self.cfg.role_owner)
        ):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."),
                ephemeral=True
            )
            return

        verify_channel = utils.get_channel(interaction.guild, self.cfg.channel("verify"))
        if not verify_channel:
            await interaction.response.send_message(
                embed=utils.embed_error("Config Error", "Could not find #verify channel."),
                ephemeral=True
            )
            return

        embed = discord.Embed(
            title="✅ Server Verification",
            description=(
                "Welcome! Click the button below to verify and gain access to the server.\n\n"
                "By verifying, you acknowledge that you have read the server rules."
            ),
            colour=utils.COLOUR_SUCCESS
        )

        await verify_channel.send(embed=embed, view=VerifyView())
        await interaction.response.send_message(
            embed=utils.embed_success("Done", f"Verification embed posted in {verify_channel.mention}."),
            ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Verification(bot))
