"""The chat page — talk to the agent, watch it work, act on what it finds.

Three things happen here that a plain "send a message, print the reply" UI
doesn't do:

* **Memory.** Every request carries the transcript so far, so the agent knows
  what was already said. Without it, "the second one" or "she likes animals"
  would mean nothing on the next turn.
* **A live trace.** The agent yields one event per step, so the tools it
  reaches for appear as it reaches for them, rather than a spinner followed
  by a wall of text.
* **A button on every recommendation.** Every listing the agent looked at
  this turn is kept, and the ones its answer is actually about (see
  ``ui/picks``) get **Shortlist** and **Watch price** buttons under the
  message — so acting on a recommendation is one click, not another sentence
  of typing. All of them, not the first three: the agent gives up to four
  options and the one you can't click is the one you have to go and find.
* **The shops it chose between — and the choice handed back.** Search results
  are thinned to distinct products, so by the time an answer names one, the
  five other storefronts carrying it have been dropped, and with them the
  actual decision. Each recommendation therefore gets a collapsed panel,
  labelled with the two facts that decide whether it's worth opening:
  *"⚖️ Chosen from 5 shops · RM1,086.95 – RM1,400.86"*. Inside is every shop
  with its rating, warranty and delivery, the picked one highlighted, and —
  when the pick isn't the cheapest — what taking the cheap one would actually
  cost you. All of it computed from the catalog rather than written by the
  model, so it is always true and never costs a token.

  Underneath is a radio, and that is the point of showing the panel at all.
  **BuyWise's choice is the default, not the decision.** Having laid out that
  the official store costs RM274.71 more for a warranty, refusing to let
  someone take the cheap one would make the whole explanation decorative — so
  the picker is right there, every button on the card follows it, and the
  panel restates the swap in numbers rather than arguing about it.

Nothing on this page buys anything. The agent recommends; the two buttons
under an answer save a listing for comparison or record a price you're
waiting for, and both are undone in one click.
"""

from __future__ import annotations

import streamlit as st

from core import services
from ui import components as ui
from ui import picks, state
from ui.views import alerts

EXAMPLES = [
    ("🎧", "Best noise cancelling headphones under RM1500"),
    ("🎁", "A gift for my girlfriend — she likes animals, under RM150"),
    ("👵", "Something for my grandparents and something for my parents, RM200 each"),
    ("⚖️", "Shortlist three good 4K TVs under RM3000 so I can compare them"),
]


def _render_trace(trace: list[dict], container) -> None:
    for step in trace:
        icon, label = ui.TOOL_LABELS.get(step["name"], ("🔧", step["name"]))
        container.markdown(f"{icon} **{label}**")
        if step.get("input"):
            args = ", ".join(f"`{k}`: {v}" for k, v in step["input"].items())
            container.markdown(
                f'<div class="bw-trace-arg">{args}</div>', unsafe_allow_html=True
            )


def _collect_listings(result, seen: dict[str, dict]) -> None:
    """Remember every listing a tool result carried, keyed by id.

    The agent's answer names products in prose; to put a button next to one we
    need the listing behind it, and this is the only place it goes past.
    """
    if not isinstance(result, dict):
        return
    for listing in result.get("listings") or []:
        if isinstance(listing, dict) and "id" in listing:
            seen[listing["id"]] = listing
    product = result.get("product")
    if isinstance(product, dict) and "id" in product:
        seen[product["id"]] = product


def _recipient_of(trace: list[dict]) -> str:
    """Who this turn was about, read off the agent's own tool arguments.

    When someone asks for "a gift for my friends", the agent passes
    ``recipient="friends"`` to browse_products. That argument is a better
    answer to "whose list does this belong on?" than anything the button could
    infer, and it costs nothing to read: the trace is already in hand.

    Crucially it is the *user's* word, not the listing's tag. The catalog also
    has an opinion about who each product suits, and it is regularly wrong
    about the person actually being shopped for — a PS5 tagged for boyfriends
    is a fine present for a girlfriend. So the shortlist follows what was
    asked for, and anything nobody said about stays visibly unfiled.

    The last one wins, because a turn that moves on to a second person
    ("...and something for my dad") should file against the person it ended
    on.
    """
    found = ""
    for step in trace:
        value = (step.get("input") or {}).get("recipient")
        if isinstance(value, str) and value.strip():
            found = value.strip()
    return found


def _add_pick(listing: dict, for_whom: str = "") -> None:
    """Put one listing on the shortlist. The click is the whole decision —
    it commits to nothing, so there is nothing to confirm.

    Files it under whoever the turn was about, and under nobody if the turn
    never said — an Unassigned pile is honest, whereas guessing from the
    listing's own gift tags files presents under people the user never
    mentioned. The chip below says which list it landed on, and the dropdown
    on the shortlist moves it.
    """
    result = services.add_to_cart(listing["id"], 1, for_whom or None)
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't add that."), icon="⚠️")
        return
    where = result["added"]["recipient"]
    state.add_event(
        f"Shortlisted {listing['name']} — {ui.money(listing['total_cost'])} "
        f"· {where}"
    )
    st.rerun()


def _chosen_shop(listing: dict, key: str) -> dict:
    """The listing every button on this card should act on.

    BuyWise's recommendation until the user picks another shop for the same
    product, then theirs. Read straight out of the radio's own session key, so
    there is no second copy of the selection to fall out of step with it.
    """
    picked = st.session_state.get(key)
    if not picked or picked == listing["id"]:
        return listing
    return (services.get_product(picked) or {}).get("product") or listing


def _render_picks(listings: list[dict], key_prefix: str, for_whom: str = "") -> None:
    if not listings:
        return
    st.caption("Shortlist it to compare later, or note the price you'd want")
    for listing in listings:
        with st.container(border=True):
            # The card, the panel and both buttons all follow the picker
            # below. Streamlit reruns top to bottom on every interaction, so
            # by the time this line runs the radio's new value is already in
            # session state and the card redraws as the shop the user chose.
            shop_key = f"{key_prefix}_shop_{listing['id']}"
            shown = _chosen_shop(listing, shop_key)

            st.markdown(ui.listing_card(shown), unsafe_allow_html=True)

            # Which shops it was picked out of, and why this one. Collapsed:
            # the summary line carries the shop count and the price range, so
            # you can tell whether there's a decision inside without opening
            # it. Cheap either way — a catalog lookup and some arithmetic, no
            # extra model call.
            compared = services.storefronts(shown["id"], recommended=listing["id"])
            summary = ui.storefront_summary(compared)
            if summary:
                # Left open once they've overridden the recommendation, so the
                # control that did it stays where they left it.
                with st.expander(summary, expanded=compared["switched"]):
                    st.markdown(
                        ui.storefront_panel(compared), unsafe_allow_html=True
                    )
                    rows = compared["listings"]
                    labels = {r["product_id"]: ui.shop_option(r) for r in rows}
                    options = list(labels)
                    st.radio(
                        "Buy from",
                        options=options,
                        index=options.index(shown["id"]),
                        format_func=labels.get,
                        key=shop_key,
                        help="BuyWise's pick is preselected. Change it and the "
                             "buttons below follow.",
                    )

            _, watch, action = st.columns([2, 1.5, 1.5])
            out_of_stock = not shown.get("in_stock", True)
            # "Not at that price" is a real answer, and the alternative to a
            # button here is typing "watch this one for me" at an LLM.
            if watch.button(
                "Watch price",
                key=f"{key_prefix}_watch_{listing['id']}",
                icon="🔔",
                use_container_width=True,
            ):
                alerts.new_alert_dialog(shown)
            if action.button(
                "Shortlist",
                key=f"{key_prefix}_{listing['id']}",
                type="primary",
                icon="➕",
                use_container_width=True,
                disabled=out_of_stock,
                help="Out of stock" if out_of_stock else "Save it to compare later",
            ):
                _add_pick(shown, for_whom)


def _render_transcript() -> None:
    for index, message in enumerate(state.iter_messages()):
        if message["kind"] == "event":
            ok = message.get("ok", True)
            st.markdown(
                ui.event_chip(message["content"], icon="✅" if ok else "✋", ok=ok),
                unsafe_allow_html=True,
            )
            continue

        avatar = "🛒" if message["role"] == "assistant" else None
        with st.chat_message(message["role"], avatar=avatar):
            if message.get("trace"):
                with st.expander(f"🧠 Thought process · {len(message['trace'])} steps"):
                    _render_trace(message["trace"], st)
            st.markdown(message["content"])
            _render_picks(
                message.get("picks", []),
                key_prefix=f"pick{index}",
                for_whom=message.get("for_whom", ""),
            )


def _welcome() -> None:
    st.markdown(
        '<div class="bw-empty"><span class="icon">🛒</span>'
        '<div class="title">Who are you shopping for?</div>'
        '<div class="hint">Describe it however you like — a budget, an occasion, '
        "a vague idea. BuyWise compares listings across Shopee, Lazada and Taobao, "
        "checks who's selling and whether today's price is any good, then tells "
        "you what to get. Shortlist the ones you like, one list per person, and "
        "it'll rank them.</div></div>",
        unsafe_allow_html=True,
    )
    st.write("")
    for row in (EXAMPLES[:2], EXAMPLES[2:]):
        columns = st.columns(len(row))
        for column, (icon, example) in zip(columns, row):
            if column.button(
                example, icon=icon, use_container_width=True, key=f"ex_{example}"
            ):
                st.session_state.pending_prompt = example
                st.rerun()


def _run_turn(prompt: str) -> None:
    """Send one message and stream the agent's steps into the page."""
    history = state.history_payload()
    state.add_message("user", prompt)

    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant", avatar="🛒"):
        status = st.status("Thinking…", expanded=True)
        trace: list[dict] = []
        seen: dict[str, dict] = {}
        answer = ""

        for event in services.stream_agent(prompt, history):
            kind = event.get("type")

            if kind == "tool_call":
                step = {"name": event["name"], "input": event.get("input", {})}
                trace.append(step)
                icon, label = ui.TOOL_LABELS.get(step["name"], ("🔧", step["name"]))
                status.update(label=f"{icon} {label}…")
                _render_trace([step], status)

            elif kind == "tool_result":
                _collect_listings(event.get("result"), seen)

            elif kind == "text":
                answer = event["text"]

            elif kind == "error":
                status.update(label="Something went wrong", state="error")
                st.error(event["message"])
                return

        status.update(
            label=f"🧠 Thought process · {len(trace)} steps",
            state="complete",
            expanded=False,
        )

    # Which of the listings it looked at is the answer actually about? Read it
    # back out of the prose (see ``ui/picks``); if nothing is recognisable,
    # offer what it just looked at. Either way the button only ever offers.
    recommended = picks.from_answer(answer, seen) or picks.fallback(seen)

    state.add_message("assistant", answer, trace, recommended, _recipient_of(trace))
    # Rerun so the transcript replays from state — one code path for rendering.
    st.rerun()


def render() -> None:
    alerts.banner()

    ui.page_header(
        "BuyWise",
        "An AI shopping adviser for Malaysia. It compares Shopee, Lazada and "
        "Taobao on delivered cost, seller trust, warranty and 90 days of "
        "price history — then tells you what to get, and why. It recommends; "
        "it never buys.",
    )

    if not st.session_state.messages:
        _welcome()

    _render_transcript()

    prompt = st.chat_input("Ask BuyWise what to buy…") or st.session_state.pending_prompt
    st.session_state.pending_prompt = None
    if prompt:
        _run_turn(prompt)
