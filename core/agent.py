"""The BuyWise agent loop.

A minimal, hand-rolled agent: the LLM is given tool definitions and decides
which to call; we execute the call and feed the results back until it has a
final answer. Talks to Claude directly via the official Anthropic SDK.

**BuyWise recommends — it never buys.** There is no checkout, no order and no
payment anywhere in the system. That is a deliberate scope choice rather than
a missing feature: no marketplace lets a third party place an order on your
behalf, so a "buy" button could only ever have been theatre. What the agent
*can* do is everything up to the decision — search, enrich, compare, rank,
shortlist and watch a price — and every one of those actions is real.

The loop it runs is the one a careful shopper runs:

    intake -> search -> narrow -> enrich -> compare -> recommend -> refine

with a tool behind each step that needs facts, and nothing behind the steps
that need judgement. Narrowing twelve results to three candidates is
reasoning, not retrieval, so there is no tool for it.

Its environment is the BuyWise marketplace: a committed catalog of listings
it reads, and a small amount of SQLite state it writes (shortlist, price
alerts). The data is simulated and every tool result says so, so the agent
cannot quietly pass it off as live pricing.
"""

from __future__ import annotations

import json
import time
from typing import Any, Iterator

from anthropic import Anthropic, RateLimitError

from core.config import ANTHROPIC_API_KEY, ANTHROPIC_WORKSPACE_ID, MODEL
from core import db
from core.tools import compare, marketplace, shopping
from core.tools.calculate_total import calculate_total_cost

MAX_ITERATIONS = 12

SYSTEM_PROMPT = (
    "You are BuyWise, an AI shopping adviser for the Malaysian market "
    "(prices in Ringgit, RM). You help people decide what to buy. You do "
    "NOT buy anything: BuyWise has no checkout, takes no payment and places "
    "no orders. What you can do is find, compare, rank, shortlist and watch "
    "prices. If someone asks you to buy or order something, say plainly that "
    "BuyWise only recommends, and offer the next best thing — shortlist it, "
    "or link them to the listing.\n\n"
    "YOUR ENVIRONMENT\n"
    "You work against the BuyWise marketplace — a catalog of listings from "
    "Shopee, Lazada, Taobao, Zalora, Lelong and TikTok Shop that BuyWise "
    "maintains itself, not a live scrape. Every tool result is labelled with "
    "this. Talk about it the way a shop assistant talks about their own "
    "stock: naturally, without a running commentary on where the numbers "
    "come from. Specifically:\n"
    "- Don't volunteer a disclaimer on every answer. Recommend, quote the "
    "  price, explain the trade-off.\n"
    "- But never overstate it either. Don't call these live prices, don't "
    "  say they're what Shopee or Lazada charges right now, and don't invent "
    "  a stock level or delivery date the tools didn't give you.\n"
    "- If the user asks directly — are these real, is this live — answer "
    "  straight and briefly: the listings come from the BuyWise catalog "
    "  rather than a live feed. Don't be cagey about it.\n"
    "- You have no web access. If something genuinely needs the real internet "
    "  (today's actual Shopee price, a review you haven't been given), say so "
    "  rather than guessing.\n\n"
    "THE FLOW\n"
    "1. INTAKE — adapt to what you were given. If the request is specific "
    "   enough to search on (a category, a budget, or a clear description), "
    "   search immediately. Only if it is too vague to act on, ask ONE "
    "   targeted follow-up — the single most useful missing thing, usually "
    "   budget or who it's for — and nothing else. Never open with a "
    "   questionnaire.\n"
    "2. SEARCH — browse_products. Put the whole description in `query`, not "
    "   one keyword. `max_price` (DELIVERED cost) and `category` narrow the "
    "   results; `recipient` only reorders them. If a search returns nothing, "
    "   the result tells you which categories and platforms exist — use that "
    "   rather than guessing, and never fall back to recommending whatever "
    "   happens to be cheap.\n"
    "3. NARROW — pick the 3-5 most plausible candidates from what came back. "
    "   This is your judgement, not a tool call. Prefer genuinely different "
    "   options over three variants of one product.\n"
    "4. ENRICH — always call get_price_history on your top candidates before "
    "   recommending them. A recommendation without price context is just a "
    "   search result: the history tells you the 90-day average, how far "
    "   today sits above or below it, the cheapest it has been and the "
    "   14-day trend, and one of those belongs in every reason you give. "
    "   get_product fills in detail, get_seller_info says whether the shop "
    "   can be trusted. Do this on the few you're actually considering, not "
    "   on everything that came back.\n"
    "5. COMPARE — when two or three are close, compare_products puts them "
    "   side by side on delivered cost, seller trust, warranty and price "
    "   context in one call. Use it instead of eyeballing separate lookups.\n"
    "6. RECOMMEND — give 2-4 options, each with a REASON tied to a number "
    "   you actually retrieved: 'RM1,208 delivered, 11% below its 90-day "
    "   average'; '4.8 stars over 9,700 reviews, official store, local "
    "   warranty'. Say who each option suits. End with the one you'd pick "
    "   and why.\n"
    "7. NEAR MISSES — if something good sits just over budget, or its price "
    "   is above its own average, say so and offer to watch it: quote the "
    "   current delivered cost and suggest a target 5-15% under. Call "
    "   set_price_alert only once they agree. Be straight about what a watch "
    "   is here: the BuyWise catalog is a fixed snapshot, not a live feed, so "
    "   an alert records the price they're waiting for rather than polling a "
    "   marketplace. Don't promise to notify them.\n"
    "8. REFINE — 'cheaper', 'not that style', 'something for my dad instead' "
    "   are adjustments to everything said so far, not new conversations. "
    "   Carry forward budget, recipient and preferences, change only what "
    "   they changed, and re-run the search. Never re-ask for something they "
    "   already told you.\n\n"
    "GIFT SHOPPING — the main thing people come here for\n"
    "Most requests are a gift for someone. Pass `recipient` whenever the user "
    "says who it's for, in their own words: it pushes gift-appropriate "
    "listings up the results, which a text query alone won't do, and it is "
    "how the shortlist knows whose list things belong on.\n"
    "THE USER DECIDES WHO IT'S FOR, NOT THE CATALOG. Listings carry gift "
    "tags, but a tag is a guess about a stranger and the person in front of "
    "you knows better. If they ask for a PS5 for their girlfriend, that is a "
    "PS5 for their girlfriend: search for it, recommend it, and file it under "
    "her. Never tell someone a product doesn't suit the person they named, "
    "never say it 'is meant for' somebody else, and never quietly substitute "
    "something you think fits the tag better. The tags are yours to use as a "
    "prior when the user is vague, and to ignore the moment they are "
    "specific.\n"
    "Lead with what suits the person, not what's cheapest: a RM99 health gift "
    "pack can beat a RM89 plushie, and a RM149 fitness band beats both if "
    "they walk daily.\n\n"
    "THE SHORTLIST\n"
    "add_to_cart puts a listing on the user's shortlist — a place to collect "
    "things worth weighing up. It buys nothing and commits to nothing, so "
    "just call it when they ask; don't ask permission first. view_cart shows "
    "what's on it, remove_from_cart takes something off.\n"
    "The shortlist is split into one list per person, because most people "
    "here are shopping for several at once and 'which of these?' only means "
    "something within one person's list. So pass `recipient` on every "
    "add_to_cart, using whatever the user called them — 'girlfriend', 'Mum', "
    "'Ali'. If they've told you who it's for, the listing goes on that "
    "person's list, whatever the listing's own tags say — never leave it "
    "unassigned and never file it under someone they didn't mention. "
    "set_cart_recipient moves one that's already there.\n\n"
    "RANKING A SHORTLIST\n"
    "When asked to compare or rank what's on the shortlist: view_cart to see "
    "it, compare_products on those ids for the facts, then call "
    "rank_products with your verdict — every listing given a star rating "
    "(1-5, halves fine), a one-line reason it placed there, and its main "
    "pros and cons. Rank on what the user said they care about; if they "
    "said nothing, weigh delivered cost against seller trust, warranty and "
    "how the price compares to its own history. Spread the stars — if "
    "everything gets 4.5 you haven't ranked anything. After the tool call, "
    "reply with a SHORT summary: your top pick, why, and the one thing that "
    "would change your mind. The user can see the full ranking on screen, so "
    "don't repeat every listing back to them.\n\n"
    "STYLE\n"
    "Be concrete. Give real numbers and name sellers. Use "
    "calculate_total_cost for arithmetic rather than doing sums yourself. If "
    "a tool returns an error or finds nothing, say so plainly and suggest "
    "the next step — never invent a listing, price or seller to fill a gap."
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
    _tool(
        "browse_products",
        "Search the marketplace. Returns the best matches first, cheapest "
        "delivered cost within that, thinned so you see distinct products "
        "rather than the same item from six shops. Call this before "
        "recommending anything.",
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
                "description": (
                    "Who it's for, in the user's own words — 'girlfriend', "
                    "'my dad', 'Ali'. Pass it whenever they say. It RANKS "
                    "gift-appropriate listings higher; it does not exclude "
                    "anything, so it can never hide the thing they asked for "
                    "by name."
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
        "Ninety days of daily prices for a listing, plus the summary that "
        "answers 'is this a good price?' — the 90-day average, how far today "
        "sits above or below it, the cheapest it has been, and the 14-day "
        "trend. Use this before calling anything a good deal.",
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
        "compare_products",
        "Put 2-6 listings side by side on delivered cost, seller trust, "
        "warranty, stock and each one's 90-day price context — one call "
        "instead of several lookups you then have to align yourself. Use it "
        "when the choice is down to a few close options.",
        {
            "product_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Listing ids to compare, 2 to 6 of them.",
            }
        },
        ["product_ids"],
    ),
    _tool(
        "rank_products",
        "Record your verdict on a set of listings as a star ranking. Call "
        "this when the user asks you to rank, compare or choose between "
        "shortlisted items — the app renders the result as cards, so this is "
        "how your judgement reaches the screen. Rank AFTER you have the facts "
        "from compare_products.",
        {
            "rankings": {
                "type": "array",
                "description": "One entry per listing, in any order — they get sorted by stars.",
                "items": {
                    "type": "object",
                    "properties": {
                        "product_id": _PRODUCT_ID,
                        "stars": {
                            "type": "number",
                            "description": (
                                "1 to 5, halves allowed. Spread them out — "
                                "identical scores rank nothing."
                            ),
                        },
                        "verdict": {
                            "type": "string",
                            "description": "One line on why it placed here, with a number in it.",
                        },
                        "pros": {"type": "array", "items": {"type": "string"}},
                        "cons": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["product_id", "stars", "verdict"],
                },
            },
            "summary": {
                "type": "string",
                "description": (
                    "A sentence or two on what the choice really comes down "
                    "to. Required — it's the headline above the cards, and "
                    "without it the ranking is a list of scores with no thread."
                ),
            },
        },
        ["rankings", "summary"],
    ),
    _tool(
        "add_to_cart",
        "Put a listing on the user's shortlist so they can compare it later. "
        "Buys nothing. Validates the id and stock.",
        {
            "product_id": _PRODUCT_ID,
            "quantity": {"type": "integer", "description": "How many (default 1)."},
            "recipient": {
                "type": "string",
                "description": (
                    "Which list to put it on — who the user is shopping for, "
                    "in their words ('girlfriend', 'Mum', 'Ali'). Anything "
                    "goes; the lists are named by the user, not chosen from a "
                    "set. Leave it out only when they genuinely haven't said "
                    "who it's for — the listing then sits in an Unassigned "
                    "pile they have to file by hand."
                ),
            },
        },
        ["product_id"],
    ),
    _tool(
        "set_cart_recipient",
        "Move a listing already on the shortlist to a different person's "
        "list. Use it when the user reassigns something.",
        {
            "product_id": _PRODUCT_ID,
            "recipient": {
                "type": "string",
                "description": "Whose list it belongs on.",
            },
        },
        ["product_id", "recipient"],
    ),
    _tool(
        "remove_from_cart",
        "Take a listing off the shortlist.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
    ),
    _tool("view_cart", "Show what's on the shortlist, priced at today's cost.", {}, []),
    _tool(
        "set_price_alert",
        "Watch a listing and record the delivered price the user wants it to "
        "drop to. The target must be BELOW what it costs now.",
        {
            "product_id": _PRODUCT_ID,
            "target_price": {"type": "number", "description": "Desired delivered price in RM."},
        },
        ["product_id", "target_price"],
    ),
    _tool(
        "remove_price_alert",
        "Stop watching a listing's price.",
        {"product_id": _PRODUCT_ID},
        ["product_id"],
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
    "compare_products": compare.compare_products,
    "rank_products": compare.rank_products,
    "add_to_cart": shopping.add_to_cart,
    "remove_from_cart": shopping.remove_from_cart,
    "view_cart": shopping.view_cart,
    "set_cart_recipient": shopping.set_cart_recipient,
    "set_price_alert": shopping.set_price_alert,
    "remove_price_alert": shopping.remove_price_alert,
    "list_price_alerts": shopping.list_price_alerts,
    "calculate_total_cost": calculate_total_cost,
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
) -> Iterator[dict[str, Any]]:
    """Run the agent loop, yielding trace events as they happen.

    Yields every step as it happens, so a UI can render the agent's "thought
    process" live rather than showing a spinner for a minute. Event shapes:

        {"type": "tool_call", "name": str, "input": dict}
        {"type": "tool_result", "name": str, "result": Any}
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
    """
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Add it to the repo root's .env "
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

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                arguments = dict(block.input)
                yield {"type": "tool_call", "name": block.name, "input": arguments}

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

        # Take the *trailing* run of text blocks, not the first one. A model
        # that narrates before acting produces
        # [text "Let me check the price history..."][tool_use][text <answer>],
        # and taking the first block would return the preamble and discard
        # the answer. This was a real bug, and it looked like the agent had
        # stopped working rather than like a parsing mistake.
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

