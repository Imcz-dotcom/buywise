"""Read-only access to the demo marketplace catalog (``products.json``).

The catalog is a static JSON file generated once by ``build_catalog.py`` and
committed to the repo. Loading it here — rather than generating it at
import time — means the runtime has no randomness in it at all: what you
review in the file is exactly what the agent sees.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

_DATA_FILE = Path(__file__).resolve().parent / "products.json"

# Attached to every catalog tool result. The agent must never present
# simulated listings as real ones, and a label travelling *with the data* is
# far harder for a model to ignore than a rule stated once in the prompt.
ENVIRONMENT = "BuyWise Demo Marketplace (simulated data, not real listings)"


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    return json.loads(_DATA_FILE.read_text())


def all_products() -> list[dict]:
    return _data()["products"]


def get_product(product_id: str) -> dict | None:
    return next((p for p in all_products() if p["id"] == product_id), None)


# Words that carry no signal about what someone wants to buy. Left in, they
# make every listing look like a partial match — "a gift for my mum" would
# score every product in the catalog on "for" and "my".
_STOPWORDS = frozenset({
    "a", "an", "the", "for", "my", "me", "to", "of", "in", "on", "and", "or",
    "with", "that", "this", "is", "it", "im", "i", "want", "need", "looking",
    "something", "some", "any", "buy", "get", "find", "under", "below", "over",
    "around", "about", "please", "good", "best", "nice", "great", "give",
})

# How much each field is worth when a query term hits it. Names and tags are
# what people actually describe; a category match is real but weaker, since
# a whole category matching says less than the specific thing matching.
_FIELD_WEIGHTS = {"name": 4, "tags": 4, "recipients": 4, "brand": 3, "category": 2}

# Below this length, prefix matching is noise: "cat" would match "category",
# "catan" and "Cath Kidston" alike.
_MIN_PREFIX = 4


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _term_hits(term: str, tokens: set[str]) -> bool:
    """Exact token match, or a prefix match in either direction.

    Both directions matter: "wearable" must find the *Wearables* category and
    "plushies" must find a *plushie*. English plurals and adjective forms come
    at the query from both sides, and requiring exact tokens loses half of them.
    """
    if term in tokens:
        return True
    if len(term) < _MIN_PREFIX:
        return False
    return any(
        token.startswith(term) or (len(token) >= _MIN_PREFIX and term.startswith(token))
        for token in tokens
    )


@lru_cache(maxsize=1)
def _index() -> dict[str, dict[str, set[str]]]:
    """Per-listing token sets, built once. Rebuilding these on every query
    would re-tokenise the whole catalog for each keystroke of the agent's."""
    index = {}
    for p in all_products():
        index[p["id"]] = {
            "name": set(_tokens(p["name"])),
            "brand": set(_tokens(p["brand"])),
            "category": set(_tokens(p["category"])),
            "tags": set(_tokens(" ".join(p.get("tags", [])))),
            "recipients": set(_tokens(" ".join(p.get("recipients", [])))),
        }
    return index


def relevance(product: dict, terms: list[str]) -> int:
    """How well one listing answers a query. 0 means "don't show this"."""
    fields = _index()[product["id"]]
    score = 0
    for term in terms:
        for field, weight in _FIELD_WEIGHTS.items():
            if _term_hits(term, fields[field]):
                score += weight
    return score


def search(
    query: str,
    *,
    max_price: float | None = None,
    platform: str | None = None,
    category: str | None = None,
    recipient: str | None = None,
    price_of: Callable[[dict], float] | None = None,
) -> list[dict]:
    """Return matching listings, most relevant first and cheapest within that.

    Matching is **scored, not all-or-nothing**. An earlier version required
    every word of the query to appear somewhere in the listing, which reads
    as reasonable and behaves terribly: "a gift for my grandparents" returned
    nothing at all, because no listing contains the word "my". Zero results
    is the worst possible answer for an agent — it can't tell "we don't sell
    that" from "you phrased it wrong", so it retries with a vaguer query and
    ends up recommending whatever happens to be cheap. Scoring degrades
    gracefully instead: the best matches come first, and a term nobody
    matches simply stops contributing.

    ``max_price`` is applied to ``total_cost`` (price + shipping), not the
    listed price — otherwise a cheap listing with expensive shipping would
    slip past a budget the user actually meant as "all-in".

    ``price_of`` overrides where the delivered cost comes from. The catalog
    file is fixed, but prices move at runtime (see ``catalog/market.py``), and
    both the budget filter and the cheapest-first ordering have to use the
    price a listing costs *now* — otherwise something that just went on sale
    sorts as though it hadn't. Ranking logic stays here; only the number
    changes.
    """
    delivered = price_of or (lambda product: product["total_cost"])
    terms = [t for t in _tokens(query) if t not in _STOPWORDS]

    scored: list[tuple[int, dict]] = []
    for p in all_products():
        if platform and p["platform"] != platform:
            continue
        if category and p["category"].lower() != category.lower():
            continue
        if recipient and recipient.lower() not in [
            r.lower() for r in p.get("recipients", [])
        ]:
            continue
        if max_price is not None and delivered(p) > max_price:
            continue
        score = relevance(p, terms) if terms else 0
        if terms and score == 0:
            continue
        scored.append((score, p))

    # Relevance first, then delivered cost. With no query terms every score is
    # 0, so this collapses to the old "cheapest first" browse.
    scored.sort(key=lambda pair: (-pair[0], delivered(pair[1])))
    return [p for _, p in scored]


def diversify(listings: list[dict], per_product: int = 2) -> list[dict]:
    """Thin out near-duplicates while keeping the choice that matters.

    Most products are carried by five or six storefronts, so a relevance-
    ranked list is mostly the same item over and over. Showing all of them
    isn't more information — it crowds out genuinely different products.

    But collapsing to one listing per product would delete the actual
    decision: the cheapest listing is usually the grey import with no
    warranty, and the trustworthy one costs more. So each product keeps its
    cheapest listing *and* its cheapest official-store listing, which is
    exactly the pair the agent is supposed to weigh.

    Input order is preserved, so the most relevant product still comes first.
    """
    kept: dict[str, list[dict]] = {}
    order: list[str] = []

    for listing in listings:
        key = listing["name"]
        if key not in kept:
            kept[key] = []
            order.append(key)
        group = kept[key]
        if len(group) >= per_product:
            continue
        # `listings` arrives cheapest-first within a product, so the first one
        # seen is the cheapest and the first official one is the cheapest of
        # those. Anything else is a strictly worse version of one of them.
        is_official = "official" in listing["seller"].lower()
        if not group or (is_official and not any(
            "official" in existing["seller"].lower() for existing in group
        )):
            group.append(listing)

    return [listing for key in order for listing in kept[key]]


def price_history(product_id: str) -> list[dict]:
    """Price points for one listing, oldest first. Empty if unknown."""
    return _data()["price_history"].get(product_id, [])


def seller_info(seller: str) -> dict | None:
    """Trust signals for a seller, or None if we don't know them."""
    sellers = _data()["sellers"]
    if seller in sellers:
        return sellers[seller]
    # Be forgiving about case/whitespace — the model retypes these by hand.
    key = seller.strip().lower()
    return next((v for k, v in sellers.items() if k.lower() == key), None)


def categories() -> list[str]:
    return sorted({p["category"] for p in all_products()})


def platforms() -> list[str]:
    return sorted({p["platform"] for p in all_products()})


def recipients() -> list[str]:
    """Who the catalog is tagged for — the closed set build_catalog validates."""
    return list(_data()["_meta"].get("recipients", []))
