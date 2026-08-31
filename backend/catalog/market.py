"""The live view of the catalog: base data plus whatever the market has done to it.

``loader`` reads ``products.json``, which is committed, generated from a fixed
seed, and never changes — that's what makes the demo reproducible and lets
tests assert exact values. But a price alert against a catalog that can't move
is decoration: "tell me when this drops below RM1,200" can only ever answer
"it already is" or "it never will be".

So prices move here instead, in a delta layer in SQLite. The base file stays
immutable; ``price_overrides`` holds the current price of anything that has
moved, and every read in this module composes the two. An empty override table
means the catalog exactly as committed, which is the state every test starts in.

**Everything that reads a price should read it from here, not from loader.**
Otherwise the cart prices an item at one number while the alert watches
another — the kind of split-brain bug that only shows up once the data starts
changing underneath you.

The market moves when something calls :func:`tick`. There is no scheduler: a
background job that silently changed prices would make every test flaky and
every demo unrepeatable, and it would hide the one thing worth showing — that
the alert fires because the price crossed the line, not because time passed.
"""

from __future__ import annotations

import random
from typing import Any

from catalog import loader
from store import db

# What one market movement can do to a listing.
#
# Most days a price barely moves; occasionally a shop runs a sale, which is
# the event alerts exist to catch. Without the sale branch, drift alone would
# take dozens of ticks to cross a target anyone would actually set, and the
# feature would look broken when it was merely slow.
_SALE_CHANCE = 0.18
_SALE_RANGE = (0.86, 0.95)      # a sale takes 5-14% off
_DRIFT_RANGE = (0.985, 1.012)   # otherwise it wanders slightly, upward-biased

# Prices are pinned to a band around the catalog price. Unbounded random walks
# eventually reach absurd numbers, and a headphone at RM12 makes the whole
# catalog read as broken.
_FLOOR = 0.62
_CEILING = 1.18


def _live_price(product: dict, overrides: dict[str, float]) -> float:
    return overrides.get(product["id"], product["price"])


def _apply(product: dict, overrides: dict[str, float]) -> dict:
    """Return the listing at its current price, or the original if unmoved."""
    price = overrides.get(product["id"])
    if price is None:
        return product
    return {
        **product,
        "price": price,
        "total_cost": round(price + product["shipping"], 2),
        "catalog_price": product["price"],
        "price_moved": round(price - product["price"], 2),
    }


def all_products() -> list[dict]:
    overrides = db.price_overrides()
    return [_apply(p, overrides) for p in loader.all_products()]


def get_product(product_id: str) -> dict | None:
    product = loader.get_product(product_id)
    return _apply(product, db.price_overrides()) if product else None


def search(query: str = "", **filters: Any) -> list[dict]:
    """Search at live prices.

    ``loader.search`` does the matching and ranking; the only thing that
    changes here is which number counts as "the price". That matters for more
    than display: ``max_price`` has to filter on what the listing costs *now*,
    and the cheapest-first ordering has to use the same number, or a listing
    that just went on sale would sort as though it hadn't.
    """
    overrides = db.price_overrides()

    def price_of(product: dict) -> float:
        return round(_live_price(product, overrides) + product["shipping"], 2)

    results = loader.search(query, price_of=price_of, **filters)
    return [_apply(p, overrides) for p in results]


def price_history(product_id: str) -> list[dict]:
    """The committed six-month history, plus today if the price has moved.

    The trend summary the agent reasons over would otherwise stop at the
    catalog price and miss the very drop that fired the alert.
    """
    points = list(loader.price_history(product_id))
    override = db.price_overrides().get(product_id)
    if override is None or not points:
        return points
    if abs(points[-1]["price"] - override) < 0.005:
        return points
    return points + [{"date": "now", "price": override}]


def tick(rng: random.Random | None = None) -> dict[str, Any]:
    """Move the market one step and return what changed.

    Seeded from the tick counter, so tick 5 always produces tick 5's prices —
    the market is lively without being unrepeatable.
    """
    ticks = db.bump_market_tick()
    rng = rng or random.Random(f"buywise-market-{ticks}")

    overrides = db.price_overrides()
    changed = 0
    fell = 0

    for product in loader.all_products():
        base = product["price"]
        current = overrides.get(product["id"], base)

        if rng.random() < _SALE_CHANCE:
            factor = rng.uniform(*_SALE_RANGE)
        else:
            factor = rng.uniform(*_DRIFT_RANGE)

        moved = round(min(max(current * factor, base * _FLOOR), base * _CEILING), 2)
        if abs(moved - current) < 0.01:
            continue

        db.set_price_override(product["id"], moved)
        changed += 1
        fell += moved < current

    return {"tick": ticks, "listings_changed": changed, "listings_cheaper": fell}
