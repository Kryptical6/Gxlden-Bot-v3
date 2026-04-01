"""
cogs/verification.py
Handles member join events and the verification flow.
/setup-verify has been moved to cogs/knowledge.py to consolidate
all staff setup commands in one place.
"""

import discord
from discord.ext import commands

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

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.guild.id != self.cfg.guild_id:
            return
        if member.bot:
            return

        dm_embed = discord.Embed(
            title=f"👋 Welcome to {member.guild.name}!",
            description=(
                "To gain access to the server, you need to verify your account.\n\n"
                "Click the **Verify** button below to complete verification.\n\n"
                "If the button doesn't work, head to the **#verify** channel in the server."
            ),
            colour=utils.COLOUR_PRIMARY
        )
        if member.guild.icon:
            dm_embed.set_thumbnail(url=member.guild.icon.url)

        sent = await utils.safe_send_dm(member, embed=dm_embed, view=VerifyView())

        if not sent:
            verify_channel = utils.get_channel(member.guild, self.cfg.channel("verify"))
            if verify_channel:
                fallback_embed = discord.Embed(
                    title="Verification Required",
                    description=(
                        f"{member.mention}, welcome! Your DMs appear to be closed.\n\n"
                        "Please click the **Verify** button below to gain server access."
                    ),
                    colour=utils.COLOUR_WARNING
                )
                try:
                    await verify_channel.send(embed=fallback_embed, view=VerifyView())
                except discord.HTTPException as e:
                    log.error("Failed to post fallback verify message: %s", e)

        log.info("Member joined: %s (%s)", member, member.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(Verification(bot))
