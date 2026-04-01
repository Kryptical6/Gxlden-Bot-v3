"""
database/db.py
Single source of truth for all database access.
Uses aiosqlite for async-safe SQLite on free hosts.

All functions accept a db path parameter so tests can use :memory:.
Default path is "data/commissions.db".

Fix: renamed 'references' column to 'ref_links' — 'references' is a
reserved keyword in SQLite and causes an OperationalError on schema init.
"""

import aiosqlite
import json
import logging
import os
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

DB_PATH = os.environ.get("DB_PATH", "data/commissions.db")

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
    user_id           INTEGER PRIMARY KEY,
    verified_at       TEXT,
    terms_version     TEXT,
    terms_accepted_at TEXT
);

CREATE TABLE IF NOT EXISTS commission_bans (
    user_id   INTEGER PRIMARY KEY,
    reason    TEXT,
    banned_by INTEGER,
    banned_at TEXT
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id             TEXT    PRIMARY KEY,
    channel_id            INTEGER UNIQUE,
    user_id               INTEGER NOT NULL,
    status                TEXT    NOT NULL DEFAULT 'Open',
    opened_at             TEXT,
    closed_at             TEXT,
    commission_type       TEXT,
    budget                TEXT,
    description           TEXT,
    deadline              TEXT,
    ref_links             TEXT,
    payment_method        TEXT,
    payment_status        TEXT    NOT NULL DEFAULT 'Not Discussed',
    terms_version         TEXT,
    completion_note       TEXT,
    completion_proof      TEXT,
    final_amount          TEXT,
    transcript_message_id INTEGER,
    review_requested      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ticket_participants (
    ticket_id TEXT    NOT NULL,
    user_id   INTEGER NOT NULL,
    added_by  INTEGER,
    added_at  TEXT,
    PRIMARY KEY (ticket_id, user_id)
);

CREATE TABLE IF NOT EXISTS ticket_messages (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id          TEXT    NOT NULL,
    user_id            INTEGER NOT NULL,
    direction          TEXT    NOT NULL,
    content            TEXT,
    attachments        TEXT,
    sent_at            TEXT,
    discord_message_id INTEGER,
    suppressed         INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ticket_status_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  TEXT    NOT NULL,
    old_status TEXT,
    new_status TEXT    NOT NULL,
    changed_by INTEGER,
    reason     TEXT,
    changed_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS cancellation_requests (
    ticket_id    TEXT PRIMARY KEY,
    requested_by INTEGER NOT NULL,
    requested_at TEXT    NOT NULL,
    reason       TEXT,
    approved_by  INTEGER,
    resolved_at  TEXT,
    outcome      TEXT
);

CREATE TABLE IF NOT EXISTS warnings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason       TEXT,
    issued_at    TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL,
    ticket_id           TEXT,
    communication       INTEGER NOT NULL,
    speed               INTEGER NOT NULL,
    professionalism     INTEGER NOT NULL,
    quality             INTEGER NOT NULL,
    overall             INTEGER NOT NULL,
    comment             TEXT,
    status              TEXT    NOT NULL DEFAULT 'Pending',
    submitted_at        TEXT    NOT NULL,
    reviewed_by         INTEGER,
    reviewed_at         TEXT,
    approval_message_id INTEGER
);

CREATE TABLE IF NOT EXISTS payment_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  TEXT    NOT NULL,
    old_status TEXT,
    new_status TEXT    NOT NULL,
    updated_by INTEGER NOT NULL,
    updated_at TEXT    NOT NULL,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS reminder_state (
    ticket_id           TEXT PRIMARY KEY,
    last_client_message TEXT,
    last_staff_message  TEXT,
    client_reminded     INTEGER NOT NULL DEFAULT 0,
    staff_reminded      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ticket_counter (
    id    INTEGER PRIMARY KEY CHECK (id = 1),
    count INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO ticket_counter (id, count) VALUES (1, 0);

CREATE TABLE IF NOT EXISTS mod_actions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    action       TEXT    NOT NULL,
    reason       TEXT,
    evidence     TEXT,
    actioned_at  TEXT    NOT NULL
);
"""


async def init_db(path: str = DB_PATH) -> None:
    """Create the database file and run the schema. Safe to call on every startup."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    async with aiosqlite.connect(path) as db:
        await db.executescript(SCHEMA)
        await db.commit()
    log.info("Database initialised at %s", path)


def _row_to_dict(row, cursor) -> Dict[str, Any]:
    """Convert aiosqlite Row to dict using cursor description."""
    if row is None:
        return None
    return {cursor.description[i][0]: row[i] for i in range(len(row))}


# ── Users ─────────────────────────────────────────────────────────────────────

async def get_user(user_id: int, path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def upsert_user_verified(user_id: int, verified_at: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT INTO users (user_id, verified_at)
               VALUES (?, ?)
               ON CONFLICT(user_id) DO UPDATE SET verified_at = excluded.verified_at""",
            (user_id, verified_at)
        )
        await db.commit()


async def upsert_user_terms(user_id: int, version: str, accepted_at: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT INTO users (user_id, terms_version, terms_accepted_at)
               VALUES (?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                   terms_version     = excluded.terms_version,
                   terms_accepted_at = excluded.terms_accepted_at""",
            (user_id, version, accepted_at)
        )
        await db.commit()


# ── Commission bans ───────────────────────────────────────────────────────────

async def get_commission_ban(user_id: int, path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM commission_bans WHERE user_id = ?", (user_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def add_commission_ban(
    user_id: int, reason: str, banned_by: int, banned_at: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT OR REPLACE INTO commission_bans (user_id, reason, banned_by, banned_at)
               VALUES (?, ?, ?, ?)""",
            (user_id, reason, banned_by, banned_at)
        )
        await db.commit()


async def remove_commission_ban(user_id: int, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute("DELETE FROM commission_bans WHERE user_id = ?", (user_id,))
        await db.commit()


# ── Tickets ───────────────────────────────────────────────────────────────────

async def next_ticket_id(path: str = DB_PATH) -> str:
    """Atomically increment and return the next ticket ID as a zero-padded string."""
    async with aiosqlite.connect(path) as db:
        await db.execute("UPDATE ticket_counter SET count = count + 1 WHERE id = 1")
        await db.commit()
        async with db.execute("SELECT count FROM ticket_counter WHERE id = 1") as cur:
            row = await cur.fetchone()
            return f"{row[0]:04d}"


async def create_ticket(ticket: Dict, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT INTO tickets
               (ticket_id, channel_id, user_id, status, opened_at,
                commission_type, budget, description, deadline,
                ref_links, payment_method, terms_version)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ticket["ticket_id"],
                ticket["channel_id"],
                ticket["user_id"],
                ticket.get("status", "Open"),
                ticket["opened_at"],
                ticket.get("commission_type"),
                ticket.get("budget"),
                ticket.get("description"),
                ticket.get("deadline"),
                ticket.get("ref_links"),
                ticket.get("payment_method"),
                ticket.get("terms_version"),
            )
        )
        await db.commit()


async def get_ticket_by_id(ticket_id: str, path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def get_ticket_by_channel(channel_id: int, path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM tickets WHERE channel_id = ?", (channel_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def get_open_ticket_for_user(user_id: int, path: str = DB_PATH) -> Optional[Dict]:
    """Return the active ticket for a user (participant), if any."""
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            """SELECT t.* FROM tickets t
               JOIN ticket_participants p ON t.ticket_id = p.ticket_id
               WHERE p.user_id = ? AND t.status NOT IN ('Closed','Cancelled')""",
            (user_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def get_tickets_by_user(user_id: int, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM tickets WHERE user_id = ? ORDER BY opened_at DESC",
            (user_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


async def get_recent_tickets(limit: int = 10, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM tickets ORDER BY opened_at DESC LIMIT ?", (limit,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


async def update_ticket_status(
    ticket_id: str, new_status: str, changed_by: int,
    reason: str = None, closed_at: str = None, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT status FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ) as cur:
            row = await cur.fetchone()
            old_status = row[0] if row else None

        update_fields = "status = ?"
        params = [new_status]
        if closed_at:
            update_fields += ", closed_at = ?"
            params.append(closed_at)
        params.append(ticket_id)

        await db.execute(
            f"UPDATE tickets SET {update_fields} WHERE ticket_id = ?", params
        )
        await db.execute(
            """INSERT INTO ticket_status_log
               (ticket_id, old_status, new_status, changed_by, reason, changed_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))""",
            (ticket_id, old_status, new_status, changed_by, reason)
        )
        await db.commit()


async def update_ticket_completion(
    ticket_id: str, note: str, proof: str, final_amount: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """UPDATE tickets
               SET completion_note=?, completion_proof=?, final_amount=?,
                   review_requested=1
               WHERE ticket_id=?""",
            (note, proof, final_amount, ticket_id)
        )
        await db.commit()


async def update_ticket_transcript_msg(
    ticket_id: str, message_id: int, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE tickets SET transcript_message_id=? WHERE ticket_id=?",
            (message_id, ticket_id)
        )
        await db.commit()


async def update_ticket_channel(
    ticket_id: str, channel_id: int, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE tickets SET channel_id=? WHERE ticket_id=?",
            (channel_id, ticket_id)
        )
        await db.commit()


# ── Participants ──────────────────────────────────────────────────────────────

async def add_participant(
    ticket_id: str, user_id: int, added_by: int, added_at: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT OR IGNORE INTO ticket_participants (ticket_id, user_id, added_by, added_at)
               VALUES (?,?,?,?)""",
            (ticket_id, user_id, added_by, added_at)
        )
        await db.commit()


async def remove_participant(
    ticket_id: str, user_id: int, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "DELETE FROM ticket_participants WHERE ticket_id=? AND user_id=?",
            (ticket_id, user_id)
        )
        await db.commit()


async def get_participants(ticket_id: str, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM ticket_participants WHERE ticket_id = ?", (ticket_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


# ── Messages ──────────────────────────────────────────────────────────────────

async def log_message(
    ticket_id: str, user_id: int, direction: str,
    content: str, attachments: list,
    sent_at: str, discord_message_id: int,
    suppressed: bool = False,
    path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT INTO ticket_messages
               (ticket_id, user_id, direction, content, attachments,
                sent_at, discord_message_id, suppressed)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                ticket_id, user_id, direction, content,
                json.dumps(attachments), sent_at, discord_message_id,
                1 if suppressed else 0
            )
        )
        await db.commit()


async def get_messages(ticket_id: str, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM ticket_messages WHERE ticket_id = ? ORDER BY id ASC",
            (ticket_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


# ── Cancellations ─────────────────────────────────────────────────────────────

async def create_cancellation_request(
    ticket_id: str, requested_by: int, requested_at: str,
    reason: str = None, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """INSERT OR REPLACE INTO cancellation_requests
               (ticket_id, requested_by, requested_at, reason)
               VALUES (?,?,?,?)""",
            (ticket_id, requested_by, requested_at, reason)
        )
        await db.commit()


async def resolve_cancellation(
    ticket_id: str, approved_by: int, resolved_at: str, outcome: str,
    path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """UPDATE cancellation_requests
               SET approved_by=?, resolved_at=?, outcome=?
               WHERE ticket_id=?""",
            (approved_by, resolved_at, outcome, ticket_id)
        )
        await db.commit()


async def get_cancellation_request(
    ticket_id: str, path: str = DB_PATH
) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM cancellation_requests WHERE ticket_id = ?", (ticket_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


# ── Warnings ──────────────────────────────────────────────────────────────────

async def add_warning(
    user_id: int, moderator_id: int, reason: str, issued_at: str, path: str = DB_PATH
) -> int:
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            "INSERT INTO warnings (user_id, moderator_id, reason, issued_at) VALUES (?,?,?,?)",
            (user_id, moderator_id, reason, issued_at)
        )
        await db.commit()
        return cur.lastrowid


async def get_warnings(user_id: int, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM warnings WHERE user_id = ? ORDER BY issued_at DESC", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


async def clear_warnings(user_id: int, path: str = DB_PATH) -> int:
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            "DELETE FROM warnings WHERE user_id = ?", (user_id,)
        )
        await db.commit()
        return cur.rowcount


# ── Reviews ───────────────────────────────────────────────────────────────────

async def create_review(review: Dict, path: str = DB_PATH) -> int:
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            """INSERT INTO reviews
               (user_id, ticket_id, communication, speed, professionalism,
                quality, overall, comment, status, submitted_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                review["user_id"], review.get("ticket_id"),
                review["communication"], review["speed"],
                review["professionalism"], review["quality"], review["overall"],
                review.get("comment"), "Pending", review["submitted_at"]
            )
        )
        await db.commit()
        return cur.lastrowid


async def get_review(review_id: int, path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM reviews WHERE id = ?", (review_id,)
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def update_review_status(
    review_id: int, status: str, reviewed_by: int, reviewed_at: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE reviews SET status=?, reviewed_by=?, reviewed_at=? WHERE id=?",
            (status, reviewed_by, reviewed_at, review_id)
        )
        await db.commit()


async def set_review_approval_msg(
    review_id: int, message_id: int, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE reviews SET approval_message_id=? WHERE id=?", (message_id, review_id)
        )
        await db.commit()


async def get_approved_reviews(
    limit: int = 50, offset: int = 0, path: str = DB_PATH
) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            """SELECT * FROM reviews WHERE status='Approved'
               ORDER BY reviewed_at DESC LIMIT ? OFFSET ?""",
            (limit, offset)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


async def count_approved_reviews(path: str = DB_PATH) -> int:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM reviews WHERE status='Approved'"
        ) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


async def get_review_averages(path: str = DB_PATH) -> Optional[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            """SELECT
               AVG(communication)   AS avg_comm,
               AVG(speed)           AS avg_speed,
               AVG(professionalism) AS avg_prof,
               AVG(quality)         AS avg_qual,
               AVG(overall)         AS avg_overall,
               COUNT(*)             AS total
               FROM reviews WHERE status='Approved'"""
        ) as cur:
            return _row_to_dict(await cur.fetchone(), cur)


async def has_approved_review_for_ticket(
    user_id: int, ticket_id: str, path: str = DB_PATH
) -> bool:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT id FROM reviews WHERE user_id=? AND ticket_id=? AND status='Approved'",
            (user_id, ticket_id)
        ) as cur:
            return (await cur.fetchone()) is not None


async def has_pending_review_for_ticket(
    user_id: int, ticket_id: str, path: str = DB_PATH
) -> bool:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT id FROM reviews WHERE user_id=? AND ticket_id=? AND status='Pending'",
            (user_id, ticket_id)
        ) as cur:
            return (await cur.fetchone()) is not None


# ── Payment ───────────────────────────────────────────────────────────────────

async def update_payment_status(
    ticket_id: str, new_status: str, updated_by: int,
    updated_at: str, note: str = None, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT payment_status FROM tickets WHERE ticket_id=?", (ticket_id,)
        ) as cur:
            row = await cur.fetchone()
            old_status = row[0] if row else None

        await db.execute(
            "UPDATE tickets SET payment_status=? WHERE ticket_id=?",
            (new_status, ticket_id)
        )
        await db.execute(
            """INSERT INTO payment_log
               (ticket_id, old_status, new_status, updated_by, updated_at, note)
               VALUES (?,?,?,?,?,?)""",
            (ticket_id, old_status, new_status, updated_by, updated_at, note)
        )
        await db.commit()


async def get_payment_log(ticket_id: str, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM payment_log WHERE ticket_id=? ORDER BY id ASC", (ticket_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


# ── Reminders ─────────────────────────────────────────────────────────────────

async def init_reminder_state(ticket_id: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "INSERT OR IGNORE INTO reminder_state (ticket_id) VALUES (?)", (ticket_id,)
        )
        await db.commit()


async def update_reminder_last_client(
    ticket_id: str, ts: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """UPDATE reminder_state
               SET last_client_message=?, client_reminded=0
               WHERE ticket_id=?""",
            (ts, ticket_id)
        )
        await db.commit()


async def update_reminder_last_staff(
    ticket_id: str, ts: str, path: str = DB_PATH
) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            """UPDATE reminder_state
               SET last_staff_message=?, staff_reminded=0
               WHERE ticket_id=?""",
            (ts, ticket_id)
        )
        await db.commit()


async def get_all_reminder_states(path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute("SELECT * FROM reminder_state") as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]


async def set_client_reminded(ticket_id: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE reminder_state SET client_reminded=1 WHERE ticket_id=?", (ticket_id,)
        )
        await db.commit()


async def set_staff_reminded(ticket_id: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "UPDATE reminder_state SET staff_reminded=1 WHERE ticket_id=?", (ticket_id,)
        )
        await db.commit()


async def delete_reminder_state(ticket_id: str, path: str = DB_PATH) -> None:
    async with aiosqlite.connect(path) as db:
        await db.execute(
            "DELETE FROM reminder_state WHERE ticket_id=?", (ticket_id,)
        )
        await db.commit()


# ── Mod actions log ───────────────────────────────────────────────────────────

async def log_mod_action(
    user_id: int, moderator_id: int, action: str,
    reason: str = None, evidence: str = None,
    actioned_at: str = None, path: str = DB_PATH
) -> int:
    async with aiosqlite.connect(path) as db:
        cur = await db.execute(
            """INSERT INTO mod_actions (user_id, moderator_id, action, reason, evidence, actioned_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, moderator_id, action, reason, evidence, actioned_at)
        )
        await db.commit()
        return cur.lastrowid


async def get_mod_actions(user_id: int, path: str = DB_PATH) -> List[Dict]:
    async with aiosqlite.connect(path) as db:
        async with db.execute(
            "SELECT * FROM mod_actions WHERE user_id = ? ORDER BY actioned_at DESC",
            (user_id,)
        ) as cur:
            rows = await cur.fetchall()
            return [_row_to_dict(r, cur) for r in rows]
