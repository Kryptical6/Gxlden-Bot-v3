"""
core/config.py
Loads config.json and exposes a validated Config object.
The bot will not start if required IDs are missing or left at 0.
"""

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Dict

log = logging.getLogger(__name__)

REQUIRED_ROLES     = ["owner", "staff", "newcomers", "commission_banned"]
REQUIRED_CATEGORIES = ["tickets"]
REQUIRED_CHANNELS  = [
    "welcome", "verify", "rules", "terms", "reviews", "general",
    "hire_me", "ticket_logs", "ticket_transcripts",
    "mod_logs", "bot_logs", "review_approval", "staff_chat", "staff_commands"
]


@dataclass
class Config:
    guild_id:      int
    terms_version: str

    roles:      Dict[str, int]
    categories: Dict[str, int]
    channels:   Dict[str, int]

    client_no_reply_hours: int
    staff_no_reply_hours:  int
    ticket_delete_delay_minutes: int

    # Convenience properties
    @property
    def role_owner(self)            -> int: return self.roles["owner"]
    @property
    def role_staff(self)            -> int: return self.roles["staff"]
    @property
    def role_newcomers(self)        -> int: return self.roles["newcomers"]
    @property
    def role_commission_banned(self)-> int: return self.roles["commission_banned"]

    @property
    def category_tickets(self)      -> int: return self.categories["tickets"]

    def channel(self, name: str)    -> int: return self.channels[name]


def load_config(path: str = "config.json") -> Config:
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"config.json not found at '{path}'. "
            "Copy the template and fill in your IDs."
        )

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    errors = []

    guild_id = raw.get("guild_id", 0)
    if not guild_id:
        errors.append("guild_id is not set")

    terms_version = raw.get("terms_version", "")
    if not terms_version:
        errors.append("terms_version is not set")

    roles = raw.get("roles", {})
    for key in REQUIRED_ROLES:
        if not roles.get(key):
            errors.append(f"roles.{key} is not set")

    categories = raw.get("categories", {})
    for key in REQUIRED_CATEGORIES:
        if not categories.get(key):
            errors.append(f"categories.{key} is not set")

    channels = raw.get("channels", {})
    for key in REQUIRED_CHANNELS:
        if not channels.get(key):
            errors.append(f"channels.{key} is not set")

    if errors:
        msg = (
            "config.json has missing or zero values — bot cannot start.\n"
            + "\n".join(f"  • {e}" for e in errors)
        )
        raise ValueError(msg)

    reminders = raw.get("reminders", {})

    return Config(
        guild_id=guild_id,
        terms_version=terms_version,
        roles=roles,
        categories=categories,
        channels=channels,
        client_no_reply_hours=reminders.get("client_no_reply_hours", 24),
        staff_no_reply_hours=reminders.get("staff_no_reply_hours", 48),
        ticket_delete_delay_minutes=raw.get("ticket_delete_delay_minutes", 10),
    )
