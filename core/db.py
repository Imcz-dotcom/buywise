"""The store: the shortlist and the price alerts, in SQLite.

This is the half of the environment the agent **writes to**. Browsing the
catalog is read-only, but shortlisting a listing and setting a price alert
both mutate state that has to survive a restart — otherwise "keep an eye on
this one" means nothing the moment the process exits.

BuyWise recommends rather than buys, so there are no orders here and no
payment: everything in this file is a note-to-self the user can undo.

A shortlist row carries **who it's for**. Most of what people shop for here
is a gift, and a shortlist that mixes a present for your girlfriend with one
for your grandparents isn't a shortlist of anything — the comparison only
means something within a list for one person. So the recipient is stored
alongside the listing rather than inferred at render time, which also lets
the agent put things on the right list as it finds them.

SQLite is deliberate: it ships with Python, needs no server or connection
string, and is a single file on disk, so `docker compose up` stays one
command. Postgres would buy nothing at this scale.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Repo root — next to pyproject.toml, not inside the package, and not above
# the repo either: a database written to the parent directory escapes both
# .gitignore and `docker compose down`. Override with BUYWISE_DB.
#   core/db.py -> core/ -> <repo root>
_DEFAULT_DB = Path(__file__).resolve().parent.parent / "buywise.db"
DB_PATH = Path(os.getenv("BUYWISE_DB", _DEFAULT_DB))

# The list a shortlist row lands on when nobody has said who it's for. Shown
# as its own group, so an unassigned item is visible rather than silently
# filed under someone.
UNASSIGNED = "Unassigned"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cart_items (
    product_id  TEXT PRIMARY KEY,
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    -- Who this is for: 'Girlfriend', 'Parents', 'Mum', 'Unassigned'. Free
    -- text, not an enum — the catalog's four gift tags are a starting point,
    -- not the set of people a user might shop for.
    recipient   TEXT NOT NULL DEFAULT 'Unassigned',
    -- The delivered cost when it was shortlisted. This is the whole reason
    -- the store exists for a read-only catalog: "the price changed" is not a
    -- fact about the catalog, it is a fact about the catalog *and what you
    -- last saw*. Without a remembered number there is nothing to compare
    -- today's price against, and no drop to report.
    price_at_add REAL,
    added_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS price_alerts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id    TEXT NOT NULL,
    target_price  REAL NOT NULL,
    created_at    TEXT NOT NULL,
    -- When the price was first observed at or below the target, and whether
    -- the user has seen that. Without these an alert can only ever answer
    -- "is it cheap right now?", which is not what an alert is for: the whole
    -- point is to tell you about a moment you weren't watching.
    triggered_at  TEXT,
    triggered_price REAL,
    seen          INTEGER NOT NULL DEFAULT 0,
    -- What it cost when the watch was set, so the page can say "down RM162
    -- since you started watching" rather than only "target met".
    created_price REAL,
    UNIQUE (product_id, target_price)
);

"""

# Columns added to price_alerts after the first release. SQLite has no
# "ADD COLUMN IF NOT EXISTS", and CREATE TABLE IF NOT EXISTS silently does
# nothing on an existing table — so a database created before this change
# would keep working right up until the first query mentioning a new column.
_MIGRATIONS = {
    "price_alerts": {
        "triggered_at": "TEXT",
        "triggered_price": "REAL",
        "seen": "INTEGER NOT NULL DEFAULT 0",
        "created_price": "REAL",
    },
    "cart_items": {
        "recipient": "TEXT NOT NULL DEFAULT 'Unassigned'",
        "price_at_add": "REAL",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables if they don't exist, and add any new columns. Safe to
    call repeatedly — it runs on every app startup."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, columns in _MIGRATIONS.items():
            existing = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for column, definition in columns.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


# --- cart -------------------------------------------------------------------

def add_to_cart(
    product_id: str,
    quantity: int = 1,
    recipient: str = UNASSIGNED,
    price: float | None = None,
) -> None:
    """Add to the shortlist, or bump the quantity if it's already there.

    Re-adding something that's already on a list also *moves* it to the
    recipient given. That's the behaviour people expect from "put this one on
    my dad's list too" — the alternative, silently leaving it where it was,
    looks like the click did nothing.
    """
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO cart_items
                (product_id, quantity, recipient, price_at_add, added_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(product_id)
            DO UPDATE SET quantity  = quantity + excluded.quantity,
                          recipient = excluded.recipient
            """,
            (product_id, quantity, recipient or UNASSIGNED, price, _now()),
        )


def set_cart_recipient(product_id: str, recipient: str) -> bool:
    """Move one shortlist row onto someone else's list. True if it moved."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE cart_items SET recipient = ? WHERE product_id = ?",
            (recipient or UNASSIGNED, product_id),
        )
        return cur.rowcount > 0


def set_cart_quantity(product_id: str, quantity: int) -> bool:
    """Set a line's quantity outright (as opposed to adding to it).

    The agent only ever *adds*, but the cart page has a quantity stepper, and
    "set to 2" is not expressible as a sequence of adds once you can also go
    down. Returns True if a line was updated.
    """
    with connect() as conn:
        cur = conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE product_id = ?",
            (quantity, product_id),
        )
        return cur.rowcount > 0


def remove_from_cart(product_id: str) -> bool:
    """Remove a line entirely. Returns True if something was removed."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM cart_items WHERE product_id = ?", (product_id,))
        return cur.rowcount > 0


def cart_rows() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT product_id, quantity, recipient, price_at_add FROM cart_items "
            "ORDER BY recipient, added_at"
        ).fetchall()
    return [dict(r) for r in rows]


def clear_cart() -> None:
    """Empty the shortlist."""
    with connect() as conn:
        conn.execute("DELETE FROM cart_items")


# --- price alerts -----------------------------------------------------------

def add_alert(
    product_id: str, target_price: float, price: float | None = None
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO price_alerts "
            "(product_id, target_price, created_at, created_price) "
            "VALUES (?, ?, ?, ?)",
            (product_id, target_price, _now(), price),
        )


def remove_alert(product_id: str, target_price: float | None = None) -> int:
    """Stop watching a listing. Without a target, drops every alert on it.
    Returns how many were removed."""
    with connect() as conn:
        if target_price is None:
            cur = conn.execute(
                "DELETE FROM price_alerts WHERE product_id = ?", (product_id,)
            )
        else:
            cur = conn.execute(
                "DELETE FROM price_alerts WHERE product_id = ? AND target_price = ?",
                (product_id, target_price),
            )
        return cur.rowcount


def mark_alert_triggered(alert_id: int, price: float) -> None:
    """Stamp the moment the target was first met.

    Only the *first* time: an alert that fires, is seen, and then dips again
    shouldn't keep re-announcing itself, and the price that mattered is the
    one that met the target, not whatever it happens to be when you look.
    """
    with connect() as conn:
        conn.execute(
            "UPDATE price_alerts SET triggered_at = ?, triggered_price = ? "
            "WHERE id = ? AND triggered_at IS NULL",
            (_now(), price, alert_id),
        )


def mark_alerts_seen() -> int:
    """Acknowledge every fired alert. Returns how many were newly acknowledged."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE price_alerts SET seen = 1 WHERE triggered_at IS NOT NULL AND seen = 0"
        )
        return cur.rowcount


def reset() -> None:
    """Wipe all store state — the shortlist and every alert.

    Exists for demos: it lets you start a recording from a clean slate
    without deleting the database file out from under a running container.
    """
    with connect() as conn:
        conn.executescript("DELETE FROM cart_items; DELETE FROM price_alerts;")


def list_alerts() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, product_id, target_price, created_at, created_price, "
            "triggered_at, triggered_price, seen FROM price_alerts "
            "ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]
