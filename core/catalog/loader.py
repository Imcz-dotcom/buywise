"""Read-only access to the demo marketplace catalog (``products.json``).

The catalog is a JSON file generated once by ``build_catalog.py`` and
committed to the repo. Loading it here — rather than generating it at import
time — means the runtime has no randomness in it at all: what you review in
the file is exactly what the agent sees.

**The file is the price feed.** It is re-read whenever it changes on disk, so
editing a price in ``products.json`` is picked up by a running app within
seconds — no restart, no import reload. That is what makes the price alerts
real rather than decorative: there is no simulated market moving numbers
around, there is a data source, and when the data source changes BuyWise
notices and says so. In a production system that file would be a feed or a
replicated table; the mechanism on this side of it would be identical.

Everything derived from the file is cached, so the cost of that is one
``stat()`` per read rather than a re-parse. The caches are keyed on the file's
modification time and size together: mtime alone has one-second granularity on
some filesystems, which is easily fast enough to miss an edit.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA_FILE = Path(__file__).resolve().parent / "products.json"

# Attached to every catalog tool result. The agent must never present
# simulated listings as real ones, and a label travelling *with the data* is
# far harder for a model to ignore than a rule stated once in the prompt.
ENVIRONMENT = "BuyWise Demo Marketplace (simulated data, not real listings)"


# The parsed catalog, and the file fingerprint it was parsed from.
_cache: dict[str, Any] = {"stamp": None, "data": None}


def catalog_stamp() -> tuple[int, int] | None:
    """The file's (mtime_ns, size), or None if it isn't there.

    Doubles as a cheap version number: if this is unchanged, no price in the
    marketplace has moved, and the UI can skip re-checking every alert.
    """
    try:
        info = _DATA_FILE.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


def reload() -> bool:
    """Re-read the catalog if the file has changed. True if it did.

    Called on every read, so a running app picks up an edited price without a
    restart. Derived caches are dropped together with the data they came from:
    a stale token index or an old price series would be worse than no cache at
    all, because it would disagree with the prices being shown.
    """
    stamp = catalog_stamp()
    if stamp is not None and stamp == _cache["stamp"]:
        return False
    data = json.loads(_DATA_FILE.read_text())
    # ``total_cost`` is not in the file, because it is not a fact about a
    # listing — it is ``price + shipping``, and a stored copy of a sum is a
    # second place for the truth to live. Editing a price by hand is the
    # supported way to move the market here, and the copy would go stale on
    # the first such edit: alerts compare against total_cost, so the price
    # would visibly change while the alert watching it stayed blind. Derived
    # once, on read, it cannot disagree with the numbers it came from.
    #
    # Older catalogs *do* carry the field. Overwriting rather than filling in
    # keeps them honest too, at the cost of nothing.
    for product in data["products"]:
        product["total_cost"] = round(product["price"] + product["shipping"], 2)
    _cache["data"] = data
    _cache["stamp"] = stamp
    _cached_index.cache_clear()
    _cached_history.cache_clear()
    return True


def _data() -> dict[str, Any]:
    reload()
    return _cache["data"]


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

# What a gift tag is worth when the caller says who they're shopping for.
# Deliberately below *every* weight above, including the weakest: it breaks
# ties between listings that already answer the query, and can never on its
# own pull something in, push something out, or outrank a listing that
# actually matched what was asked for. See :func:`search`.
_RECIPIENT_BOOST = 1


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


def _index() -> dict[str, dict[str, set[str]]]:
    """Per-listing token sets, rebuilt only when the catalog file changes.

    The reload check has to happen *outside* the cache. ``lru_cache`` returns
    a hit before the function body runs, so a body that clears caches on a
    changed file never gets the chance — the stale value is already on its way
    back. Every cached derivation here is therefore a thin wrapper that
    touches ``_data()`` first (which reloads, and drops these caches) and only
    then consults the cache.
    """
    _data()
    return _cached_index()


@lru_cache(maxsize=1)
def _cached_index() -> dict[str, dict[str, set[str]]]:
    """Rebuilding these on every query would re-tokenise the whole catalog for
    each keystroke of the agent's."""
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


def _recipient_boost(product: dict, hint: list[str]) -> int:
    """A nudge for listings the catalog thinks suit the person being shopped
    for. Zero when nobody said, and never large enough to outrank a real
    match — see :func:`search` for why this is a boost and not a filter."""
    if not hint:
        return 0
    tagged = {t for r in product.get("recipients", []) for t in _tokens(r)}
    return _RECIPIENT_BOOST if tagged & set(hint) else 0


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

    **``recipient`` ranks, it does not filter.** Every listing carries gift
    tags, and they are a useful prior: told "a gift for my grandparents",
    something tagged for grandparents is a better opening bid than something
    tagged for nobody in particular. But they are the catalog's guess about a
    stranger, and the person asking knows better. Filtering on them used to
    mean "a PS5 for my girlfriend" returned no PlayStation at all — the PS5 is
    tagged for boyfriends and siblings, so the one product the request named
    was the one thing excluded from the answer. That is the catalog overruling
    the user about their own girlfriend, which it is in no position to do.

    So the tag is worth :data:`_RECIPIENT_BOOST` points and nothing more: less
    than a name or tag hit, enough to order a shelf of otherwise-equal gifts,
    never enough to remove something the user asked for by name. When there is
    no query at all, who it's for *becomes* the query — "show me things for my
    grandparents" has nothing else to go on.
    """
    terms = [t for t in _tokens(query) if t not in _STOPWORDS]
    hint = [t for t in _tokens(recipient or "") if t not in _STOPWORDS]
    if not terms:
        terms, hint = hint, []

    scored: list[tuple[int, dict]] = []
    for p in all_products():
        if platform and p["platform"] != platform:
            continue
        if category and p["category"].lower() != category.lower():
            continue
        if max_price is not None and p["total_cost"] > max_price:
            continue
        score = relevance(p, terms) if terms else 0
        if terms and score == 0:
            continue
        scored.append((score + _recipient_boost(p, hint), p))

    # Relevance first, then delivered cost. With no query terms every score is
    # 0, so this collapses to the old "cheapest first" browse.
    scored.sort(key=lambda pair: (-pair[0], pair[1]["total_cost"]))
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


def price_history(product_id: str) -> tuple[dict, ...]:
    """See :func:`_cached_history`. Reloads first — a cached series from
    before an edit would disagree with the price on screen."""
    _data()
    return _cached_history(product_id)


@lru_cache(maxsize=None)
def _cached_history(product_id: str) -> tuple[dict, ...]:
    """Daily price points for one listing, oldest first. Empty if unknown.

    The last point is today, and it equals the listing's current price — the
    catalog is a fixed snapshot, so "what it costs now" and "the end of its
    history" are the same number by construction. Every "below its 90-day
    average" claim the agent makes is measured against this series.

    The file stores each series compactly — a start date and 90 bare numbers —
    because writing out ``{"date": ..., "price": ...}`` for every listing-day
    would be 26,000 lines of JSON nobody can read. Expansion happens here, so
    every caller still sees dated points.

    Cached because the expansion is pure and the same handful of listings get
    asked about repeatedly within one agent turn.
    """
    entry = _data()["price_history"].get(product_id)
    if not entry:
        return ()
    start = date.fromisoformat(entry["start_date"])
    return tuple(
        {"date": (start + timedelta(days=i)).isoformat(), "price": price}
        for i, price in enumerate(entry["prices"])
    )


def history_days() -> int:
    """How many days of history the catalog carries — the window every
    "below its average" claim is measured over."""
    return int(_data()["_meta"].get("history_days", 0))


def same_product(product_id: str) -> list[dict]:
    """Every storefront carrying the same product, cheapest delivered first.

    This is the decision the catalog exists to pose. The same headphones are
    listed by five or six shops at prices that differ by hundreds of ringgit,
    and the cheapest is reliably the grey import with no warranty. Search
    deliberately *thins* that down (see :func:`diversify`) so the agent sees
    distinct products rather than the same one six times — but once it has
    chosen a product, the shops it chose between are exactly what a reader
    wants to see.

    Matched on name rather than a shared product key, because the catalog has
    no such key: a listing is a (product, storefront) pair and the name is
    what identifies the product across them.
    """
    product = get_product(product_id)
    if product is None:
        return []
    return sorted(
        (p for p in all_products() if p["name"] == product["name"]),
        key=lambda p: p["total_cost"],
    )


def is_official(seller: str) -> bool:
    """Whether a seller is a brand's own storefront (Shopee Mall, LazMall…).

    Read from the sellers table rather than sniffed out of the name, so a shop
    called "Officially Cheap Gadgets" doesn't get the badge.
    """
    return bool((seller_info(seller) or {}).get("official_store"))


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
    """The gift tags the catalog uses — suggestions, not a vocabulary.

    They are a closed set inside ``build_catalog`` so a typo can't invent a
    tag nothing else matches, but nothing downstream is limited to them:
    :func:`search` only ranks by them, and a shortlist row can be filed under
    any name the user types.
    """
    return list(_data()["_meta"].get("recipients", []))
