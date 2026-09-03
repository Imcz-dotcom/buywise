"""Write tools: the shortlist, and price alerts.

BuyWise recommends — it never buys — so the state it writes is deliberately
small and entirely reversible: a shortlist of listings you're weighing up,
and standing instructions to watch a price. There is no checkout, no order
and no payment anywhere in this file, because there is nothing here that a
third party could not undo for you in one click.

That does not make the writes trivial. They still outlive the request, and
they still need care the read-only tools don't:

* Every write validates against the catalog first — the model routinely
  invents plausible-looking ids, and an unchecked ``add_to_cart`` would
  happily store one, only failing much later when something tried to price it.
* An alert whose target is already met is rejected rather than fired
  instantly, because that is nearly always a slip and a feature that fires
  the moment you set it looks broken.

**Prices are compared against what you last saw.** The catalog is read-only
and re-read whenever the file changes, so a price can move under a shortlist
at any time. Every row remembers the delivered cost it was saved at, and every
read reports the difference — which is the only way "this dropped RM162 since
you added it" can be said at all. It is also the answer to "what is the
database still for": the catalog knows today's price, and only the store knows
yesterday's.

**The shortlist is grouped by who each thing is for.** Almost every request
that reaches BuyWise is a gift, and people shop for several people at once.
One flat list of nine things across three recipients isn't a shortlist — the
"which of these?" question only means anything inside one person's list. So
every row carries a recipient and :func:`view_cart` returns the rows already
grouped.

**The recipient comes from the user, never from the catalog.** Listings carry
gift tags, and it is tempting to file by them — but a tag is the catalog's
guess about someone it has never met, and the person shopping has just said
who they are shopping for. A PS5 tagged for boyfriends is a perfectly good
present for a girlfriend, and filing it under the tag would put it on a list
the user never mentioned. So the agent passes who it's for, the shortlist page
lets any name be typed, and anything nobody has said about goes to a visible
``Unassigned`` pile rather than a confident wrong answer.
"""

from __future__ import annotations

from typing import Any

from core.catalog import loader
from core import db


def _env(payload: dict[str, Any]) -> dict[str, Any]:
    return {"environment": loader.ENVIRONMENT, **payload}


def _now_marker() -> str:
    """Timestamp for the copy we return after stamping a trigger. The database
    writes its own; this just keeps the returned dict honest in the same call."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalise_recipient(recipient: str | None) -> str:
    """Turn whatever we were handed into a group name.

    The agent passes the words the user used ('girlfriend', 'my dad'); the UI
    passes a label picked from a dropdown or typed into it ('Girlfriend',
    'Mum'). Both have to land on the same group or the same present ends up on
    two lists — so this is only capitalisation and whitespace, not a lookup
    against a known set. There is no known set: a list can be called anything.
    """
    name = " ".join((recipient or "").split())
    if not name:
        return db.UNASSIGNED
    return name[:1].upper() + name[1:]


def _movement(then: float | None, now: float) -> dict[str, Any]:
    """How a price has moved since we last looked at it.

    ``then`` is None for rows written before the baseline existed. Reporting
    "unchanged" for those would be a claim we can't support, so they report
    nothing at all and the UI shows nothing.
    """
    if then is None or abs(now - then) < 0.01:
        return {"price_then": then, "price_change": 0.0, "price_change_pct": 0.0,
                "moved": False, "direction": "flat"}
    delta = round(now - then, 2)
    return {
        "price_then": round(then, 2),
        "price_change": delta,
        "price_change_pct": round(delta / then * 100, 1) if then else 0.0,
        "moved": True,
        "direction": "down" if delta < 0 else "up",
    }


def _price_cart() -> tuple[list[dict[str, Any]], float, list[str]]:
    """Resolve shortlist rows against the catalog. Returns (lines, total, problems)."""
    lines: list[dict[str, Any]] = []
    problems: list[str] = []
    total = 0.0

    for row in db.cart_rows():
        product = loader.get_product(row["product_id"])
        if product is None:
            problems.append(f"{row['product_id']} is no longer in the catalog")
            continue
        qty = row["quantity"]
        line_total = round(product["price"] * qty + product["shipping"], 2)
        total += line_total
        if not product["in_stock"]:
            problems.append(f"{product['name']} is out of stock")
        lines.append({
            "product_id": product["id"],
            "name": product["name"],
            "seller": product["seller"],
            "platform": product["platform"],
            "quantity": qty,
            "recipient": row["recipient"] or db.UNASSIGNED,
            **_movement(row["price_at_add"], product["total_cost"]),
            "unit_price": product["price"],
            "shipping": product["shipping"],
            "line_total": line_total,
            "in_stock": product["in_stock"],
            # Display-only fields. The agent ignores them; the shortlist
            # page uses them to render a card without a second lookup.
            "brand": product["brand"],
            "category": product["category"],
            "seller_rating": product["seller_rating"],
            "reviews": product["reviews"],
            "warranty": product["warranty"],
            "stock_qty": product["stock_qty"],
            "url": product["url"],
        })

    return lines, round(total, 2), problems


def _grouped(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shortlist as one entry per person, in the order they first appear.

    Unassigned always sorts last: it's the pile you still have to deal with,
    not a person, and leading with it buries the lists that are ready to rank.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for line in lines:
        groups.setdefault(line["recipient"], []).append(line)

    ordered = sorted(
        groups.items(), key=lambda kv: (kv[0] == db.UNASSIGNED, kv[0].lower())
    )
    return [
        {
            "recipient": name,
            "count": len(rows),
            "total": round(sum(r["line_total"] for r in rows), 2),
            "product_ids": [r["product_id"] for r in rows],
        }
        for name, rows in ordered
    ]


def add_to_cart(
    product_id: str, quantity: int = 1, recipient: str | None = None
) -> dict[str, Any]:
    """Add a listing to the shortlist. Validates the id and stock first."""
    if quantity < 1:
        return _env({"ok": False, "error": "quantity must be at least 1"})

    product = loader.get_product(product_id)
    if product is None:
        return _env({
            "ok": False,
            "error": f"No listing with id '{product_id}'.",
            "hint": "Call browse_products first and use an id from its results.",
        })
    if not product["in_stock"]:
        return _env({"ok": False, "error": f"'{product['name']}' is out of stock."})
    if quantity > product["stock_qty"]:
        return _env({
            "ok": False,
            "error": f"Only {product['stock_qty']} left in stock.",
        })

    # Nobody said, so nobody is guessed. The catalog's gift tags are one
    # shop's opinion about a stranger — filing a PS5 under "Boyfriend" because
    # of a tag, when the user has spent three messages talking about their
    # girlfriend, is worse than leaving it in the visible Unassigned pile.
    group = normalise_recipient(recipient)
    db.add_to_cart(product_id, quantity, group, product["total_cost"])
    lines, total, _ = _price_cart()
    return _env({
        "ok": True,
        "added": {
            "product_id": product_id,
            "name": product["name"],
            "quantity": quantity,
            "recipient": group,
        },
        "cart_size": len(lines),
        "cart_total": total,
        "groups": _grouped(lines),
    })


def set_cart_recipient(product_id: str, recipient: str) -> dict[str, Any]:
    """Move a shortlist row onto a different person's list."""
    group = normalise_recipient(recipient)
    if not db.set_cart_recipient(product_id, group):
        return _env({"ok": False, "error": f"'{product_id}' is not on the shortlist."})
    lines, _, _ = _price_cart()
    return _env({
        "ok": True,
        "product_id": product_id,
        "recipient": group,
        "groups": _grouped(lines),
    })


def switch_store(product_id: str, to_product_id: str) -> dict[str, Any]:
    """Move a shortlisted row to a different storefront selling the same thing.

    Not exposed to the model. This is the user overriding a recommendation —
    they read the comparison, decided the grey import was worth the risk, and
    clicked. Sending that through an LLM turn would add latency and a chance
    of it landing somewhere else.

    Quantity and whose list it's on both survive, because neither of those was
    what changed. The remembered price does not: it is reset to the new shop's
    delivered cost, since "down RM214 since you saved it" would be a lie about
    a price that never moved — the user swapped shops.
    """
    row = next((r for r in db.cart_rows() if r["product_id"] == product_id), None)
    if row is None:
        return _env({"ok": False, "error": f"'{product_id}' is not on the shortlist."})

    target = loader.get_product(to_product_id)
    current = loader.get_product(product_id)
    if target is None or current is None:
        return _env({"ok": False, "error": f"No listing with id '{to_product_id}'."})
    if target["name"] != current["name"]:
        # Otherwise this is a silent replacement rather than a change of shop,
        # and the row would keep a recipient chosen for a different present.
        return _env({
            "ok": False,
            "error": "That's a different product, not another shop for this one.",
        })
    if not target["in_stock"]:
        return _env({"ok": False, "error": f"{target['seller']} is out of stock."})

    if to_product_id != product_id:
        db.remove_from_cart(product_id)
        db.add_to_cart(
            to_product_id, row["quantity"], row["recipient"], target["total_cost"]
        )

    lines, total, _ = _price_cart()
    return _env({
        "ok": True,
        "product_id": to_product_id,
        "seller": target["seller"],
        "platform": target["platform"],
        "total_cost": target["total_cost"],
        "recipient": row["recipient"],
        "cart_total": total,
    })


def update_cart_quantity(product_id: str, quantity: int) -> dict[str, Any]:
    """Set a shortlist line to an exact quantity; ``0`` removes it.

    Not exposed to the model — the agent adds and removes, and letting it
    also *set* a quantity is one more way for it to silently undo something
    the user did. This exists for the shortlist page, where the user is the
    one deciding.
    """
    if quantity < 0:
        return _env({"ok": False, "error": "quantity cannot be negative"})
    if quantity == 0:
        return remove_from_cart(product_id)

    product = loader.get_product(product_id)
    if product is None:
        return _env({"ok": False, "error": f"No listing with id '{product_id}'."})
    if quantity > product["stock_qty"]:
        return _env({"ok": False, "error": f"Only {product['stock_qty']} left in stock."})
    if not db.set_cart_quantity(product_id, quantity):
        return _env({"ok": False, "error": f"'{product_id}' is not in the cart."})

    lines, total, _ = _price_cart()
    return _env({
        "ok": True,
        "product_id": product_id,
        "quantity": quantity,
        "cart_size": len(lines),
        "cart_total": total,
    })


def remove_from_cart(product_id: str) -> dict[str, Any]:
    """Remove a line from the shortlist entirely."""
    removed = db.remove_from_cart(product_id)
    lines, total, _ = _price_cart()
    return _env({
        "ok": removed,
        "error": None if removed else f"'{product_id}' was not in the cart.",
        "cart_size": len(lines),
        "cart_total": total,
    })


def view_cart() -> dict[str, Any]:
    """Everything on the shortlist, priced from the catalog and grouped by
    who it's for.

    Priced on every read rather than stored: a saved total would go stale the
    moment a listing left the catalog, and pricing here means the shortlist
    and the agent can never disagree about what something costs.
    """
    lines, total, problems = _price_cart()
    return _env({
        "items": lines,
        "item_count": sum(line["quantity"] for line in lines),
        "total": total,
        "groups": _grouped(lines),
        "moved": [line for line in lines if line["moved"]],
        "problems": problems,
        "empty": not lines,
    })


def clear_cart() -> dict[str, Any]:
    """Empty the shortlist. Reversible in the sense that matters: nothing was
    bought, so the worst case is re-adding a listing you still wanted."""
    db.clear_cart()
    return _env({"ok": True, "cart_size": 0, "cart_total": 0.0})


def set_price_alert(product_id: str, target_price: float) -> dict[str, Any]:
    """Watch a listing and record the delivered price the user wants."""
    product = loader.get_product(product_id)
    if product is None:
        return _env({"ok": False, "error": f"No listing with id '{product_id}'."})
    if target_price <= 0:
        return _env({"ok": False, "error": "target_price must be positive."})

    current = product["total_cost"]
    if target_price >= current:
        # Not an error — but an alert that is already met is almost always a
        # slip, and silently "watching" a price it's already below would look
        # like the feature is broken when it fires instantly.
        return _env({
            "ok": False,
            "error": f"'{product['name']}' already costs {current} delivered, "
                     f"which is at or below {target_price}.",
            "hint": "Set a target below the current delivered cost.",
            "current_total_cost": current,
        })

    db.add_alert(product_id, target_price, current)
    return _env({
        "ok": True,
        "product_id": product_id,
        "name": product["name"],
        "current_total_cost": current,
        "target_price": target_price,
        "gap_to_target": round(current - target_price, 2),
        "note": "Saved. BuyWise re-reads its catalog whenever the data "
                "changes, so if this listing's delivered cost reaches the "
                "target it will be flagged on the Alerts page.",
    })


def remove_price_alert(product_id: str) -> dict[str, Any]:
    """Stop watching a listing."""
    removed = db.remove_alert(product_id)
    return _env({
        "ok": bool(removed),
        "removed": removed,
        "error": None if removed else f"No alert was watching '{product_id}'.",
    })


def list_price_alerts() -> dict[str, Any]:
    """Every alert, with how far each is from its target — and *evaluating*
    them as a side effect.

    There is no scheduler here, and there doesn't need to be one: this read is
    what makes an alert fire. It re-reads the catalog if the file has changed,
    compares each target against the delivered cost, and permanently stamps
    the ones that have been met. Since the UI polls, "permanently stamped on
    read" and "notified when it happened" are the same thing in practice —
    without the cost, the flakiness or the extra process a background job
    would bring.

    Each alert also reports how far the price has moved since the watch was
    set, which is a different and often more useful fact than whether the
    target was reached: RM1,361 down to RM1,220 is worth knowing even when
    you asked for RM1,200.
    """
    alerts = []
    for alert in db.list_alerts():
        product = loader.get_product(alert["product_id"])
        if product is None:
            continue

        current = product["total_cost"]
        if current <= alert["target_price"] and not alert["triggered_at"]:
            db.mark_alert_triggered(alert["id"], current)
            alert = {**alert, "triggered_at": _now_marker(), "triggered_price": current}

        alerts.append({
            **alert,
            **_movement(alert["created_price"], current),
            "name": product["name"],
            "seller": product["seller"],
            "platform": product["platform"],
            "category": product["category"],
            "current_total_cost": current,
            "in_stock": product["in_stock"],
            "gap_to_target": round(current - alert["target_price"], 2),
            # "Met at some point" — not "cheap right now". An alert that fired
            # while you were asleep is exactly the case this feature is for.
            "triggered": bool(alert["triggered_at"]),
            "unseen": bool(alert["triggered_at"]) and not alert["seen"],
        })

    return _env({
        "count": len(alerts),
        "triggered_count": sum(a["triggered"] for a in alerts),
        "unseen_count": sum(a["unseen"] for a in alerts),
        "moved_count": sum(a["moved"] for a in alerts),
        "alerts": alerts,
    })


def acknowledge_price_alerts() -> dict[str, Any]:
    """Mark fired alerts as seen, so the UI stops announcing them."""
    return _env({"ok": True, "acknowledged": db.mark_alerts_seen()})
