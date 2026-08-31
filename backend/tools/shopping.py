"""Write tools: cart, orders and price alerts.

These are the tools that make BuyWise an agent that *acts* rather than one
that only reads. They mutate SQLite state that outlives the request, which
is exactly why they need more care than the read-only ones:

* Every write validates against the catalog first — the model routinely
  invents plausible-looking ids, and an unchecked ``add_to_cart`` would
  happily store one, only failing much later at checkout.
* ``place_order`` is the one irreversible action here, so it refuses to run
  on an empty cart and returns a full receipt. The system prompt also
  requires the agent to confirm with the user before calling it — a
  human-in-the-loop checkpoint on the only tool with real consequences.
"""

from __future__ import annotations

from typing import Any

from catalog import loader, market
from store import db


def _env(payload: dict[str, Any]) -> dict[str, Any]:
    return {"environment": loader.ENVIRONMENT, **payload}


def _now_marker() -> str:
    """Timestamp for the copy we return after stamping a trigger. The database
    writes its own; this just keeps the returned dict honest in the same call."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _price_cart() -> tuple[list[dict[str, Any]], float, list[str]]:
    """Resolve cart rows against the catalog. Returns (lines, total, problems)."""
    lines: list[dict[str, Any]] = []
    problems: list[str] = []
    total = 0.0

    for row in db.cart_rows():
        product = market.get_product(row["product_id"])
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
            "unit_price": product["price"],
            "shipping": product["shipping"],
            "line_total": line_total,
            "in_stock": product["in_stock"],
            # Display-only fields. The agent ignores them; the cart page uses
            # them to render a real listing card without a second lookup.
            "brand": product["brand"],
            "category": product["category"],
            "seller_rating": product["seller_rating"],
            "reviews": product["reviews"],
            "warranty": product["warranty"],
            "stock_qty": product["stock_qty"],
            "url": product["url"],
        })

    return lines, round(total, 2), problems


def add_to_cart(product_id: str, quantity: int = 1) -> dict[str, Any]:
    """Add a listing to the cart. Validates the id and stock first."""
    if quantity < 1:
        return _env({"ok": False, "error": "quantity must be at least 1"})

    product = market.get_product(product_id)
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

    db.add_to_cart(product_id, quantity)
    lines, total, _ = _price_cart()
    return _env({
        "ok": True,
        "added": {"product_id": product_id, "name": product["name"], "quantity": quantity},
        "cart_size": len(lines),
        "cart_total": total,
    })


def update_cart_quantity(product_id: str, quantity: int) -> dict[str, Any]:
    """Set a cart line to an exact quantity; ``0`` removes it.

    Not exposed to the model — the agent adds and removes, and letting it
    also *set* a quantity is one more way for it to silently undo something
    the user did. This exists for the cart page's stepper, where the user is
    the one deciding.
    """
    if quantity < 0:
        return _env({"ok": False, "error": "quantity cannot be negative"})
    if quantity == 0:
        return remove_from_cart(product_id)

    product = market.get_product(product_id)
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
    """Remove a line from the cart entirely."""
    removed = db.remove_from_cart(product_id)
    lines, total, _ = _price_cart()
    return _env({
        "ok": removed,
        "error": None if removed else f"'{product_id}' was not in the cart.",
        "cart_size": len(lines),
        "cart_total": total,
    })


def view_cart() -> dict[str, Any]:
    """Current cart contents, priced from the live catalog."""
    lines, total, problems = _price_cart()
    return _env({
        "items": lines,
        "item_count": sum(line["quantity"] for line in lines),
        "total": total,
        "problems": problems,
        "empty": not lines,
    })


def place_order() -> dict[str, Any]:
    """Check out the cart and create a simulated order.

    This is the one action with lasting consequences, so it validates
    everything first and refuses rather than half-completing.
    """
    lines, total, problems = _price_cart()
    if not lines:
        return _env({"ok": False, "error": "Cart is empty — nothing to order."})
    if problems:
        return _env({
            "ok": False,
            "error": "Cart has problems that must be resolved first.",
            "problems": problems,
        })

    order_ref = db.create_order(lines, total)
    db.clear_cart()
    return _env({
        "ok": True,
        "order_ref": order_ref,
        "status": "confirmed",
        "total": total,
        "items": lines,
        # Backend-side truth, not a script for the model to read out. The
        # system prompt decides what the user hears: don't volunteer it, don't
        # overstate it, answer straight if they ask.
        "note": (
            "SIMULATED order, recorded by BuyWise. It is not transmitted to "
            "Shopee, Lazada or Taobao and no payment was taken."
        ),
    })


def get_order_status(order_ref: str) -> dict[str, Any]:
    """Look up a previously placed order by its reference."""
    order = db.get_order(order_ref.strip().upper())
    if order is None:
        return _env({
            "found": False,
            "order_ref": order_ref,
            "known_orders": [o["order_ref"] for o in db.list_orders()][:10],
        })
    return _env({"found": True, **order})


def list_orders() -> dict[str, Any]:
    """All orders placed so far, newest first."""
    orders = db.list_orders()
    return _env({"count": len(orders), "orders": orders})


def set_price_alert(product_id: str, target_price: float) -> dict[str, Any]:
    """Watch a listing and record the delivered price the user wants."""
    product = market.get_product(product_id)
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
            "hint": "Set a target below the current delivered cost, or just buy it.",
            "current_total_cost": current,
        })

    db.add_alert(product_id, target_price)
    return _env({
        "ok": True,
        "product_id": product_id,
        "name": product["name"],
        "current_total_cost": current,
        "target_price": target_price,
        "gap_to_target": round(current - target_price, 2),
        "note": "We'll flag it the moment the delivered cost reaches the target.",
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

    There's no scheduler here, so this read is what makes an alert fire: it
    compares each target against the live delivered cost and stamps the ones
    that have been met. That's deliberate. A background job would have to run
    somewhere, would make tests timing-dependent, and would buy nothing at
    this scale — the interesting property of an alert isn't that a daemon
    noticed, it's that the crossing is recorded once and stays recorded even
    after the price bounces back.
    """
    alerts = []
    for alert in db.list_alerts():
        product = market.get_product(alert["product_id"])
        if product is None:
            continue

        current = product["total_cost"]
        if current <= alert["target_price"] and not alert["triggered_at"]:
            db.mark_alert_triggered(alert["id"], current)
            alert = {**alert, "triggered_at": _now_marker(), "triggered_price": current}

        alerts.append({
            **alert,
            "name": product["name"],
            "seller": product["seller"],
            "platform": product["platform"],
            "category": product["category"],
            "current_total_cost": current,
            "catalog_price": product.get("catalog_price", product["price"]),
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
        "alerts": alerts,
    })


def acknowledge_price_alerts() -> dict[str, Any]:
    """Mark fired alerts as seen, so the UI stops announcing them."""
    return _env({"ok": True, "acknowledged": db.mark_alerts_seen()})


def refresh_market() -> dict[str, Any]:
    """Move the market on one step, then re-evaluate every alert.

    This is what a price feed would do on a schedule. Exposed as an action
    rather than a timer so the demo is repeatable and the cause of a firing
    alert is visible: the price crossed the line, on this tick.
    """
    result = market.tick()
    after = list_price_alerts()
    return _env({
        **result,
        "alerts_triggered": after["triggered_count"],
        "alerts_unseen": after["unseen_count"],
    })
