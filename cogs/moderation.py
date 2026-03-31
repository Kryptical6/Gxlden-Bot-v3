"""
cogs/moderation.py
Moderation commands: kick, ban, mute/unmute, warn, commission ban/unban.
All actions are logged to #mod-logs.
"""

import discord
from discord.ext import commands
from discord import app_commands

import logging
from datetime import timedelta

from core import utils
from database import db

log = logging.getLogger(__name__)


def _staff_only(interaction: discord.Interaction) -> bool:
    cfg = interaction.client.cfg
    return (
        utils.has_role(interaction.user, cfg.role_staff) or
        utils.has_role(interaction.user, cfg.role_owner)
    )


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def cfg(self):
        return self.bot.cfg

    async def _mod_log(self, guild, action: str, moderator, target, reason: str, extra: str = ""):
        fields = [
            ("Action",    action,              True),
            ("Moderator", str(moderator),      True),
            ("Target",    f"{target} (`{target.id}`)", True),
            ("Reason",    reason or "No reason given", False),
        ]
        if extra:
            fields.append(("Details", extra, False))
        embed = utils.embed_log(f"🔨 Moderation — {action}", fields, colour=utils.COLOUR_DANGER)
        await utils.log_to_channel(guild, self.cfg.channel("mod_logs"), embed)

    # ── Kick ──────────────────────────────────────────────────────────────────

    @app_commands.command(name="kick", description="[Staff] Kick a member from the server.")
    @app_commands.describe(member="The member to kick", reason="Reason for kick")
    async def kick(self, interaction: discord.Interaction, member: discord.Member, reason: str = None):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        if member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                embed=utils.embed_error("Cannot Kick", "You cannot kick someone with an equal or higher role."),
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        await utils.safe_send_dm(
            member,
            embed=utils.embed_error(
                f"Kicked from {interaction.guild.name}",
                f"You have been kicked.\n**Reason:** {reason or 'No reason given'}"
            )
        )

        try:
            await member.kick(reason=reason)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", "I don't have permission to kick that member."), ephemeral=True
            )
            return

        await self._mod_log(interaction.guild, "Kick", interaction.user, member, reason)
        await interaction.followup.send(
            embed=utils.embed_success("Kicked", f"{member} has been kicked."), ephemeral=True
        )

    # ── Ban ───────────────────────────────────────────────────────────────────

    @app_commands.command(name="ban", description="[Staff] Ban a member from the server.")
    @app_commands.describe(member="The member to ban", reason="Reason", delete_messages="Days of messages to delete (0–7)")
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = None,
        delete_messages: app_commands.Range[int, 0, 7] = 0
    ):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        if member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                embed=utils.embed_error("Cannot Ban", "You cannot ban someone with an equal or higher role."),
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        await utils.safe_send_dm(
            member,
            embed=utils.embed_error(
                f"Banned from {interaction.guild.name}",
                f"You have been banned.\n**Reason:** {reason or 'No reason given'}"
            )
        )

        try:
            await member.ban(reason=reason, delete_message_days=delete_messages)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", "I don't have permission to ban that member."), ephemeral=True
            )
            return

        await self._mod_log(interaction.guild, "Ban", interaction.user, member, reason)
        await interaction.followup.send(
            embed=utils.embed_success("Banned", f"{member} has been banned."), ephemeral=True
        )

    # ── Unban ─────────────────────────────────────────────────────────────────

    @app_commands.command(name="unban", description="[Staff] Unban a user by ID.")
    @app_commands.describe(user_id="The user ID to unban", reason="Reason")
    async def unban(self, interaction: discord.Interaction, user_id: str, reason: str = None):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        try:
            uid = int(user_id)
        except ValueError:
            await interaction.response.send_message(
                embed=utils.embed_error("Invalid ID", "That doesn't look like a valid user ID."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            user = await self.bot.fetch_user(uid)
            await interaction.guild.unban(user, reason=reason)
        except discord.NotFound:
            await interaction.followup.send(
                embed=utils.embed_error("Not Found", "That user is not banned or doesn't exist."), ephemeral=True
            )
            return
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", "I don't have permission to unban users."), ephemeral=True
            )
            return

        await self._mod_log(interaction.guild, "Unban", interaction.user, user, reason)
        await interaction.followup.send(
            embed=utils.embed_success("Unbanned", f"<@{uid}> has been unbanned."), ephemeral=True
        )

    # ── Mute (timeout) ────────────────────────────────────────────────────────

    @app_commands.command(name="mute", description="[Staff] Timeout (mute) a member.")
    @app_commands.describe(member="Member to mute", duration_minutes="Duration in minutes", reason="Reason")
    async def mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration_minutes: app_commands.Range[int, 1, 40320],  # max 28 days
        reason: str = None
    ):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            until = discord.utils.utcnow() + timedelta(minutes=duration_minutes)
            await member.timeout(until, reason=reason)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", "I don't have permission to timeout that member."), ephemeral=True
            )
            return

        await self._mod_log(
            interaction.guild, "Mute (Timeout)", interaction.user, member, reason,
            extra=f"Duration: {duration_minutes} minute(s)"
        )
        await interaction.followup.send(
            embed=utils.embed_success("Muted", f"{member} has been timed out for {duration_minutes} minute(s)."),
            ephemeral=True
        )

    # ── Unmute ────────────────────────────────────────────────────────────────

    @app_commands.command(name="unmute", description="[Staff] Remove a member's timeout.")
    @app_commands.describe(member="Member to unmute", reason="Reason")
    async def unmute(self, interaction: discord.Interaction, member: discord.Member, reason: str = None):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            await interaction.followup.send(
                embed=utils.embed_error("Failed", "I don't have permission to remove that timeout."), ephemeral=True
            )
            return

        await self._mod_log(interaction.guild, "Unmute", interaction.user, member, reason)
        await interaction.followup.send(
            embed=utils.embed_success("Unmuted", f"{member}'s timeout has been removed."), ephemeral=True
        )

    # ── Warn ──────────────────────────────────────────────────────────────────

    @app_commands.command(name="warn", description="[Staff] Issue a warning to a member.")
    @app_commands.describe(member="Member to warn", reason="Reason for the warning")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        warn_id = await db.add_warning(member.id, interaction.user.id, reason, utils.utcnow())
        warnings = await db.get_warnings(member.id)

        await utils.safe_send_dm(
            member,
            embed=utils.embed_warning(
                f"⚠️ Warning in {interaction.guild.name}",
                f"You have received a warning.\n**Reason:** {reason}\n\n"
                f"You now have **{len(warnings)}** warning(s) on record."
            )
        )

        await self._mod_log(
            interaction.guild, "Warn", interaction.user, member, reason,
            extra=f"Warning #{warn_id} | Total: {len(warnings)}"
        )
        await interaction.followup.send(
            embed=utils.embed_success(
                "Warning Issued",
                f"{member} has been warned. They now have **{len(warnings)}** warning(s)."
            ),
            ephemeral=True
        )

    @app_commands.command(name="warnings", description="[Staff] View warnings for a member.")
    @app_commands.describe(member="The member to check")
    async def warnings(self, interaction: discord.Interaction, member: discord.Member):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        warns = await db.get_warnings(member.id)

        if not warns:
            await interaction.followup.send(
                embed=utils.embed_info("No Warnings", f"{member} has no warnings on record."), ephemeral=True
            )
            return

        e = discord.Embed(
            title=f"Warnings — {member}",
            colour=utils.COLOUR_WARNING
        )
        for w in warns[:10]:
            e.add_field(
                name=f"#{w['id']} — {w['issued_at'][:10]}",
                value=f"**Reason:** {w['reason']}\n**By:** <@{w['moderator_id']}>",
                inline=False
            )
        if len(warns) > 10:
            e.set_footer(text=f"Showing 10 of {len(warns)} warnings.")
        await interaction.followup.send(embed=e, ephemeral=True)

    @app_commands.command(name="clear-warnings", description="[Staff] Clear all warnings for a member.")
    @app_commands.describe(member="The member whose warnings to clear")
    async def clear_warnings(self, interaction: discord.Interaction, member: discord.Member):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        count = await db.clear_warnings(member.id)

        await self._mod_log(
            interaction.guild, "Clear Warnings", interaction.user, member,
            f"Cleared {count} warning(s)"
        )
        await interaction.followup.send(
            embed=utils.embed_success("Cleared", f"Cleared **{count}** warning(s) for {member}."),
            ephemeral=True
        )

    # ── Commission ban ────────────────────────────────────────────────────────

    @app_commands.command(name="commission-ban", description="[Staff] Ban a user from commissions.")
    @app_commands.describe(member="The member to commission-ban", reason="Reason")
    async def commission_ban(self, interaction: discord.Interaction, member: discord.Member, reason: str = None):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        # Apply Commission Banned role
        ban_role = utils.get_role(interaction.guild, self.cfg.role_commission_banned)
        if ban_role:
            try:
                await member.add_roles(ban_role, reason=f"Commission ban by {interaction.user}")
            except discord.Forbidden:
                await interaction.followup.send(
                    embed=utils.embed_error("Failed", "Could not assign Commission Banned role."), ephemeral=True
                )
                return

        await db.add_commission_ban(member.id, reason, interaction.user.id, utils.utcnow())

        await utils.safe_send_dm(
            member,
            embed=utils.embed_error(
                "Commission Banned",
                f"You have been banned from commissions in this server.\n"
                f"**Reason:** {reason or 'No reason given'}\n\n"
                "You may still access the server, but cannot open commission tickets."
            )
        )

        await self._mod_log(interaction.guild, "Commission Ban", interaction.user, member, reason)
        await interaction.followup.send(
            embed=utils.embed_success("Commission Banned", f"{member} has been commission banned."),
            ephemeral=True
        )

    @app_commands.command(name="commission-unban", description="[Staff] Remove a commission ban.")
    @app_commands.describe(member="The member to unban from commissions")
    async def commission_unban(self, interaction: discord.Interaction, member: discord.Member):
        if not _staff_only(interaction):
            await interaction.response.send_message(
                embed=utils.embed_error("No Permission", "Staff only."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        # Remove Commission Banned role
        ban_role = utils.get_role(interaction.guild, self.cfg.role_commission_banned)
        if ban_role and ban_role in member.roles:
            try:
                await member.remove_roles(ban_role, reason=f"Commission unban by {interaction.user}")
            except discord.Forbidden:
                pass

        await db.remove_commission_ban(member.id)

        await utils.safe_send_dm(
            member,
            embed=utils.embed_success(
                "Commission Ban Lifted",
                "Your commission ban has been removed. You can now open tickets again."
            )
        )

        await self._mod_log(interaction.guild, "Commission Unban", interaction.user, member, "Ban removed")
        await interaction.followup.send(
            embed=utils.embed_success("Unbanned", f"{member}'s commission ban has been removed."),
            ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
