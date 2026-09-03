"""Work out which listings an answer is actually recommending.

The agent writes prose: *"Urban Republic's Sony WH-1000XM5 at RM1,337.35 —
trustworthy seller, local warranty."* Somewhere in the same turn it looked at
forty listings. To put an **Add to cart** button next to the recommendation,
the UI has to know which of those forty the sentence is about.

Asking the model to also emit a product id would be the obvious fix and a bad
one: it's another thing for it to get wrong, it costs a round trip when it
forgets, and it constrains how the answer is written. The text already
contains the identifying details — this module reads them back out.

Three signals, strongest first:

* **The delivered price.** A quoted `RM1,337.35` identifies one listing
  exactly, because the whole point of the catalog is that the same product
  costs something different at every storefront.
* **The seller.** "Urban Republic" narrows it to one shop's listings.
* **The name.** Weakest on its own — six storefronts share it — but it's what
  disambiguates when the answer compares two products without prices.

Nothing here is load-bearing for correctness: a miss shows no button (the
user can still ask, or use the shortlist page), and a false positive shows a
card for something adjacent that they simply don't click. So it's tuned to be
useful rather than clever, and it never *performs* anything — a pick is an
offer, and the click is still the user's.

The limit is set at :data:`MAX_PICKS` rather than three. The agent is asked
for two to four options and sometimes gives four; capping the buttons lower
than the answer is a bug you feel rather than see — the fourth thing it just
recommended is the one you have to go and find by hand.
"""

from __future__ import annotations

import re

# Words too common in product names to identify anything on their own.
_GENERIC = frozenset({
    "the", "and", "with", "for", "set", "gift", "box", "pack", "kit", "new",
    "wireless", "portable", "digital", "smart", "premium", "original", "plus",
    "pro", "max", "mini", "series", "model", "edition", "inch", "ml", "gb",
})

# A pick needs to clear this to be shown. One price match (5) or a seller plus
# a partial name match (3 + 2) gets there; a bare name match alone does not,
# because every storefront's copy of a product would tie.
_THRESHOLD = 5

# The agent gives two to four options and occasionally a fifth. Whatever it
# recommends should be clickable; a cap below that silently drops the tail.
MAX_PICKS = 5

_PRICE_SCORE = 5
_SELLER_SCORE = 3
_NAME_SCORE = 4


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _price_forms(amount: float) -> list[str]:
    """The ways a model writes one number: RM1,337.35 / RM1337.35 / RM1,337."""
    whole = f"{amount:,.0f}"
    return [f"{amount:,.2f}", f"{amount:.2f}", whole]


def _price_hit(listing: dict, answer: str) -> bool:
    haystack = answer.replace(" ", "")
    for amount in (listing.get("total_cost"), listing.get("price")):
        if amount is None:
            continue
        for form in _price_forms(amount):
            if form.replace(" ", "") in haystack:
                return True
    return False


def _name_share(listing: dict, answer_tokens: set[str]) -> float:
    """How much of the product's distinctive name made it into the answer."""
    name_tokens = {t for t in _tokens(listing["name"]) if t not in _GENERIC}
    if not name_tokens:
        return 0.0
    return len(name_tokens & answer_tokens) / len(name_tokens)


def score(listing: dict, answer: str, answer_tokens: set[str]) -> int:
    total = 0
    if _price_hit(listing, answer):
        total += _PRICE_SCORE
    seller = listing.get("seller", "")
    if len(seller) >= 4 and seller.lower() in answer.lower():
        total += _SELLER_SCORE
    share = _name_share(listing, answer_tokens)
    if share >= 0.5:
        total += _NAME_SCORE
    elif share >= 0.25:
        total += _NAME_SCORE // 2
    return total


def from_answer(answer: str, seen: dict[str, dict], limit: int = MAX_PICKS) -> list[dict]:
    """Rank the listings this turn looked at by how much the answer is about them.

    ``seen`` is every listing that came back through a tool result this turn,
    keyed by id. Returns at most ``limit`` listings, one per product — showing
    the same headphones from three shops as three separate buttons would be
    the duplicate problem the catalog search already solves.
    """
    if not answer or not seen:
        return []

    answer_tokens = _tokens(answer)
    ranked = sorted(
        ((score(listing, answer, answer_tokens), listing) for listing in seen.values()),
        key=lambda pair: (-pair[0], pair[1].get("total_cost", 0)),
    )

    picks: list[dict] = []
    claimed: set[str] = set()
    for value, listing in ranked:
        if value < _THRESHOLD or listing["name"] in claimed:
            continue
        claimed.add(listing["name"])
        picks.append(listing)
        if len(picks) == limit:
            break
    return picks


def fallback(seen: dict[str, dict], limit: int = 3) -> list[dict]:
    """What to offer when the answer named nothing recognisable.

    Usually means the agent asked a clarifying question or compared options
    without committing. The cheapest distinct things it just looked at are a
    reasonable thing to put a button on, and they're already relevance-ranked
    by the time they reach us.
    """
    picks: list[dict] = []
    claimed: set[str] = set()
    for listing in seen.values():
        if listing["name"] in claimed:
            continue
        claimed.add(listing["name"])
        picks.append(listing)
        if len(picks) == limit:
            break
    return picks
