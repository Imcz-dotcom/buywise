"""The chat page — talk to the agent, watch it work, approve what it proposes.

Three things happen here that a plain "send a message, print the reply" UI
doesn't do:

* **Memory.** Every request carries the transcript so far, so the agent knows
  what was already said. Without it, "the second one" or "she likes animals"
  would mean nothing on the next turn.
* **A live trace.** The backend streams one JSON event per step, so the tools
  the agent reaches for appear as it reaches for them, rather than a spinner
  followed by a wall of text.
* **Proposals, not actions.** Cart and order events arrive as
  ``confirm_required`` and go into a queue for the confirmation dialog. The
  agent's answer describes what it wants to do; the dialog is where it
  becomes real.
* **A button on the recommendation.** Every listing the agent looked at this
  turn is kept, and the ones its answer is actually about (see ``lib/picks``)
  get an **Add to cart** button under the message — so acting on a
  recommendation is one click, not another sentence of typing.
"""

from __future__ import annotations

import streamlit as st

from lib import api, picks, state, ui
from views import alerts, confirm

EXAMPLES = [
    ("🎧", "Best noise cancelling headphones under RM1500"),
    ("🎁", "A gift for my girlfriend — she likes animals, under RM150"),
    ("📈", "Is now a good time to buy a robot vacuum?"),
    ("📺", "Find a good 4K TV and add the best one to my cart"),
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


def _add_pick(listing: dict) -> None:
    """The one-click path: the user picked this exact listing, so there's
    nothing left to confirm — the click *was* the confirmation."""
    try:
        result = api.add_to_cart(listing["id"], 1)
    except api.BackendError as exc:
        st.error(str(exc))
        return
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't add that."), icon="⚠️")
        return
    state.add_event(
        f"Added {listing['name']} to the cart — {ui.money(listing['total_cost'])}"
    )
    st.rerun()


def _render_picks(listings: list[dict], key_prefix: str) -> None:
    if not listings:
        return
    st.caption("Buy it now, or wait for a better price")
    for listing in listings:
        with st.container(border=True):
            st.markdown(ui.listing_card(listing), unsafe_allow_html=True)
            _, watch, action = st.columns([2, 1.5, 1.5])
            out_of_stock = not listing.get("in_stock", True)
            # Not ready to buy is a real answer, and the alternative to a
            # button here is typing "watch this one for me" at an LLM.
            if watch.button(
                "Watch price",
                key=f"{key_prefix}_watch_{listing['id']}",
                icon="🔔",
                use_container_width=True,
            ):
                alerts.new_alert_dialog(listing)
            if action.button(
                "Add to cart",
                key=f"{key_prefix}_{listing['id']}",
                type="primary",
                icon="➕",
                use_container_width=True,
                disabled=out_of_stock,
                help="Out of stock" if out_of_stock else None,
            ):
                _add_pick(listing)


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
            _render_picks(message.get("picks", []), key_prefix=f"pick{index}")


def _welcome() -> None:
    st.markdown(
        '<div class="bw-empty"><span class="icon">🛒</span>'
        '<div class="title">What are you shopping for?</div>'
        '<div class="hint">Describe it however you like — a budget, an occasion, '
        "a vague idea. BuyWise compares listings across Shopee, Lazada and Taobao, "
        "checks who's selling and whether the price is any good, then proposes "
        "what to buy.</div></div>",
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
        proposals: list[dict] = []
        seen: dict[str, dict] = {}
        answer = ""

        try:
            for event in api.stream_agent(prompt, history):
                kind = event.get("type")

                if kind in ("tool_call", "server_tool_call"):
                    step = {"name": event["name"], "input": event.get("input", {})}
                    trace.append(step)
                    icon, label = ui.TOOL_LABELS.get(step["name"], ("🔧", step["name"]))
                    status.update(label=f"{icon} {label}…")
                    _render_trace([step], status)

                elif kind == "tool_result":
                    _collect_listings(event.get("result"), seen)

                elif kind == "confirm_required":
                    # The agent wants to write. It hasn't — this is the
                    # proposal, and the dialog will ask before anything moves.
                    proposal = event["proposal"]
                    proposals.append({
                        "action": event["name"],
                        "source": "agent",
                        **proposal,
                    })
                    _collect_listings(proposal, seen)

                elif kind == "text":
                    answer = event["text"]

                elif kind == "error":
                    status.update(label="Something went wrong", state="error")
                    st.error(event["message"])
                    return

        except api.BackendError as exc:
            status.update(label="Backend unreachable", state="error")
            st.error(
                f"{exc}\n\nStart it from the repo root with `docker compose up`, "
                "or run `uv run uvicorn main:app --reload` in `backend/`."
            )
            return

        status.update(
            label=f"🧠 Thought process · {len(trace)} steps",
            state="complete",
            expanded=False,
        )

    # Which of the listings it looked at is the answer actually about? A
    # proposal already names one outright; otherwise read it back out of the
    # prose. Either way the button only ever offers — it never adds.
    recommended = picks.from_answer(answer, seen)
    if not recommended and not proposals:
        recommended = picks.fallback(seen)
    # Anything already queued for the confirmation dialog would be a second
    # button for the same decision.
    proposed_ids = {p["product"]["id"] for p in proposals if "product" in p}
    recommended = [p for p in recommended if p["id"] not in proposed_ids]

    state.add_message("assistant", answer, trace, recommended)
    if proposals:
        state.queue_confirmations(proposals)
    # Rerun so the transcript replays from state (one code path for rendering)
    # and any queued confirmation opens as a dialog.
    st.rerun()


def render() -> None:
    confirm.show_if_pending()
    alerts.banner()

    ui.page_header(
        "BuyWise",
        "An AI shopping agent for Malaysia. It compares Shopee, Lazada and "
        "Taobao on delivered cost, seller trust and warranty — then proposes "
        "what to buy, and waits for your go-ahead before touching your cart.",
    )

    if not st.session_state.messages:
        _welcome()

    _render_transcript()

    prompt = st.chat_input("Ask BuyWise what to buy…") or st.session_state.pending_prompt
    st.session_state.pending_prompt = None
    if prompt:
        _run_turn(prompt)
