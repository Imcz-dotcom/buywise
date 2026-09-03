"""Session state: the transcript, and the agent's last ranking.

Streamlit reruns the entire script top to bottom on every click, so anything
that has to survive a click lives in ``st.session_state``. Two things do:

* **The transcript** — the conversation, plus the actions the user took. An
  action taken on the shortlist page is recorded in the same list as the chat
  messages, so the transcript is a record of what *happened*, not just what
  was said, and so the agent can be told about it on the next turn.
* **The last ranking** — the agent's verdict on a shortlist, kept as the
  structured payload it came back as. It outlives the run that produced it so
  the page can be redrawn (or navigated back to) without paying for another
  agent turn, and it remembers which listings it was about, so a shortlist
  that has changed since can say so instead of showing a stale answer.
"""

from __future__ import annotations

from typing import Any, Iterator

import streamlit as st

_DEFAULTS: dict[str, Any] = {
    "messages": [],          # transcript: chat turns and action events
    "pending_prompt": None,  # a prompt queued by an example button
    "ranking": None,         # the agent's last verdict on a shortlist
    "ranking_ids": [],       # which listings that verdict was about
    "ranking_note": "",      # what the user said mattered, for the re-run
    "ranking_group": "",     # whose list it was a ranking of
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
    for_whom: str = "",
) -> None:
    """Record a turn.

    ``picks`` are the listings the answer recommended — they live on the
    message so their buttons survive a rerun instead of being recomputed (or
    lost) every time the page redraws.

    ``for_whom`` is who this turn was about, read off the agent's own tool
    arguments. Without it, clicking **Shortlist** under an answer to "a gift
    for my friends" files the listing under nobody: the model knew, the button
    didn't.
    """
    st.session_state.messages.append({
        "kind": "message",
        "role": role,
        "content": content,
        "trace": trace or [],
        "picks": picks or [],
        "for_whom": for_whom,
    })


def add_event(content: str, *, ok: bool = True) -> None:
    """Record something the *user* did — shortlisted a listing, dropped one,
    set an alert. Rendered as a chip in the transcript, and replayed to the
    agent so it never has to guess what the shortlist now holds."""
    st.session_state.messages.append(
        {"kind": "event", "role": "user", "content": content, "ok": ok}
    )


def clear_conversation() -> None:
    st.session_state.messages = []


def history_payload() -> list[dict]:
    """The transcript in the shape the agent wants: ``{role, content}``.

    Two details matter here. Events are replayed as user turns prefixed with
    a marker, because the model needs to know an action happened and that it
    came from the user, not from itself. And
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


# --- the last ranking --------------------------------------------------------

def save_ranking(
    result: dict, product_ids: list[str], note: str = "", group: str = ""
) -> None:
    """Keep the agent's verdict, and what it was a verdict *on*.

    ``group`` is whose shortlist it ranked. A ranking of four presents for
    your girlfriend says nothing about the two on your dad's list, so the
    panel has to be able to say which list it is showing.
    """
    st.session_state.ranking = result
    st.session_state.ranking_ids = list(product_ids)
    st.session_state.ranking_note = note
    st.session_state.ranking_group = group


def current_ranking() -> dict | None:
    return st.session_state.ranking


def ranking_is_stale(product_ids: list[str]) -> bool:
    """True if the shortlist has changed since the ranking was made.

    Shown rather than silently discarded: a ranking of four listings is still
    useful after a fifth is added, as long as the page is honest that the new
    one wasn't considered.
    """
    if not st.session_state.ranking:
        return False
    return set(st.session_state.ranking_ids) != set(product_ids)


def ranking_group() -> str:
    return st.session_state.get("ranking_group", "")


def clear_ranking() -> None:
    st.session_state.ranking = None
    st.session_state.ranking_ids = []
    st.session_state.ranking_group = ""


def iter_messages() -> Iterator[dict]:
    return iter(st.session_state.messages)
