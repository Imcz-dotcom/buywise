"""Side-by-side comparison, and the ranking the agent hands back.

This is the pair of tools behind BuyWise's shortlist: you add a few listings
you're interested in, then ask the agent which one to actually buy.

They split the work the way agent tools should — **the tool supplies facts,
the model supplies judgement**:

* :func:`compare_products` is pure retrieval. It resolves a set of ids into
  one aligned table — delivered cost, seller trust, warranty, stock, and each
  listing's own 90-day price context — so the model reasons over one
  structured payload instead of stitching together six separate lookups.
* :func:`rank_products` is the opposite direction: the model's verdict coming
  *back* through a tool. It could have written the ranking in prose, and then
  the UI would be parsing stars out of English. Making it a tool call means
  the API validates the shape, every entry is checked against the catalog
  before it renders, and an invented product id fails loudly here instead of
  becoming a card for something that doesn't exist.

BuyWise recommends; it never buys. So a ranking is the *end* of the flow, not
a step towards a checkout — which is why it carries a reason and a caveat per
listing rather than a buy button's worth of data.
"""

from __future__ import annotations

from typing import Any

from core.catalog import loader
from core.tools.marketplace import get_price_history

# More than this and the comparison stops being a comparison. Six columns is
# already past what anyone holds in their head, and each one costs the model
# context it should be spending on the reasoning.
MAX_COMPARED = 6

STAR_RANGE = (1.0, 5.0)


def _env(payload: dict[str, Any]) -> dict[str, Any]:
    return {"environment": loader.ENVIRONMENT, **payload}


def _price_context(product_id: str) -> dict[str, Any]:
    """The 90-day summary, or an empty dict if this listing has no history."""
    history = get_price_history(product_id)
    return history["summary"] if history.get("found") else {}


def _row(product: dict[str, Any]) -> dict[str, Any]:
    """One listing, flattened to the fields a comparison actually turns on."""
    seller = loader.seller_info(product["seller"]) or {}
    return {
        "product_id": product["id"],
        "name": product["name"],
        "brand": product["brand"],
        "category": product["category"],
        "platform": product["platform"],
        "seller": product["seller"],
        "price": product["price"],
        "shipping": product["shipping"],
        "total_cost": product["total_cost"],
        "warranty": product["warranty"],
        "in_stock": product["in_stock"],
        "stock_qty": product["stock_qty"],
        "seller_rating": product["seller_rating"],
        "reviews": product["reviews"],
        "seller_trust": {
            "official_store": seller.get("official_store"),
            "verified": seller.get("verified"),
            "years_active": seller.get("years_active"),
            "response_rate": seller.get("response_rate"),
            "fulfillment": seller.get("fulfillment"),
            "warranty_support": seller.get("warranty_support"),
        },
        "price_context": _price_context(product["id"]),
    }


def compare_products(product_ids: list[str]) -> dict[str, Any]:
    """Put several listings side by side on the terms a buyer decides on.

    Args:
        product_ids: Listing ids to compare, from a browse or the shortlist.

    Returns the same fields for every listing — so a difference in the payload
    is a real difference between the listings, not a difference in how much
    was looked up about each. Also flags the obvious extremes (cheapest, best
    reviewed, best price relative to its own history) so the model doesn't
    have to re-derive them, and can spend its reasoning on the trade-off
    instead: the cheapest one is usually the grey import with no warranty.
    """
    if isinstance(product_ids, str):  # models occasionally pass a bare string
        product_ids = [product_ids]
    ids = [str(pid).strip() for pid in (product_ids or []) if str(pid).strip()]
    # Preserve order, drop repeats — asking to compare a listing with itself
    # produces a table with two identical columns and no decision in it.
    ids = list(dict.fromkeys(ids))

    if len(ids) < 2:
        return _env({
            "ok": False,
            "error": "Give at least two listing ids to compare.",
        })
    if len(ids) > MAX_COMPARED:
        return _env({
            "ok": False,
            "error": f"Compare at most {MAX_COMPARED} listings at once.",
            "hint": "Narrow to the strongest few first, then compare those.",
        })

    rows: list[dict[str, Any]] = []
    unknown: list[str] = []
    for product_id in ids:
        product = loader.get_product(product_id)
        if product is None:
            unknown.append(product_id)
        else:
            rows.append(_row(product))

    if not rows:
        return _env({
            "ok": False,
            "error": "None of those ids are in the catalog.",
            "unknown_ids": unknown,
            "hint": "Use browse_products and compare ids from its results.",
        })

    in_stock = [r for r in rows if r["in_stock"]] or rows
    best_deal = min(
        rows,
        key=lambda r: r["price_context"].get("vs_average_pct", 0.0),
    )
    return _env({
        "ok": True,
        "count": len(rows),
        "unknown_ids": unknown or None,
        "listings": rows,
        "highlights": {
            "cheapest_delivered": min(in_stock, key=lambda r: r["total_cost"])["product_id"],
            "best_reviewed": max(rows, key=lambda r: (r["seller_rating"], r["reviews"]))["product_id"],
            "best_price_vs_own_history": best_deal["product_id"],
            "out_of_stock": [r["product_id"] for r in rows if not r["in_stock"]] or None,
        },
        "note": (
            "Compare on delivered cost, not listed price, and weigh warranty "
            "and seller history against the difference."
        ),
    })


def rank_products(rankings: list[dict[str, Any]], summary: str = "") -> dict[str, Any]:
    """Record the agent's verdict on a shortlist as a star ranking.

    Args:
        rankings: One entry per listing, each with ``product_id``, ``stars``
            (1-5, halves allowed), ``verdict`` (one line on why it placed
            where it did), and optional ``pros`` / ``cons`` lists.
        summary: One or two sentences on the shortlist as a whole — what the
            choice really comes down to.

    Every entry is resolved against the catalog, so the ranking can only ever
    talk about listings that exist, at the prices they currently cost. The
    result is sorted best-first and returned to the model as well as to the
    UI: the model needs to see the ordering it just committed to so its reply
    agrees with the cards on screen.
    """
    if isinstance(rankings, dict):
        rankings = [rankings]
    if not rankings:
        return _env({"ok": False, "error": "Nothing to rank."})

    entries: list[dict[str, Any]] = []
    unknown: list[str] = []
    seen: set[str] = set()

    for entry in rankings:
        if not isinstance(entry, dict):
            continue
        product_id = str(entry.get("product_id", "")).strip()
        product = loader.get_product(product_id)
        if product is None:
            unknown.append(product_id)
            continue
        if product_id in seen:
            continue
        seen.add(product_id)

        # Clamp rather than reject: a model that says 6 stars means "the best
        # one", and failing the whole ranking over it would throw away the
        # judgement we asked for.
        stars = float(entry.get("stars", 0) or 0)
        stars = round(min(max(stars, STAR_RANGE[0]), STAR_RANGE[1]) * 2) / 2

        entries.append({
            "product_id": product_id,
            "stars": stars,
            "verdict": str(entry.get("verdict", "")).strip(),
            "pros": [str(p) for p in (entry.get("pros") or [])][:4],
            "cons": [str(c) for c in (entry.get("cons") or [])][:4],
            # Denormalised so the UI can render a card without a second call,
            # and so the numbers in the ranking are the ones that were true
            # when the judgement was made.
            "name": product["name"],
            "seller": product["seller"],
            "platform": product["platform"],
            "category": product["category"],
            "price": product["price"],
            "shipping": product["shipping"],
            "total_cost": product["total_cost"],
            "warranty": product["warranty"],
            "in_stock": product["in_stock"],
            "seller_rating": product["seller_rating"],
            "reviews": product["reviews"],
            "url": product["url"],
            "price_context": _price_context(product_id),
        })

    if not entries:
        return _env({
            "ok": False,
            "error": "None of those ids are in the catalog — nothing was ranked.",
            "unknown_ids": unknown,
        })

    entries.sort(key=lambda e: (-e["stars"], e["total_cost"]))
    return _env({
        "ok": True,
        "count": len(entries),
        "summary": str(summary).strip(),
        "unknown_ids": unknown or None,
        "ranking": entries,
        "top_pick": entries[0]["product_id"],
    })
