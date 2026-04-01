"""
views/verification_views.py
Persistent view for the verification button in DMs and the #verify channel.
"""

import discord
import logging
from core import utils
from database import db

log = logging.getLogger(__name__)


class VerifyView(discord.ui.View):
    """Persistent view — must be re-added to the bot on restart via bot.add_view."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Verify",
        style=discord.ButtonStyle.success,
        custom_id="verify:verify_button",
        emoji="✅"
    )
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)

        cfg = interaction.client.cfg
        guild = interaction.client.get_guild(cfg.guild_id)

        if not guild:
            await interaction.followup.send(
                embed=utils.embed_error("Error", "Could not find the server. Please contact staff."),
                ephemeral=True
            )
            return

        # If interaction is from a DM, we need to fetch the member from the guild
        if isinstance(interaction.user, discord.User):
            member = guild.get_member(interaction.user.id)
            if not member:
                try:
                    member = await guild.fetch_member(interaction.user.id)
                except discord.NotFound:
                    await interaction.followup.send(
                        embed=utils.embed_error(
                            "Not Found",
                            "It looks like you're no longer in the server."
                        ),
                        ephemeral=True
                    )
                    return
        else:
            member = interaction.user

        newcomers_role = utils.get_role(guild, cfg.role_newcomers)
        if not newcomers_role:
            await interaction.followup.send(
                embed=utils.embed_error("Config Error", "Newcomers role not found. Contact staff."),
                ephemeral=True
            )
            return

        # Already verified check
        if utils.has_role(member, cfg.role_newcomers):
            await interaction.followup.send(
                embed=utils.embed_info("Already Verified", "You're already verified and have full server access!"),
                ephemeral=True
            )
            return

        # Assign role
        try:
            await member.add_roles(newcomers_role, reason="User completed verification")
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Permission Error", "I don't have permission to assign roles. Contact staff."),
                ephemeral=True
            )
            return

        # Store in DB
        await db.upsert_user_verified(member.id, utils.utcnow())

        await interaction.followup.send(
            embed=utils.embed_success(
                "Verified!",
                "Welcome to the server! You now have full access.\n\n"
                "You can browse the channels, and when you're ready to commission, "
                "head to **#hire-me** to get started."
            ),
            ephemeral=True
        )

        # Log to bot-logs
        log_embed = utils.embed_log(
            "✅ User Verified",
            [
                ("User", f"{member} (`{member.id}`)", True),
                ("Method", "Button", True),
            ],
            colour=utils.COLOUR_SUCCESS
        )
        await utils.log_to_channel(guild, cfg.channel("bot_logs"), log_embed)
        log.info("User %s verified successfully", member.id)
