"""Read-only marketplace tools: browse, inspect, price history, seller trust.

Every result carries an ``environment`` label marking it as simulated. That
label is not decoration — an earlier version of this project let the model
describe synthetic listings as "the cheapest options currently available in
Malaysia", which was fluent and completely fabricated. Keeping the label
attached to the payload makes that much harder to do by accident.
"""

from __future__ import annotations

from typing import Any

from catalog import loader, market


def _env(payload: dict[str, Any]) -> dict[str, Any]:
    return {"environment": loader.ENVIRONMENT, **payload}


# The catalog runs to a few hundred listings and most products are carried by
# five or six storefronts, so an uncapped search hands the model dozens of
# near-duplicate rows — mostly the same item at slightly different prices.
# That's not more information, it's the same information at higher cost, and
# it pushes the genuinely different options off the end of what the model
# attends to. The cap is on *listings returned*; `total_matches` still tells
# it how much it didn't see.
MAX_LISTINGS = 12


def browse_products(
    query: str = "",
    max_price: float | None = None,
    platform: str | None = None,
    category: str | None = None,
    recipient: str | None = None,
    limit: int = MAX_LISTINGS,
) -> dict[str, Any]:
    """Search the marketplace, best match first and cheapest within that.

    Args:
        query: Free text matched against name, brand, category, tags and who
            the item is a good gift for. Natural phrasing is fine — matching
            is scored, so "something cosy for my grandparents" works.
        max_price: Cap on **delivered** cost (price + shipping) in RM.
        platform: Restrict to one storefront, e.g. 'shopee' or 'zalora'.
        category: Restrict to a catalog category, e.g. 'Audio'.
        recipient: Restrict to items tagged as good gifts for someone —
            'girlfriend', 'friends', 'parents' or 'grandparents'.
        limit: Maximum listings to return.
    """
    results = market.search(
        query,
        max_price=max_price,
        platform=platform,
        category=category,
        recipient=recipient,
    )
    listings = loader.diversify(results)[: max(1, limit)]
    return _env({
        "count": len(listings),
        "total_matches": len(results),
        "distinct_products": len({p["name"] for p in results}),
        "listings": listings,
        # Only when the search came back empty — otherwise this is noise on
        # every single call. Told what exists, the model can retry with a
        # filter that works instead of guessing.
        "nothing_matched": None if results else {
            "hint": "Nothing matched. Try a broader query, a higher max_price, "
                    "or one of the filters below.",
            "categories_available": loader.categories(),
            "platforms_available": loader.platforms(),
            "recipients_available": loader.recipients(),
        },
    })


def get_product(product_id: str) -> dict[str, Any]:
    """Full detail for one listing, by id."""
    product = market.get_product(product_id)
    if product is None:
        return _env({"found": False, "product_id": product_id,
                     "note": "No such listing. Use browse_products to find valid ids."})
    return _env({"found": True, "product": product})


def get_price_history(product_id: str) -> dict[str, Any]:
    """Six months of prices for one listing, oldest first.

    Also summarises the trend, because the useful question is almost always
    "is this a good time to buy?" rather than "what were the numbers".
    """
    points = market.price_history(product_id)
    if not points:
        return _env({"found": False, "product_id": product_id,
                     "note": "No price history for this listing."})

    first, last = points[0]["price"], points[-1]["price"]
    change = last - first
    pct = (change / first * 100) if first else 0.0
    lowest = min(p["price"] for p in points)
    trend = "rising" if pct > 2 else "falling" if pct < -2 else "flat"
    return _env({
        "found": True,
        "product_id": product_id,
        "history": points,
        "summary": {
            "trend": trend,
            "change_rm": round(change, 2),
            "change_pct": round(pct, 1),
            "lowest_seen": lowest,
            "current_is_lowest": abs(last - lowest) < 0.01,
        },
    })


def get_seller_info(seller: str) -> dict[str, Any]:
    """Trust signals for a seller: verified, official, years active, etc."""
    info = loader.seller_info(seller)
    if info is None:
        return _env({"found": False, "seller": seller,
                     "note": "Unknown seller in this marketplace."})
    return _env({"found": True, **info})
