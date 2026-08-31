"""FastAPI entrypoint for the BuyWise backend.

Run from the ``backend/`` directory:

    uv run uvicorn main:app --reload
"""

from __future__ import annotations

import json
from typing import Iterator, Literal

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agent import run_agent, run_agent_stream
from catalog import loader
from store import db
from tools import marketplace, shopping

app = FastAPI(title="BuyWise", description="AI shopping agent backend")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


class Turn(BaseModel):
    """One past message in the conversation."""

    role: Literal["user", "assistant"]
    content: str


class RecommendRequest(BaseModel):
    query: str
    # Prior turns, oldest first. Without these the agent has no memory of
    # anything said earlier in the conversation.
    history: list[Turn] = []
    # Opt in to human-in-the-loop writes: the agent proposes add_to_cart and
    # place_order instead of running them, emits a ``confirm_required`` event,
    # and the client performs the action through the cart endpoints below once
    # the user agrees. Off by default so a client that has no way to ask (curl,
    # the CLI demo) still gets an agent that can act.
    confirm_writes: bool = False


@app.get("/")
def root() -> dict:
    return {"name": "BuyWise", "status": "ok"}


@app.post("/recommend")
def recommend(req: RecommendRequest) -> dict:
    """Run the full agent loop and return the LLM's recommendation."""
    history = [turn.model_dump() for turn in req.history]
    return {"recommendation": run_agent(req.query, history)}


@app.post("/recommend/stream")
def recommend_stream(req: RecommendRequest) -> StreamingResponse:
    """Same as ``/recommend``, but streams the agent's steps as they happen.

    Emits newline-delimited JSON (NDJSON) — one event object per line — so a
    client can render the agent's "thought process" live (which tool it
    reached for, with what arguments, and what came back) instead of staring
    at a spinner until the final answer lands.
    """
    history = [turn.model_dump() for turn in req.history]

    def event_lines() -> Iterator[str]:
        try:
            for event in run_agent_stream(req.query, history, req.confirm_writes):
                yield json.dumps(event, ensure_ascii=False, default=str) + "\n"
        except Exception as exc:  # surface failures to the client mid-stream
            yield json.dumps({"type": "error", "message": str(exc)}) + "\n"

    return StreamingResponse(event_lines(), media_type="application/x-ndjson")


# --- store state -------------------------------------------------------------
# Read-only views of what the agent has done, so the UI can show cart/orders
# alongside the conversation without going through the LLM.


@app.get("/cart")
def cart() -> dict:
    """Current cart contents and total."""
    return shopping.view_cart()


@app.get("/orders")
def orders() -> dict:
    """All orders placed so far, newest first."""
    return shopping.list_orders()


@app.get("/orders/{order_ref}")
def order(order_ref: str) -> dict:
    """One order with its line items."""
    return shopping.get_order_status(order_ref)


@app.get("/alerts")
def alerts() -> dict:
    """Active price alerts and whether any have been met.

    Reading this is also what *evaluates* them — see
    ``shopping.list_price_alerts``. There is no scheduler.
    """
    return shopping.list_price_alerts()


class AlertRequest(BaseModel):
    product_id: str
    target_price: float


@app.post("/alerts")
def create_alert(req: AlertRequest) -> dict:
    """Watch a listing for a delivered price at or below the target."""
    return shopping.set_price_alert(req.product_id, req.target_price)


@app.delete("/alerts/{product_id}")
def delete_alert(product_id: str) -> dict:
    return shopping.remove_price_alert(product_id)


@app.post("/alerts/seen")
def acknowledge_alerts() -> dict:
    """Stop announcing alerts that have already fired."""
    return shopping.acknowledge_price_alerts()


@app.post("/market/refresh")
def refresh_market() -> dict:
    """Advance the simulated market one step and re-check every alert.

    Stands in for the scheduled price feed a real deployment would have. It's
    an explicit action rather than a background timer so runs are repeatable
    and it's obvious *why* an alert fired.
    """
    return shopping.refresh_market()


# --- catalog -----------------------------------------------------------------


@app.get("/products")
def products(
    query: str = "",
    category: str | None = None,
    platform: str | None = None,
    recipient: str | None = None,
    max_price: float | None = None,
    limit: int = 24,
) -> dict:
    """Browse the catalog directly, without going through the agent."""
    results = loader.search(
        query,
        max_price=max_price,
        platform=platform,
        category=category,
        recipient=recipient,
    )
    # Same thinning the agent's browse gets: a page of one product from six
    # storefronts isn't a useful thing to look at either.
    listings = loader.diversify(results)[:limit]
    return {
        "count": len(listings),
        "total_matches": len(results),
        "listings": listings,
        "categories": loader.categories(),
        "platforms": loader.platforms(),
        "recipients": loader.recipients(),
    }


@app.get("/products/{product_id}")
def product(product_id: str) -> dict:
    return marketplace.get_product(product_id)


# --- cart writes -------------------------------------------------------------
# The agent proposes these; the *user* commits them, from the confirmation
# dialog or the cart page. Same validation either way — these call the very
# same tool functions the agent would have, so there is one code path for
# "add to cart" and not a second, subtly different one for the UI.


class CartItemRequest(BaseModel):
    product_id: str
    quantity: int = 1


class QuantityRequest(BaseModel):
    quantity: int


@app.post("/cart/items")
def cart_add(req: CartItemRequest) -> dict:
    """Add a listing to the cart (user-confirmed)."""
    return shopping.add_to_cart(req.product_id, req.quantity)


@app.patch("/cart/items/{product_id}")
def cart_set_quantity(product_id: str, req: QuantityRequest) -> dict:
    """Set a line to an exact quantity; 0 removes it."""
    return shopping.update_cart_quantity(product_id, req.quantity)


@app.delete("/cart/items/{product_id}")
def cart_remove(product_id: str) -> dict:
    return shopping.remove_from_cart(product_id)


@app.post("/cart/checkout")
def checkout() -> dict:
    """Place the order for whatever is in the cart (user-confirmed)."""
    return shopping.place_order()


@app.post("/reset")
def reset() -> dict:
    """Clear cart, orders and alerts — a clean slate for a fresh demo run."""
    db.reset()
    return {"ok": True, "message": "Store state cleared."}
