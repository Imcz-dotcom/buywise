"""Read-only marketplace tools: browse, inspect, price history, seller trust.

Every result carries an ``environment`` label marking it as simulated. That
label is not decoration — an earlier version of this project let the model
describe synthetic listings as "the cheapest options currently available in
Malaysia", which was fluent and completely fabricated. Keeping the label
attached to the payload makes that much harder to do by accident.
"""

from __future__ import annotations

from typing import Any

from core.catalog import loader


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
        recipient: Who it's for, in the user's own words. **Ranks, does not
            filter** — listings the catalog tags as good gifts for that person
            move up, and nothing is ever removed. See :func:`loader.search`.
        limit: Maximum listings to return.
    """
    results = loader.search(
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
            # Deliberately not offering the recipient tags here: an empty
            # result is never caused by `recipient`, which only reorders, and
            # listing them would invite a retry that changes nothing.
        },
    })


def get_product(product_id: str) -> dict[str, Any]:
    """Full detail for one listing, by id."""
    product = loader.get_product(product_id)
    if product is None:
        return _env({"found": False, "product_id": product_id,
                     "note": "No such listing. Use browse_products to find valid ids."})
    return _env({"found": True, "product": product})


def get_price_history(product_id: str) -> dict[str, Any]:
    """Ninety days of daily prices for one listing, plus the summary that
    answers the question people actually ask.

    Nobody wants ninety numbers. They want to know whether today's price is
    good, so the summary carries the comparisons that make that judgeable:
    where the price sits against its own 90-day average, how far it is from
    the cheapest it has been, and whether it is falling or rising right now.
    "13% below its 90-day average" is a claim the agent can make because this
    computed it, not because it eyeballed a list.

    The raw series is still returned — thinned to weekly points, because the
    agent gains nothing from ninety near-identical numbers and they crowd out
    everything else in its context.
    """
    points = list(loader.price_history(product_id))
    if not points:
        return _env({"found": False, "product_id": product_id,
                     "note": "No price history for this listing."})

    prices = [p["price"] for p in points]
    current = prices[-1]
    average = round(sum(prices) / len(prices), 2)
    lowest, highest = min(prices), max(prices)
    lowest_at = points[prices.index(lowest)]["date"]

    # Two windows, because "cheaper than it was in June" and "climbing since
    # last week" are different facts and a shopper needs both.
    vs_average = round((current - average) / average * 100, 1) if average else 0.0
    recent = prices[-14:]
    recent_change = (
        round((current - recent[0]) / recent[0] * 100, 1) if recent[0] else 0.0
    )

    return _env({
        "found": True,
        "product_id": product_id,
        "days_covered": len(points),
        # Weekly samples, oldest first, with today always included.
        "history": points[::7] + ([points[-1]] if (len(points) - 1) % 7 else []),
        "summary": {
            "current": current,
            "average_90d": average,
            "vs_average_pct": vs_average,
            "assessment": (
                "below average — a good time to buy" if vs_average <= -5
                else "above average — worth waiting" if vs_average >= 5
                else "about average"
            ),
            "lowest_seen": lowest,
            "lowest_seen_on": lowest_at,
            "highest_seen": highest,
            "current_is_lowest": abs(current - lowest) < 0.01,
            "above_lowest_by": round(current - lowest, 2),
            "trend_14d": (
                "falling" if recent_change < -2
                else "rising" if recent_change > 2
                else "flat"
            ),
            "change_14d_pct": recent_change,
        },
    })


def get_seller_info(seller: str) -> dict[str, Any]:
    """Trust signals for a seller: verified, official, years active, etc."""
    info = loader.seller_info(seller)
    if info is None:
        return _env({"found": False, "seller": seller,
                     "note": "Unknown seller in this marketplace."})
    return _env({"found": True, **info})
