"""
bot.py
Entry point for the Commission Bot.

Startup sequence:
  1. Load .env (BOT_TOKEN)
  2. Load and validate config.json
  3. Initialise SQLite database
  4. Create bot with required intents
  5. Register persistent views (before bot is ready)
  6. Load all cogs
  7. On first ready: sync slash commands to guild (instant) and globally (backup)
  8. Start the bot

Fix notes:
  - Commands are registered globally (no guild= on decorators).
  - on_ready does copy_global_to(guild) + tree.sync(guild) for instant availability.
  - This is the correct pattern — guild-specific decorators with a wrong ID cause
    commands to silently not appear, which was the root cause of /faq not responding.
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

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ]
)
log = logging.getLogger("bot")

# ── Environment ───────────────────────────────────────────────────────────────
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    log.critical("BOT_TOKEN is not set. Set it in Railway Variables or .env for local dev.")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────────────────────
try:
    cfg = load_config("config.json")
    log.info("Config loaded. Guild: %s | Terms: %s", cfg.guild_id, cfg.terms_version)
except (FileNotFoundError, ValueError) as e:
    log.critical("Config error:\n%s", e)
    sys.exit(1)

# ── Intents ───────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.members         = True   # on_member_join + role management
intents.message_content = True   # reading message content in on_message
intents.messages        = True
intents.guilds          = True
intents.dm_messages     = True


# ── Bot class ─────────────────────────────────────────────────────────────────
class CommissionBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!__unused__",
            intents=intents,
            help_command=None,
        )
        self.cfg = cfg
        self._synced = False

    async def setup_hook(self):
        log.info("Running setup_hook...")
        await init_db()
        self._register_persistent_views()
        await self._load_cogs()

    def _register_persistent_views(self):
        """
        Persistent views must be registered before the bot is fully ready
        so that buttons from previous sessions continue to work after restarts.
        Only views with static custom_ids need registering here.
        """
        from views.verification_views import VerifyView
        from views.ticket_views import HireMeView, TicketControlView

        self.add_view(VerifyView())
        self.add_view(HireMeView())
        self.add_view(TicketControlView())
        log.info("Persistent views registered.")

    async def _load_cogs(self):
        cogs = [
            "cogs.verification",
            "cogs.tickets",
            "cogs.transcripts",
            "cogs.moderation",
            "cogs.reviews",
            "cogs.payments",
            "cogs.reminders",
            "cogs.knowledge",   # /faq /pricing /process /embed /setup-verify live here
        ]
        for cog in cogs:
            try:
                await self.load_extension(cog)
                log.info("✓ Loaded: %s", cog)
            except Exception as e:
                log.error("✗ Failed to load %s: %s", cog, e, exc_info=True)

    async def on_ready(self):
        log.info("Logged in as %s (ID: %s)", self.user, self.user.id)

        if not self._synced:
            guild = discord.Object(id=cfg.guild_id)

            # Copy all globally registered commands to the guild, then sync.
            # This gives instant availability (guild sync) while also keeping
            # commands globally registered (fallback, ~1hr propagation).
            self.tree.copy_global_to(guild=guild)
            guild_synced = await self.tree.sync(guild=guild)
            log.info("Guild sync: %d commands → guild %s", len(guild_synced), cfg.guild_id)

            # Also push a global sync so commands appear in DMs and other contexts.
            # This runs in the background and doesn't block startup.
            asyncio.create_task(self._global_sync())

            self._synced = True

        log.info("Bot ready ✓")

    async def _global_sync(self):
        try:
            global_synced = await self.tree.sync()
            log.info("Global sync: %d commands registered.", len(global_synced))
        except Exception as e:
            log.warning("Global sync failed (non-critical): %s", e)

    async def on_guild_join(self, guild: discord.Guild):
        if guild.id != cfg.guild_id:
            log.warning(
                "Added to unexpected guild: %s (%s). "
                "Consider restricting OAuth scopes to prevent this.",
                guild.name, guild.id
            )

    async def on_error(self, event_method: str, *args, **kwargs):
        log.error("Unhandled error in event '%s'", event_method, exc_info=True)

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError
    ):
        log.error(
            "App command error [%s] by %s: %s",
            interaction.command.name if interaction.command else "unknown",
            interaction.user,
            error,
            exc_info=True
        )

        msg = "An unexpected error occurred. Please try again or contact staff."

        if isinstance(error, discord.app_commands.CommandOnCooldown):
            msg = f"Slow down! Try again in **{error.retry_after:.1f}s**."
        elif isinstance(error, discord.app_commands.MissingPermissions):
            msg = "You don't have permission to use this command."
        elif isinstance(error, discord.app_commands.BotMissingPermissions):
            msg = f"I'm missing permissions: `{', '.join(error.missing_permissions)}`"

        embed = discord.Embed(description=f"❌ {msg}", colour=0xED4245)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except discord.HTTPException:
            pass


# ── Entry point ───────────────────────────────────────────────────────────────
async def main():
    async with CommissionBot() as bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
