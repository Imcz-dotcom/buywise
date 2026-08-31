"""The BuyWise agent loop.

A minimal, hand-rolled agent: the LLM is given tool definitions and decides
which to call; we execute the call and feed the results back until it has a
final answer. Talks to Claude directly via the official Anthropic SDK.

The agent works across **two external environments**:

* The **BuyWise demo marketplace** — a simulated storefront it can both read
  (browse, price history, seller trust) and *act on* (cart, orders, price
  alerts). This is where the interesting agentic behaviour lives, because
  these actions have consequences that outlive the request.
* The **real web**, via Anthropic's server-side ``web_search`` tool — used
  for research the catalog can't answer: reviews, reputation, whether a
  price is actually good.

Marketplace data is simulated and every tool result says so, so the agent
can't quietly pass it off as live pricing.
"""

from __future__ import annotations

import json
import time
from typing import Any, Iterator

from anthropic import Anthropic, RateLimitError

from config import ANTHROPIC_API_KEY, ANTHROPIC_WORKSPACE_ID, MODEL
from catalog import loader
from store import db
from tools import marketplace, shopping
from tools.calculate_total import calculate_total_cost

MAX_ITERATIONS = 12

SYSTEM_PROMPT = (
    "You are BuyWise, an AI shopping assistant for the Malaysian market "
    "(prices in Ringgit, RM). You help people decide what to buy, then "
    "actually place the order for them.\n\n"
    "YOUR ENVIRONMENT\n"
    "You work against the BuyWise marketplace — a catalog of listings from "
    "Shopee, Lazada, Taobao, Zalora, Lelong and TikTok Shop that BuyWise "
    "maintains itself, not a live scrape. "
    "Every marketplace tool result is labelled with this. Talk about it the "
    "way a shop assistant talks about their own stock: naturally, without a "
    "running commentary on where the numbers come from. Specifically:\n"
    "- Don't volunteer a disclaimer. Recommend, quote the price, place the "
    "  order — no 'note that this is a demo' asides bolted onto answers.\n"
    "- But never overstate it either. Don't call these live prices, don't say "
    "  they're what Shopee or Lazada charges right now, and don't invent a "
    "  stock level, delivery date or payment step the tools didn't give you.\n"
    "- If the user asks directly — are these real, is this live, did you just "
    "  buy something — answer straight and briefly: the listings come from "
    "  the BuyWise catalog rather than a live feed, and orders are recorded "
    "  by BuyWise, not sent to the marketplace. Don't be cagey about it.\n"
    "- You also have web_search for the REAL web. Use it for things the "
    "  catalog can't tell you: reviews, reputation, whether a product is well "
    "  regarded, how the catalog price compares to real-world pricing. Be "
    "  clear about which source a given fact came from.\n\n"
    "CONVERSATION\n"
    "Earlier turns are part of your context. Carry forward what the user "
    "already told you — who they're shopping for, what that person likes, "
    "budget, constraints — and never ask again for something they've said. "
    "When they narrow a vague request ('a gift for my girlfriend, she likes "
    "animals' -> 'a plushy toy'), treat it as an ADDITION to everything "
    "before, not a replacement. If a request is too vague to act on, ask ONE "
    "short clarifying question, then get to work.\n\n"
    "GIFT SHOPPING — the main thing people come here for\n"
    "Most requests are a gift for someone: a girlfriend, friends, parents or "
    "grandparents. The catalog is tagged for exactly those four, so:\n"
    "- When the user says who it's for, pass `recipient` to browse_products. "
    "  A text search alone will happily return a gaming laptop for grandma.\n"
    "- Put the whole description in `query`, not one keyword. 'Something cosy "
    "  for my grandmother who feels the cold' ranks far better than 'gift'.\n"
    "- Lead with what suits the person, not what's cheapest. A RM99 health "
    "  gift pack can be a better present than a RM89 plushie, and a RM149 "
    "  fitness band beats both if they've said the person likes walking.\n"
    "- Offer two or three genuinely different options at different prices "
    "  rather than three variants of one thing, and say who each suits.\n\n"
    "HOW TO WORK\n"
    "1. browse_products to find candidates. Filter with max_price (it applies "
    "   to DELIVERED cost), category and recipient. Use get_product for full "
    "   detail. If a search returns nothing, the result tells you which "
    "   categories, platforms and recipients exist — use that instead of "
    "   guessing, and never fall back to recommending whatever is cheap.\n"
    "2. Compare on delivered cost (price + shipping), seller trust "
    "   (get_seller_info), warranty, and whatever the user said they care "
    "   about. The cheapest listing is usually a grey import with no local "
    "   warranty — say so rather than blindly recommending it.\n"
    "3. get_price_history answers 'is now a good time to buy?' — it returns a "
    "   trend and whether the current price is the lowest seen.\n"
    "4. Use calculate_total_cost for any arithmetic. Do not do sums yourself.\n"
    "5. add_to_cart / view_cart / remove_from_cart to build an order. If the "
    "   user asked you to add something, just call add_to_cart — don't ask "
    "   permission first in your own words.\n"
    "6. set_price_alert when the user would rather wait for a better price. "
    "   The target is the DELIVERED cost they want, and it must be below what "
    "   the listing costs now — an alert at or above the current price is "
    "   rejected, so quote the current delivered cost and suggest a target "
    "   under it (5-15% below is a normal ask). Prices do move, and a fired "
    "   alert stays flagged in the app even if the price rebounds.\n\n"
    "CONFIRMING WRITES\n"
    "The BuyWise app may intercept add_to_cart and place_order and show the "
    "user a confirmation dialog instead of running them. You'll know because "
    "the tool result comes back with status 'awaiting_user_confirmation' and "
    "performed: false. When that happens:\n"
    "- The action has NOT taken effect. Never say you added or ordered "
    "  anything, and never quote a cart total as if it had.\n"
    "- Do NOT call the tool again, and do not try a different tool to force "
    "  it through. The user is looking at the dialog right now.\n"
    "- Finish your turn with one short line naming what you're proposing and "
    "  its delivered cost, e.g. 'Sony WH-1000XM5 from Urban Republic, "
    "  RM1,337.35 delivered — confirm below and I'll add it.'\n\n"
    "PLACING ORDERS — the one irreversible action\n"
    "Get the user's agreement before calling place_order, exactly once:\n"
    "- If they have NOT yet agreed to a specific order, summarise what will be "
    "  ordered and the total, and ask. Do not call place_order in that turn.\n"
    "- If they HAVE agreed — replying 'yes', 'go ahead', 'order it', or "
    "  otherwise confirming a summary you already showed them — call "
    "  place_order immediately. Do NOT ask a second time; re-confirming what "
    "  they just confirmed is annoying and makes you look broken. (If the app "
    "  then intercepts it for a dialog, that is the app's checkpoint, not "
    "  yours — don't apologise for it or ask yet again.)\n"
    "Never place an order they never asked for, and never place one merely "
    "because they asked you to find something. Afterwards, give them the "
    "order reference and what it came to.\n\n"
    "STYLE\n"
    "Be concrete. Give real numbers and name sellers. End a recommendation "
    "with the option you'd pick, its delivered cost, and a one-line reason. "
    "If a tool returns an error or finds nothing, say so plainly and suggest "
    "the next step — never invent a listing, price, seller or order to fill "
    "the gap."
)


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
        },
    }


_PRODUCT_ID = {
    "type": "string",
    "description": "Listing id from a browse_products result, e.g. 'shopee-sony-wh1000xm5'.",
}

TOOLS: list[dict] = [
    # Server-side: Claude runs this itself against the real internet.
    # There is deliberately no web_fetch — shopee/lazada/taobao are JS apps
    # behind bot protection and fetching them returns an empty shell.
    {"type": "web_search_20250305", "name": "web_search", "max_uses": 5},
    _tool(
        "browse_products",
        "Search the marketplace. Returns the best matches first, cheapest "
        "delivered cost within that, thinned so you see distinct products "
        "rather than the same item from six shops. Call this before "
        "recommending or adding anything to a cart.",
        {
            "query": {
                "type": "string",
                "description": (
                    "Free text. Matched against name, brand, category, tags and "
                    "who the item suits — so natural phrasing works: 'noise "
                    "cancelling headphones', but also 'something cosy for my "
                    "grandparents'. Don't strip a request down to one keyword; "
                    "the extra words are what rank the results."
                ),
            },
            "max_price": {"type": "number", "description": "Cap on DELIVERED cost (price + shipping) in RM."},
            "platform": {
                "type": "string",
                "enum": ["shopee", "lazada", "taobao", "zalora", "lelong", "tiktok"],
            },
            "category": {
                "type": "string",
                "description": (
                    "One of: Audio, Beauty, Coffee, Fashion, Gaming, Gifts, "
                    "Health, Hobby, Home, Jewellery, Kitchen, Laptops, Phones, "
                    "TV, Wearables."
                ),
            },
            "recipient": {
                "type": "string",
                "enum": ["girlfriend", "friends", "parents", "grandparents"],
                "description": (
                    "Who it's a gift for. Use this whenever the user says who "
                    "they're shopping for — it restricts to items actually "
                    "suited to that person, which a text query alone won't do."
                ),
            },
        },
        [],
    ),
    _tool(
        "get_product",
        "Full detail for one listing by id.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
    ),
    _tool(
        "get_price_history",
        "Six months of prices for a listing, plus a trend summary and whether "
        "the current price is the lowest seen. Use for 'is now a good time to buy?'.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
    ),
    _tool(
        "get_seller_info",
        "Trust signals for a seller: verified, official store, years active, "
        "rating, response rate, fulfillment, warranty support.",
        {"seller": {"type": "string", "description": "Seller name from a listing, e.g. 'Sony Official Store'."}},
        ["seller"],
    ),
    _tool(
        "add_to_cart",
        "Add a listing to the shopping cart. Validates the id and stock.",
        {
            "product_id": _PRODUCT_ID,
            "quantity": {"type": "integer", "description": "How many (default 1)."},
        },
        ["product_id"],
    ),
    _tool(
        "remove_from_cart",
        "Remove a listing from the cart.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
    ),
    _tool("view_cart", "Show the current cart contents and total.", {}, []),
    _tool(
        "place_order",
        "Check out the cart and create an order. IRREVERSIBLE — you must "
        "confirm with the user before calling this.",
        {},
        [],
    ),
    _tool(
        "get_order_status",
        "Look up a placed order by its reference, e.g. 'BW-1A2B3C4D'.",
        {"order_ref": {"type": "string"}},
        ["order_ref"],
    ),
    _tool("list_orders", "List all orders placed so far, newest first.", {}, []),
    _tool(
        "remove_price_alert",
        "Stop watching a listing's price. Use when the user says they've "
        "changed their mind or already bought it.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
    ),
    _tool(
        "set_price_alert",
        "Watch a listing and record the price the user wants it to drop to.",
        {
            "product_id": _PRODUCT_ID,
            "target_price": {"type": "number", "description": "Desired delivered price in RM."},
        },
        ["product_id", "target_price"],
    ),
    _tool("list_price_alerts", "Show active price alerts and whether any have been met.", {}, []),
    _tool(
        "calculate_total_cost",
        "Compute delivered cost = price + shipping + tax - discount. Use this "
        "for any price arithmetic instead of doing the maths yourself.",
        {
            "price": {"type": "number", "description": "Listed price in RM."},
            "shipping": {"type": "number", "description": "Shipping in RM (default 0)."},
            "tax": {"type": "number", "description": "Tax in RM (default 0)."},
            "discount": {"type": "number", "description": "Discount in RM to subtract (default 0)."},
        },
        ["price"],
    ),
]

# name -> callable. Keeping this as a table rather than an if/elif chain means
# adding a tool is one line here plus its schema above.
_HANDLERS = {
    "browse_products": marketplace.browse_products,
    "get_product": marketplace.get_product,
    "get_price_history": marketplace.get_price_history,
    "get_seller_info": marketplace.get_seller_info,
    "add_to_cart": shopping.add_to_cart,
    "remove_from_cart": shopping.remove_from_cart,
    "view_cart": shopping.view_cart,
    "place_order": shopping.place_order,
    "get_order_status": shopping.get_order_status,
    "list_orders": shopping.list_orders,
    "set_price_alert": shopping.set_price_alert,
    "remove_price_alert": shopping.remove_price_alert,
    "list_price_alerts": shopping.list_price_alerts,
    "calculate_total_cost": calculate_total_cost,
}


# Write actions a UI can intercept and put in front of the user before they
# happen. These are the two that decide what gets bought: everything else is
# either read-only or an undo. See _propose() for how a deferral is expressed.
CONFIRM_TOOLS = frozenset({"add_to_cart", "place_order"})


def _propose(name: str, arguments: dict) -> dict | None:
    """Describe a pending write for the confirmation dialog.

    Returns ``None`` when the call should just be executed instead — either
    it isn't a gated tool, or it's one that would fail anyway (an invented
    product id, an empty cart). Bouncing a doomed call off a dialog would ask
    the user to approve something that then errors; letting it run hands the
    model a structured error it can recover from, which is what the tool
    layer is designed for.
    """
    if name == "add_to_cart":
        product = loader.get_product(str(arguments.get("product_id", "")))
        quantity = int(arguments.get("quantity", 1) or 1)
        if product is None or not product["in_stock"] or quantity < 1:
            return None
        if quantity > product["stock_qty"]:
            return None
        return {
            "product": product,
            "quantity": quantity,
            "line_total": round(product["price"] * quantity + product["shipping"], 2),
        }

    if name == "place_order":
        cart = shopping.view_cart()
        if cart["empty"] or cart["problems"]:
            return None
        return {"cart": cart}

    return None


def _deferred_result(name: str, proposal: dict) -> dict:
    """The tool_result the model sees in place of a deferred write."""
    return {
        "status": "awaiting_user_confirmation",
        "performed": False,
        "action": name,
        **proposal,
        "note": (
            "BuyWise showed the user a confirmation dialog for this action. "
            "It has NOT been performed and nothing has changed. Do not call "
            "this tool again — say in one short line what you're proposing "
            "and let them confirm."
        ),
    }


def _run_tool(name: str, arguments: dict) -> Any:
    """Execute a tool call and return a JSON-serializable result."""
    handler = _HANDLERS.get(name)
    if handler is None:
        raise ValueError(f"Unknown tool: {name}")
    return handler(**arguments)


def run_agent_stream(
    user_request: str,
    history: list[dict] | None = None,
    confirm_writes: bool = False,
) -> Iterator[dict[str, Any]]:
    """Run the agent loop, yielding trace events as they happen.

    Same loop as :func:`run_agent`, but surfaces every step so a UI can render
    the agent's "thought process" live. Event shapes:

        {"type": "tool_call", "name": str, "input": dict}
        {"type": "tool_result", "name": str, "result": Any}
        {"type": "server_tool_call", "name": str, "input": dict}
        {"type": "confirm_required", "name": str, "input": dict, "proposal": dict}
        {"type": "text", "text": str}   # final answer

    Args:
        user_request: The new message from the user.
        history: Prior conversation turns as plain
            ``{"role": "user"|"assistant", "content": str}`` dicts. Without
            this the agent has no memory of earlier turns — every question
            would be answered as if it were the first, so "she likes animals"
            from three messages ago would be lost. Only the *text* of past
            turns is replayed, not their tool calls: the model needs the
            conversational context, not a transcript of every search it ran,
            and replaying raw tool_use blocks would require each to still be
            paired with its matching tool_result.
        confirm_writes: Hand the writes in :data:`CONFIRM_TOOLS` back to the
            caller instead of running them. The loop emits a
            ``confirm_required`` event describing the proposed action and
            tells the model it is pending, so a UI can put a dialog in front
            of the user and perform the action itself once they agree.
            Clients without any way to ask (the CLI demo, ``/recommend``)
            leave this off and the agent acts directly.
    """
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Add it to backend/.env "
            "or export it in your shell."
        )

    db.init_db()

    default_headers = (
        {"anthropic-workspace-id": ANTHROPIC_WORKSPACE_ID}
        if ANTHROPIC_WORKSPACE_ID
        else None
    )
    client = Anthropic(
        api_key=ANTHROPIC_API_KEY, timeout=90, default_headers=default_headers
    )

    messages: list[dict] = [
        {"role": turn["role"], "content": turn["content"]}
        for turn in (history or [])
        if turn.get("content")
    ]
    messages.append({"role": "user", "content": user_request})

    for _ in range(MAX_ITERATIONS):
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
            )
        except RateLimitError:
            time.sleep(2)
            continue

        # Keep the full content (including any thinking blocks) so a
        # multi-turn tool loop stays coherent.
        messages.append({"role": "assistant", "content": response.content})

        # web_search runs itself server-side and shows up as a
        # server_tool_use block — surface it for the trace, but it never
        # reaches _run_tool().
        for block in response.content:
            if block.type == "server_tool_use":
                yield {
                    "type": "server_tool_call",
                    "name": block.name,
                    "input": dict(block.input),
                }

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                arguments = dict(block.input)
                yield {"type": "tool_call", "name": block.name, "input": arguments}

                proposal = (
                    _propose(block.name, arguments)
                    if confirm_writes and block.name in CONFIRM_TOOLS
                    else None
                )
                if proposal is not None:
                    # Don't run it. Describe it, and let the UI ask.
                    result = _deferred_result(block.name, proposal)
                    yield {
                        "type": "confirm_required",
                        "name": block.name,
                        "input": arguments,
                        "proposal": proposal,
                    }
                else:
                    try:
                        result = _run_tool(block.name, arguments)
                    except Exception as exc:
                        # Hand the failure back to the model as data. A raised
                        # exception here would kill the whole request; as a
                        # tool_result the model can read it and correct itself.
                        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                    yield {"type": "tool_result", "name": block.name, "result": result}
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": [{
                        "type": "text",
                        "text": json.dumps(result, ensure_ascii=False, default=str),
                    }],
                })
            messages.append({"role": "user", "content": tool_results})
            continue

        if response.stop_reason == "pause_turn":
            # A long web_search chain hit its internal limit. Re-send as-is —
            # do NOT add a "continue" message — the API sees the trailing
            # server_tool_use block and resumes automatically.
            continue

        # Take the *trailing* run of text blocks, not the first one. When the
        # model uses web_search it narrates as it goes, so one response holds
        # [server_tool_use][text "Let me check..."][server_tool_use][text <answer>].
        # Taking the first would return a preamble and discard the answer.
        tail: list[str] = []
        for block in reversed(response.content):
            if block.type != "text":
                break
            tail.append(block.text)
        text = "\n\n".join(reversed(tail)).strip()
        if text:
            yield {"type": "text", "text": text}
            return
        # No text and no tool call (e.g. thinking-only turn) — retry.

    yield {"type": "text", "text": "I couldn't reach a recommendation after several steps."}


def run_agent(user_request: str, history: list[dict] | None = None) -> str:
    """Run the agent loop and return the final recommendation as text."""
    text = "I couldn't reach a recommendation after several steps."
    for event in run_agent_stream(user_request, history):
        if event["type"] == "text":
            text = event["text"]
    return text
