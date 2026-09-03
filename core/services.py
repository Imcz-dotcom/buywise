"""The operations the interface can perform — BuyWise's public surface.

This module is the seam between the app and its interface, and it is a
**function call, not a network hop**. An earlier version of BuyWise put a
FastAPI server here: Streamlit made an HTTP request, FastAPI unpacked it,
called exactly the function below, and serialised the answer back. That
bought two processes, two Dockerfiles, two dependency sets, a `BACKEND_URL`
to misconfigure and a whole class of "can't reach the backend" errors — in
exchange for nothing, because there was only ever one client and it ran on
the same machine.

So the seam stays, and the transport goes. Everything the UI is allowed to do
is named here exactly once, which is what the HTTP route table was actually
providing; it just doesn't cost a socket any more. If BuyWise ever grows a
second client — a mobile app, a public API — this file is the thing you put a
web framework in front of, unchanged.

Two rules hold on this side of the seam:

* **Nothing here buys anything.** The writes are shortlisting a listing,
  moving it to someone else's list, and watching a price. All reversible in
  one click, which is why none of them needs a confirmation step.
* **The button-driven writes deliberately do not go through the agent.** Once
  someone has pressed "Shortlist", running an LLM turn to carry it out would
  add latency, cost, and a chance of the model doing something other than
  what was on the button. Same functions, no model in the loop.
"""

from __future__ import annotations

import json
from typing import Any, Iterator

from core.agent import run_agent_stream
from core.catalog import loader
from core import db
from core.tools import marketplace, shopping


def init() -> None:
    """Create the database if it isn't there. Cheap and idempotent — the UI
    calls it on every script run, which is every interaction."""
    db.init_db()


# --- catalog reads -----------------------------------------------------------

def browse(query: str = "", limit: int = 24, **filters: Any) -> dict:
    """Search the catalog directly, without going through the agent.

    Used by the alerts page, where "find me the listing I want to watch" is a
    search box, not a conversation.
    """
    results = loader.search(
        query, **{k: v for k, v in filters.items() if v is not None}
    )
    # Same thinning the agent's browse gets: a page of one product from six
    # storefronts isn't a useful thing to look at either.
    listings = loader.diversify(results)[:limit]
    return {
        "count": len(listings),
        "total_matches": len(results),
        "listings": listings,
    }


def get_product(product_id: str) -> dict:
    return marketplace.get_product(product_id)


def storefronts(product_id: str, recommended: str | None = None) -> dict:
    """The shops carrying one product, and why one of them is the pick.

    Search results are thinned to distinct *products* so the agent isn't
    handed the same headphones six times — which means the choice it made
    between storefronts never reaches the screen. This puts it back: every
    shop carrying the product, cheapest delivered first, with the chosen one
    marked and the trade-off spelled out.

    **The verdict here is computed, not written by the model.** It is
    arithmetic over the catalog — how much dearer than the cheapest, whether
    the seller is a brand storefront, what warranty comes with it. That makes
    it something the UI can always show and can never get wrong, and it leaves
    the judgement calls ("she'd prefer the nicer one") where they belong, in
    the agent's prose above it.

    **The recommendation is a default, not a verdict.** ``product_id`` is the
    listing currently selected and ``recommended`` is the one BuyWise put
    forward; pass both and they can differ, which is the whole point — an
    adviser that explains the trade-off and then refuses to let you take the
    other side of it has explained nothing. When they differ, every row still
    shows which one was recommended, and ``switch_note`` states in arithmetic
    what the swap costs or saves.
    """
    rows = loader.same_product(product_id)
    if not rows:
        return {"count": 0, "listings": [], "verdict": "", "chosen": product_id,
                "recommended_id": recommended or product_id, "switched": False,
                "switch_note": ""}

    stocked = [r for r in rows if r["in_stock"]] or rows
    cheapest = stocked[0]
    dearest = stocked[-1]
    chosen = next((r for r in rows if r["id"] == product_id), rows[0])
    official = next((r for r in stocked if loader.is_official(r["seller"])), None)
    # None, or one we don't recognise, both mean "nobody recommended anything
    # here" — which is the shortlist's case, where the row simply *is* the
    # shop the user has. Nothing may then claim to be BuyWise's pick.
    advised = next((r for r in rows if r["id"] == recommended), None)

    listings = [{
        "product_id": row["id"],
        "platform": row["platform"],
        "seller": row["seller"],
        "price": row["price"],
        "shipping": row["shipping"],
        "total_cost": row["total_cost"],
        "warranty": row["warranty"],
        "cover": _cover(row["warranty"]),
        "in_stock": row["in_stock"],
        "stock_qty": row["stock_qty"],
        "seller_rating": row["seller_rating"],
        "reviews": row["reviews"],
        "official": loader.is_official(row["seller"]),
        "chosen": row["id"] == chosen["id"],
        "recommended": advised is not None and row["id"] == advised["id"],
        "cheapest": row["id"] == cheapest["id"],
        "premium": round(row["total_cost"] - cheapest["total_cost"], 2),
        "url": row["url"],
    } for row in rows]

    # What you'd give up by taking the cheaper option instead. Stated as its
    # own fact rather than folded into the verdict, because it is the
    # question people actually ask next — "so what if I just buy the cheap
    # one?" — and it deserves a straight answer with the number in it.
    saving = None
    if chosen["id"] != cheapest["id"]:
        saving = {
            "product_id": cheapest["id"],
            "amount": round(chosen["total_cost"] - cheapest["total_cost"], 2),
            "seller": cheapest["seller"],
            "platform": cheapest["platform"],
            "warranty": cheapest["warranty"],
            "rating": cheapest["seller_rating"],
            "reviews": cheapest["reviews"],
            "official": loader.is_official(cheapest["seller"]),
            "cover": _cover(cheapest["warranty"]),
        }

    return {
        "count": len(rows),
        "platforms": sorted({r["platform"] for r in rows}),
        "listings": listings,
        "chosen": chosen["id"],
        "recommended_id": advised["id"] if advised else chosen["id"],
        "switched": advised is not None and advised["id"] != chosen["id"],
        "switch_note": _switch_note(chosen, advised) if advised else "",
        "cheapest": cheapest["id"],
        "floor": cheapest["total_cost"],
        "ceiling": dearest["total_cost"],
        "spread": round(dearest["total_cost"] - cheapest["total_cost"], 2),
        "saving": saving,
        "verdict": _storefront_verdict(chosen, cheapest, official, len(rows)),
    }


def _cover(warranty: str) -> str:
    """The warranty as a phrase that reads in a sentence.

    The catalog writes "None (overseas import)", which becomes "no warranty —
    None (overseas import)" the moment anything puts a label in front of it.
    The parenthetical is the useful half, so keep it and drop the word.
    """
    if warranty.lower().startswith("none"):
        rest = warranty[4:].strip()
        return f"no warranty {rest}".strip()
    return warranty


def _switch_note(chosen: dict, advised: dict) -> str:
    """What taking a different shop actually did, in numbers.

    Shown only when the user has moved off the recommendation. It is not a
    warning — picking the grey import to save RM214 is a perfectly reasonable
    trade and BuyWise is not going to nag about it — it just makes sure the
    two halves of the trade are stated together.
    """
    if chosen["id"] == advised["id"]:
        return ""
    delta = round(chosen["total_cost"] - advised["total_cost"], 2)
    where = f"{chosen['seller']} on {chosen['platform'].title()}"
    if delta < 0:
        gap = f"RM{-delta:,.2f} less than BuyWise's pick ({advised['seller']})"
    elif delta > 0:
        gap = f"RM{delta:,.2f} more than BuyWise's pick ({advised['seller']})"
    else:
        gap = f"the same delivered cost as BuyWise's pick ({advised['seller']})"
    return f"Your pick: {where} — {gap}, with {_cover(chosen['warranty'])}."


def _storefront_verdict(chosen: dict, cheapest: dict, official: dict | None,
                        count: int) -> str:
    """One line on why this shop, out of the ones carrying the product.

    Every branch below is a statement about numbers already in the catalog.
    Nothing here is a claim the data doesn't support — which is the point: it
    can be shown next to the model's answer without being a second, unchecked
    opinion.
    """
    if count < 2:
        return "Only one shop carries this."

    shops = f"{count} shops"
    premium = round(chosen["total_cost"] - cheapest["total_cost"], 2)

    if chosen["id"] == cheapest["id"]:
        if loader.is_official(chosen["seller"]):
            return f"Cheapest of the {shops} carrying it — and the official store."
        if official:
            gap = round(official["total_cost"] - chosen["total_cost"], 2)
            return (
                f"Cheapest of the {shops}. The official store is "
                f"RM{gap:,.2f} more if you want the warranty."
            )
        return f"Cheapest of the {shops} carrying it."

    reason = (
        "official store" if loader.is_official(chosen["seller"])
        else "better warranty" if "none" not in chosen["warranty"].lower()
        else "better-rated seller"
    )
    return (
        f"RM{premium:,.2f} more than the cheapest of {shops} "
        f"({cheapest['platform'].title()}, {cheapest['seller']}) — "
        f"but {reason}: {chosen['warranty']}."
    )


def recipients() -> list[str]:
    """The lists to offer in the shortlist's "For" dropdown.

    Lists the user already has come first, because those are real — they made
    them, by name. The catalog's gift tags follow as suggestions, and the
    dropdown accepts anything typed into it, so this is a shortcut rather than
    a vocabulary: BuyWise has no opinion about who someone is allowed to shop
    for.
    """
    existing = [
        group["recipient"]
        for group in shopping.view_cart()["groups"]
        if group["recipient"] != db.UNASSIGNED
    ]
    suggested = [shopping.normalise_recipient(r) for r in loader.recipients()]
    return existing + [name for name in suggested if name not in existing]


# --- the shortlist -----------------------------------------------------------

def get_cart() -> dict:
    return shopping.view_cart()


def add_to_cart(product_id: str, quantity: int = 1, recipient: str | None = None) -> dict:
    return shopping.add_to_cart(product_id, quantity, recipient)


def set_quantity(product_id: str, quantity: int) -> dict:
    return shopping.update_cart_quantity(product_id, quantity)


def set_recipient(product_id: str, recipient: str) -> dict:
    """Move a shortlisted listing onto a different person's list."""
    return shopping.set_cart_recipient(product_id, recipient)


def switch_store(product_id: str, to_product_id: str) -> dict:
    """Move a shortlisted row to a different shop selling the same product."""
    return shopping.switch_store(product_id, to_product_id)


def remove_from_cart(product_id: str) -> dict:
    return shopping.remove_from_cart(product_id)


def clear_cart() -> dict:
    return shopping.clear_cart()


# --- price alerts ------------------------------------------------------------

def get_alerts() -> dict:
    """Active alerts, and whether any have been met.

    Reading this is also what *evaluates* them — see
    ``shopping.list_price_alerts``. There is no scheduler.
    """
    return shopping.list_price_alerts()


# --- watching the marketplace ------------------------------------------------

def catalog_stamp() -> tuple[int, int] | None:
    """A cheap version number for the marketplace data.

    The catalog file *is* the price feed: edit a price in
    ``core/catalog/products.json`` and a running app picks it up. This is what
    the UI polls — one ``stat()`` — so it can tell "nothing has changed" from
    "something has, go and look" without re-pricing the whole shortlist on a
    timer.
    """
    return loader.catalog_stamp()


def market_changes() -> dict:
    """What has moved since you last looked, across everything you're tracking.

    Two different facts, deliberately kept apart:

    * **hits** — alerts whose target has been reached and not yet
      acknowledged. Loud, and they stay flagged even if the price climbs back.
    * **moves** — shortlisted or watched listings whose price has simply
      changed since you saved them. Quieter, but usually the more useful of
      the two: a RM140 drop matters whether or not it crossed a line you
      happened to pick.
    """
    alerts = shopping.list_price_alerts()
    cart = shopping.view_cart()

    hits = [a for a in alerts["alerts"] if a["unseen"]]
    moves: dict[str, dict] = {}
    for row in cart["moved"]:
        moves[row["product_id"]] = {
            "product_id": row["product_id"],
            "name": row["name"],
            "where": row["recipient"],
            "price_then": row["price_then"],
            "price_now": row["line_total"],
            "price_change": row["price_change"],
            "price_change_pct": row["price_change_pct"],
            "direction": row["direction"],
        }
    for alert in alerts["alerts"]:
        if alert["moved"] and alert["product_id"] not in moves:
            moves[alert["product_id"]] = {
                "product_id": alert["product_id"],
                "name": alert["name"],
                "where": "watching",
                "price_then": alert["price_then"],
                "price_now": alert["current_total_cost"],
                "price_change": alert["price_change"],
                "price_change_pct": alert["price_change_pct"],
                "direction": alert["direction"],
            }

    ordered = sorted(moves.values(), key=lambda m: m["price_change"])
    return {
        "stamp": catalog_stamp(),
        "hits": hits,
        "moves": ordered,
        "drops": [m for m in ordered if m["direction"] == "down"],
        "any": bool(hits or ordered),
    }


def create_alert(product_id: str, target_price: float) -> dict:
    return shopping.set_price_alert(product_id, target_price)


def delete_alert(product_id: str) -> dict:
    return shopping.remove_price_alert(product_id)


def acknowledge_alerts() -> dict:
    """Stop announcing alerts that have already fired."""
    return shopping.acknowledge_price_alerts()


# --- the agent ---------------------------------------------------------------
# Both entry points are the same loop with a different opening message. The
# UI consumes them as a stream of events so it can show each tool call as it
# happens, rather than a spinner that sits there for a minute:
#
#     {"type": "tool_call",   "name": str, "input": dict}
#     {"type": "tool_result", "name": str, "result": Any}
#     {"type": "text",        "text": str}      # the final answer
#     {"type": "error",       "message": str}   # the run died


def _safe_stream(query: str, history: list[dict]) -> Iterator[dict]:
    """Run the agent, turning a crash into a final event instead of a
    traceback halfway through rendering a page."""
    try:
        for event in run_agent_stream(query, history):
            # Round-trip through JSON so the UI only ever sees plain data —
            # the same guarantee the HTTP boundary used to give for free, and
            # the reason a stray SDK object can't leak into session state.
            yield json.loads(json.dumps(event, ensure_ascii=False, default=str))
    except Exception as exc:
        yield {"type": "error", "message": f"{type(exc).__name__}: {exc}"}


def stream_agent(query: str, history: list[dict] | None = None) -> Iterator[dict]:
    """One conversational turn, yielding the agent's steps as they happen."""
    return _safe_stream(query, history or [])


# Ranking one listing is not a ranking, and past six the comparison stops
# being one anyone can hold in their head. Matches MAX_COMPARED in tools/compare.
MIN_TO_RANK = 2
MAX_TO_RANK = 6


def stream_comparison(
    product_ids: list[str], priorities: str = "", recipient: str = ""
) -> Iterator[dict]:
    """Rank a set of shortlisted listings, yielding the agent's steps.

    This is the shortlist's "which of these should I get?" button, and it is
    the ordinary agent loop with a composed instruction rather than a second
    engine: the model still chooses its own tools, still has to fetch the
    facts before judging, and its verdict still comes back through
    ``rank_products``, where it gets validated against the catalog. The UI
    renders that structured result rather than parsing stars out of prose.
    """
    ids = [str(pid).strip() for pid in product_ids if str(pid).strip()]
    ids = list(dict.fromkeys(ids))
    if len(ids) < MIN_TO_RANK:
        return iter([{
            "type": "error",
            "message": f"Pick at least {MIN_TO_RANK} listings to compare.",
        }])

    query = (
        "Rank these shortlisted listings for me, best first:\n"
        + "\n".join(f"- {pid}" for pid in ids)
        + "\n\nCompare them properly first, then call rank_products with a "
        "star rating, a one-line verdict and the pros and cons for every one "
        "of them. "
        + (f"They are all gifts for: {recipient}. " if recipient else "")
        + (
            f"What matters most to me: {priorities}"
            if priorities.strip()
            else "I haven't said what matters most, so weigh delivered cost "
            "against seller trust, warranty and how each price compares to "
            "its own history."
        )
    )
    return _safe_stream(query, [])


# --- demo ---------------------------------------------------------------------

def reset_demo() -> dict:
    """Clear the shortlist and every alert — a clean slate for a recording."""
    db.reset()
    return {"ok": True, "message": "Store state cleared."}
