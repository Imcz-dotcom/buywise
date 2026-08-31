"""Session state: the transcript, and the queue of actions waiting to be confirmed.

Streamlit reruns the entire script top to bottom on every click, so anything
that has to survive a click lives in ``st.session_state``. Two things do:

* **The transcript** — the conversation, plus the actions the user took. An
  action taken in a dialog or on the cart page is recorded in the same list
  as the chat messages, so the transcript is a record of what *happened*, not
  just what was said, and so the agent can be told about it on the next turn.
* **The confirmation queue** — a turn can propose more than one write, and a
  Streamlit dialog can only show one at a time, so proposals wait in a queue
  and are shown one after another.
"""

from __future__ import annotations

from typing import Any, Iterator

import streamlit as st

_DEFAULTS: dict[str, Any] = {
    "messages": [],          # transcript: chat turns and action events
    "confirm_queue": [],     # proposed writes waiting for a decision
    "pending_prompt": None,  # a prompt queued by an example button
    "last_order": None,      # receipt for the "order placed" screen
}


def init() -> None:
    for key, value in _DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = list(value) if isinstance(value, list) else value


# --- transcript --------------------------------------------------------------

def add_message(
    role: str,
    content: str,
    trace: list[dict] | None = None,
    picks: list[dict] | None = None,
) -> None:
    """Record a turn. ``picks`` are the listings the answer recommended — they
    live on the message so the Add-to-cart buttons survive a rerun instead of
    being recomputed (or lost) every time the page redraws."""
    st.session_state.messages.append({
        "kind": "message",
        "role": role,
        "content": content,
        "trace": trace or [],
        "picks": picks or [],
    })


def add_event(content: str, *, ok: bool = True) -> None:
    """Record something the *user* did — confirmed an add, placed an order,
    declined a proposal. Rendered as a chip in the transcript, and replayed to
    the agent so it never has to guess whether its proposal was accepted."""
    st.session_state.messages.append(
        {"kind": "event", "role": "user", "content": content, "ok": ok}
    )


def clear_conversation() -> None:
    st.session_state.messages = []
    st.session_state.confirm_queue = []
    st.session_state.last_order = None


def history_payload() -> list[dict]:
    """The transcript in the shape the backend wants: ``{role, content}``.

    Two details matter here. Events are replayed as user turns prefixed with
    a marker, because the model needs to know an action was confirmed (or
    refused) and that fact came from the user, not from itself. And
    consecutive turns with the same role are merged — the Messages API
    expects roles to alternate, and an event landing right after a user
    message would otherwise produce two user turns in a row.
    """
    turns: list[dict] = []
    for message in st.session_state.messages:
        content = message["content"]
        if message["kind"] == "event":
            content = f"[BuyWise app] {content}"
        if not content:
            continue
        if turns and turns[-1]["role"] == message["role"]:
            turns[-1]["content"] += "\n\n" + content
        else:
            turns.append({"role": message["role"], "content": content})
    return turns


# --- confirmation queue ------------------------------------------------------

def queue_confirmations(proposals: list[dict]) -> None:
    st.session_state.confirm_queue.extend(proposals)


def pending_confirmation() -> dict | None:
    queue = st.session_state.confirm_queue
    return queue[0] if queue else None


def resolve_confirmation() -> None:
    """Drop the proposal at the head of the queue — decided, either way."""
    if st.session_state.confirm_queue:
        st.session_state.confirm_queue.pop(0)


def iter_messages() -> Iterator[dict]:
    return iter(st.session_state.messages)
