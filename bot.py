"""
bot.py
Entry point for the Commission Bot.

Startup sequence:
  1. Load .env (BOT_TOKEN)
  2. Load and validate config.json
  3. Initialise SQLite database
  4. Create bot with required intents
  5. Register persistent views (must happen before bot is ready)
  6. Load all cogs
  7. Sync slash commands to the guild on first ready
  8. Start the bot
"""

import asyncio
import logging
import os
import sys

import discord
from discord.ext import commands
from dotenv import load_dotenv

from core.config import load_config
from database.db import init_db

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ]
)
log = logging.getLogger("bot")

# ── Load environment ──────────────────────────────────────────────────────────
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    log.critical("BOT_TOKEN is not set in .env — cannot start.")
    sys.exit(1)

# ── Load and validate config ──────────────────────────────────────────────────
try:
    cfg = load_config("config.json")
    log.info("Config loaded. Guild: %s | Terms version: %s", cfg.guild_id, cfg.terms_version)
except (FileNotFoundError, ValueError) as e:
    log.critical("Config error:\n%s", e)
    sys.exit(1)

# ── Intents ───────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.members   = True   # Required for on_member_join and role management
intents.message_content = True  # Required for reading message content in on_message
intents.messages  = True
intents.guilds    = True
intents.dm_messages = True

# ── Bot ───────────────────────────────────────────────────────────────────────
class CommissionBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!__unused__",  # Slash commands only; prefix is a no-op
            intents=intents,
            help_command=None,
        )
        self.cfg = cfg
        self._synced = False

    async def setup_hook(self):
        """
        Called once before the bot connects. We:
          1. Initialise the database
          2. Register persistent views
          3. Load all cogs
        """
        log.info("Running setup_hook...")

        # Database
        await init_db()

        # Persistent views must be added before the bot is ready
        # so that interactions from previous sessions are handled correctly.
        self._register_persistent_views()

        # Load cogs
        cogs = [
            "cogs.verification",
            "cogs.tickets",
            "cogs.transcripts",
            "cogs.moderation",
            "cogs.reviews",
            "cogs.payments",
            "cogs.reminders",
            "cogs.knowledge",
        ]
        for cog in cogs:
            try:
                await self.load_extension(cog)
                log.info("Loaded cog: %s", cog)
            except Exception as e:
                log.error("Failed to load cog %s: %s", cog, e, exc_info=True)

    def _register_persistent_views(self):
        """
        Register all persistent views so their buttons work after restarts.
        Views with dynamic custom_ids (like StaffCancelApprovalView) are handled
        via on_interaction dispatching — they don't need pre-registration here
        because their custom_ids contain the ticket ID and are matched dynamically.
        """
        from views.verification_views import VerifyView
        from views.ticket_views import HireMeView, TicketControlView

        self.add_view(VerifyView())
        self.add_view(HireMeView())
        self.add_view(TicketControlView())

        log.info("Persistent views registered.")

    async def on_ready(self):
        log.info("Logged in as %s (ID: %s)", self.user, self.user.id)

        if not self._synced:
            # Sync slash commands to the specific guild for instant availability.
            # Global sync can take up to 1 hour to propagate — guild sync is instant.
            guild = discord.Object(id=cfg.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d slash commands to guild %s.", len(synced), cfg.guild_id)
            self._synced = True

        log.info("Bot is ready.")

    async def on_guild_join(self, guild: discord.Guild):
        if guild.id != cfg.guild_id:
            log.warning(
                "Bot was added to unexpected guild %s (%s). "
                "Consider restricting the bot's OAuth scopes.",
                guild.name, guild.id
            )

    async def on_error(self, event_method: str, *args, **kwargs):
        log.error("Unhandled error in event %s", event_method, exc_info=True)

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError
    ):
        """Global slash command error handler."""
        log.error("App command error in %s: %s", interaction.command, error, exc_info=True)

        msg = "An unexpected error occurred. Please try again or contact staff."

        if isinstance(error, discord.app_commands.CommandOnCooldown):
            msg = f"You're doing that too fast. Try again in {error.retry_after:.1f}s."
        elif isinstance(error, discord.app_commands.MissingPermissions):
            msg = "You don't have permission to use this command."
        elif isinstance(error, discord.app_commands.BotMissingPermissions):
            msg = f"I'm missing permissions to do that: `{', '.join(error.missing_permissions)}`"

        try:
            if interaction.response.is_done():
                await interaction.followup.send(
                    embed=discord.Embed(description=f"❌ {msg}", colour=0xED4245),
                    ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    embed=discord.Embed(description=f"❌ {msg}", colour=0xED4245),
                    ephemeral=True
                )
        except discord.HTTPException:
            pass


# ── Run ───────────────────────────────────────────────────────────────────────
async def main():
    async with CommissionBot() as bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
