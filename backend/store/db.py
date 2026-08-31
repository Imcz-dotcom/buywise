"""SQLite-backed store state: cart, orders, price alerts.

This is the half of the environment the agent **writes to**. Browsing the
catalog is read-only, but adding to a cart, placing an order and setting a
price alert all mutate state that has to survive a restart — otherwise
"place my order" means nothing the moment the process exits.

SQLite is deliberate: it ships with Python, needs no server or connection
string, and is a single file on disk, so `docker compose up` stays one
command. Postgres would buy nothing at this scale.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(os.getenv("BUYWISE_DB", Path(__file__).resolve().parent.parent / "buywise.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS cart_items (
    product_id  TEXT PRIMARY KEY,
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    added_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_ref   TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    total       REAL NOT NULL,
    placed_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    order_ref   TEXT NOT NULL REFERENCES orders(order_ref),
    product_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    quantity    INTEGER NOT NULL,
    unit_price  REAL NOT NULL,
    shipping    REAL NOT NULL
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
    UNIQUE (product_id, target_price)
);

-- The live price of a listing, when it differs from the committed catalog.
-- products.json stays immutable and byte-reproducible (tests assert exact
-- values against it); anything the market does to a price lands here instead,
-- as a delta layer on top. Empty table == catalog prices, untouched.
CREATE TABLE IF NOT EXISTS price_overrides (
    product_id  TEXT PRIMARY KEY,
    price       REAL NOT NULL,
    updated_at  TEXT NOT NULL
);

-- One row, ever. `ticks` counts how many times the market has moved, and
-- doubles as the RNG seed, so a given tick number always produces the same
-- prices — the market is lively but not unrepeatable.
CREATE TABLE IF NOT EXISTS market_state (
    id     INTEGER PRIMARY KEY CHECK (id = 1),
    ticks  INTEGER NOT NULL DEFAULT 0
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
        conn.execute("INSERT OR IGNORE INTO market_state (id, ticks) VALUES (1, 0)")


# --- cart -------------------------------------------------------------------

def add_to_cart(product_id: str, quantity: int = 1) -> None:
    """Add to the cart, or bump the quantity if it's already there."""
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO cart_items (product_id, quantity, added_at)
            VALUES (?, ?, ?)
            ON CONFLICT(product_id)
            DO UPDATE SET quantity = quantity + excluded.quantity
            """,
            (product_id, quantity, _now()),
        )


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
            "SELECT product_id, quantity FROM cart_items ORDER BY added_at"
        ).fetchall()
    return [dict(r) for r in rows]


def clear_cart() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM cart_items")


# --- orders -----------------------------------------------------------------

def create_order(items: list[dict[str, Any]], total: float) -> str:
    """Record an order and return its reference. Caller clears the cart."""
    order_ref = f"BW-{uuid.uuid4().hex[:8].upper()}"
    with connect() as conn:
        conn.execute(
            "INSERT INTO orders (order_ref, status, total, placed_at) VALUES (?, ?, ?, ?)",
            (order_ref, "confirmed", total, _now()),
        )
        conn.executemany(
            """
            INSERT INTO order_items
                (order_ref, product_id, name, quantity, unit_price, shipping)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    order_ref,
                    i["product_id"],
                    i["name"],
                    i["quantity"],
                    i["unit_price"],
                    i["shipping"],
                )
                for i in items
            ],
        )
    return order_ref


def get_order(order_ref: str) -> dict[str, Any] | None:
    with connect() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE order_ref = ?", (order_ref,)
        ).fetchone()
        if order is None:
            return None
        items = conn.execute(
            "SELECT product_id, name, quantity, unit_price, shipping "
            "FROM order_items WHERE order_ref = ?",
            (order_ref,),
        ).fetchall()
    return {**dict(order), "items": [dict(i) for i in items]}


def list_orders() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT order_ref, status, total, placed_at FROM orders ORDER BY placed_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


# --- price alerts -----------------------------------------------------------

def add_alert(product_id: str, target_price: float) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO price_alerts (product_id, target_price, created_at) "
            "VALUES (?, ?, ?)",
            (product_id, target_price, _now()),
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


# --- the live market --------------------------------------------------------
# products.json is the base price of everything and never changes. These are
# the deltas on top: what the market has done since.

def price_overrides() -> dict[str, float]:
    with connect() as conn:
        rows = conn.execute("SELECT product_id, price FROM price_overrides").fetchall()
    return {row["product_id"]: row["price"] for row in rows}


def set_price_override(product_id: str, price: float) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO price_overrides (product_id, price, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET price = excluded.price,
                                                  updated_at = excluded.updated_at
            """,
            (product_id, round(price, 2), _now()),
        )


def market_ticks() -> int:
    with connect() as conn:
        row = conn.execute("SELECT ticks FROM market_state WHERE id = 1").fetchone()
    return row["ticks"] if row else 0


def bump_market_tick() -> int:
    """Advance the market clock and return the new tick number."""
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO market_state (id, ticks) VALUES (1, 0)")
        conn.execute("UPDATE market_state SET ticks = ticks + 1 WHERE id = 1")
        row = conn.execute("SELECT ticks FROM market_state WHERE id = 1").fetchone()
    return row["ticks"]


def reset() -> None:
    """Wipe all store state — cart, orders, alerts.

    Exists for demos: it lets you start a recording from a clean slate
    without deleting the database file out from under a running container.
    """
    with connect() as conn:
        conn.executescript(
            "DELETE FROM order_items; DELETE FROM orders; "
            "DELETE FROM cart_items; DELETE FROM price_alerts; "
            "DELETE FROM price_overrides; UPDATE market_state SET ticks = 0;"
        )


def list_alerts() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, product_id, target_price, created_at, triggered_at, "
            "triggered_price, seen FROM price_alerts ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]
