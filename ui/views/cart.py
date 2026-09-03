"""The shortlist — a list per person, and the agent's ranking of one of them.

This is the page the whole app is built around. Chat is good at answering
"what should I get?" once; it is bad at the thing people actually do, which is
gather four or five contenders over several minutes and then ask *which one*.

So the shortlist is a tray, not a cart. Nothing here buys anything — BuyWise
recommends and stops. What it does instead is turn a pile of listings into a
decision:

    file each one under who it's for  ->  tick the ones you're weighing
    ->  say what matters (optional)   ->  the agent compares them properly
    ->  a star ranking with reasons

**Every row is still editable.** Who it's for, which shop it comes from, and
whether it's here at all. The shop matters more than it looks: the same
product is carried by five storefronts at prices hundreds of ringgit apart,
BuyWise picked one, and the panel on each row shows the rest along with what
swapping would cost or save. Recommending is not deciding, and the shortlist
is where people go back and think again.

**Why it's grouped by person.** Almost everything people ask BuyWise for is a
gift, and they arrive shopping for several people at once — something for a
girlfriend, something for their parents. In one flat tray those aren't
alternatives to each other, so "rank these" has no answer: a perfume and a
massage gun aren't competing unless they're competing for the same person.
Grouping makes the comparison mean something, and it makes the page match the
way the shopping actually happened.

**Why the ranking is an agent run and not a sort.** The model has to fetch the
facts (``compare_products``) before it may judge, and its verdict comes back
through ``rank_products`` as structured data — stars, a one-line reason, pros
and cons per listing — which is what these cards are drawn from. That is the
difference between an agent and a formula: the ordering is reasoning about
warranty and seller history and where each price sits against its own 90 days,
not a weighted sum of columns.
"""

from __future__ import annotations

import re

import streamlit as st

from core import services
from core.services import MAX_TO_RANK, MIN_TO_RANK
from ui import components as ui
from ui import state
from ui.views import alerts

UNASSIGNED = "Unassigned"

PRIORITY_PLACEHOLDER = "Cheapest that I won't regret"


def _slug(name: str) -> str:
    """A widget-key-safe form of a group name. Group names are free text —
    'Mum & Dad' would otherwise collide with 'Mum, Dad' in a key."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "x"


# --- selection ---------------------------------------------------------------
# Checkbox state lives in st.session_state under a per-listing key, so a rerun
# (which happens on every click) doesn't lose what was ticked.
#
# Select-all is the awkward part. Streamlit refuses to let anything write to a
# key a checkbox already owns — including from a button callback — so the
# usual "set them all to True" raises StreamlitAPIException. The way round it
# is to stop reusing the keys: bumping a generation counter makes every
# checkbox a *new* widget, and a new widget honours the `value` it's given.
# Manual ticks survive because the generation only changes when one of the
# bulk buttons is pressed, and the counter is per group so ticking everything
# on one person's list doesn't disturb another's.

def _generation(group: str) -> int:
    return st.session_state.get(f"gen_{_slug(group)}", 0)


def _key(group: str, product_id: str) -> str:
    return f"sel{_generation(group)}_{_slug(group)}_{product_id}"


def _selected_ids(group: str, lines: list[dict]) -> list[str]:
    return [
        line["product_id"]
        for line in lines
        if st.session_state.get(_key(group, line["product_id"]), False)
    ]


def _set_all(group: str, value: bool) -> None:
    """Tick or untick one group, by retiring its current set of checkboxes."""
    st.session_state[f"gen_{_slug(group)}"] = _generation(group) + 1
    st.session_state[f"def_{_slug(group)}"] = value


# --- shortlist rows ----------------------------------------------------------

def _move(product_id: str, widget_key: str) -> None:
    """Refile a listing under someone else. Runs as the selectbox's on_change,
    so it fires when the user picks — not on every rerun."""
    services.set_recipient(product_id, st.session_state[widget_key])


def _switch(product_id: str, widget_key: str) -> None:
    """Take a different shop for the same product, from the shortlist.

    Runs as the selectbox's on_change. The row keeps its quantity and whose
    list it's on — neither of those is what changed — but its remembered price
    is reset to the new shop's, because "down RM214 since you saved it" would
    otherwise be reported about a price that never moved.
    """
    target = st.session_state[widget_key]
    if target == product_id:
        return
    result = services.switch_store(product_id, target)
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't switch shop."), icon="⚠️")
        return
    state.add_event(
        f"Switched to {result['seller']} on {result['platform'].title()} — "
        f"{ui.money(result['total_cost'])}"
    )


def _remove(product_id: str, name: str) -> None:
    services.remove_from_cart(product_id)
    # Recorded in the transcript so the agent isn't left describing a
    # shortlist that no longer contains what it thinks it does.
    state.add_event(f"Removed {name} from the shortlist", ok=False)
    st.rerun()


def _line(line: dict, group: str, group_names: list[str]) -> None:
    product_id = line["product_id"]

    with st.container(border=True):
        tick, body = st.columns([0.5, 11])
        tick.checkbox(
            "Compare",
            key=_key(group, product_id),
            value=st.session_state.get(f"def_{_slug(group)}", False),
            label_visibility="collapsed",
            help="Include this one in the ranking",
        )
        with body:
            st.markdown(ui.listing_card(line), unsafe_allow_html=True)

            # "was RM223.00 ↓ RM47.85 (21%)" — the catalog moved under it
            # since it was saved. Only shown when there is something to say.
            move = ui.price_move(line)
            if move:
                st.markdown(move, unsafe_allow_html=True)

            # The same shops panel the recommendation carried, still here
            # after the fact. A shortlist is where people go back and think
            # again, and "actually, is the cheap one really that bad?" is
            # exactly the thought they come back with — so the comparison and
            # the control that acts on it stay available, rather than being a
            # one-time offer that expired when the chat scrolled away.
            compared = services.storefronts(product_id)
            summary = ui.storefront_summary(compared)
            if summary:
                with st.expander(summary):
                    st.markdown(
                        ui.storefront_panel(compared), unsafe_allow_html=True
                    )
                    labels = {
                        row["product_id"]: ui.shop_option(row)
                        for row in compared["listings"]
                    }
                    options = list(labels)
                    # Keyed on the listing id, so switching retires this
                    # widget and builds a fresh one on the new shop instead of
                    # leaving a selection that no longer matches the row.
                    shop_key = f"shop_{product_id}"
                    st.selectbox(
                        "Buy from",
                        options=options,
                        index=options.index(product_id),
                        format_func=labels.get,
                        key=shop_key,
                        label_visibility="collapsed",
                        on_change=_switch,
                        args=(product_id, shop_key),
                        help="Same product, different shop. The shortlist "
                             "follows your choice.",
                    )

            who, watch, drop = st.columns([2.6, 1.7, 1.4])

            # The recipient is part of the key, so a move made anywhere else —
            # by the agent, or by the row above — retires this widget and
            # rebuilds it showing the truth, instead of leaving a stale
            # selection that would move the listing straight back.
            widget_key = f"who_{product_id}_{_slug(group)}"
            who.selectbox(
                "For",
                options=group_names,
                index=group_names.index(group),
                key=widget_key,
                label_visibility="collapsed",
                accept_new_options=True,
                on_change=_move,
                args=(product_id, widget_key),
                help="Who this one is for. Type a name to start a new list.",
            )
            if watch.button(
                "Watch price", key=f"sl_watch_{product_id}", icon="🔔",
                use_container_width=True,
            ):
                alerts.new_alert_dialog(line)
            if drop.button("Remove", key=f"sl_rm_{product_id}",
                           use_container_width=True):
                _remove(product_id, line["name"])

            if not line["in_stock"]:
                st.warning("Out of stock right now.", icon="⚠️")


# --- the ranking -------------------------------------------------------------

def _run_ranking(product_ids: list[str], priorities: str, group: str) -> None:
    """Stream one comparison run and keep the verdict.

    The answer we care about is the ``rank_products`` tool *result*, not the
    final text — the text is a summary of a ranking the user can already see.
    Watching the tool result rather than parsing the prose is what makes the
    cards trustworthy: they render the same structured payload that was
    validated against the catalog.
    """
    status = st.status("Comparing…", expanded=True)
    ranking: dict | None = None
    answer = ""

    for event in services.stream_comparison(
        product_ids, priorities, "" if group == UNASSIGNED else group
    ):
        kind = event.get("type")

        if kind == "tool_call":
            icon, label = ui.TOOL_LABELS.get(event["name"], ("🔧", event["name"]))
            status.update(label=f"{icon} {label}…")
            status.markdown(f"{icon} **{label}**")

        elif kind == "tool_result" and event.get("name") == "rank_products":
            result = event.get("result") or {}
            if result.get("ok"):
                ranking = result

        elif kind == "text":
            answer = event["text"]

        elif kind == "error":
            status.update(label="Something went wrong", state="error")
            st.error(event["message"])
            return

    if ranking is None:
        # The agent answered without committing to a ranking — usually because
        # it decided the question needed something else first. Its words are
        # still worth showing rather than swallowing.
        status.update(label="No ranking produced", state="error")
        st.warning(answer or "The agent didn't produce a ranking. Try again.")
        return

    status.update(label="⭐ Ranked", state="complete", expanded=False)
    ranking["closing"] = answer
    state.save_ranking(ranking, product_ids, priorities, group)
    st.rerun()


def _rank_card(entry: dict, position: int) -> None:
    with st.container(border=True):
        st.markdown(
            f'<div class="bw-rank-head">'
            f'<span class="bw-rank-pos">{ui.rank_medal(position)}</span>'
            f'{ui.star_row(entry["stars"])}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(ui.listing_card(entry), unsafe_allow_html=True)

        if entry.get("verdict"):
            st.markdown(
                f'<div class="bw-verdict">{ui.esc(entry["verdict"])}</div>',
                unsafe_allow_html=True,
            )

        note = ui.price_context_note(entry.get("price_context"))
        if note:
            st.markdown(
                f'<div class="bw-topline">📈 {ui.esc(note)}</div>',
                unsafe_allow_html=True,
            )

        rows = [
            f'<div class="pro"><span class="mk">+</span><span>{ui.esc(p)}</span></div>'
            for p in entry.get("pros", [])
        ] + [
            f'<div class="con"><span class="mk">−</span><span>{ui.esc(c)}</span></div>'
            for c in entry.get("cons", [])
        ]
        if rows:
            st.markdown(f'<div class="bw-pc">{"".join(rows)}</div>',
                        unsafe_allow_html=True)

        _, watch = st.columns([4, 1.7])
        if watch.button(
            "Watch price", key=f"rank_watch_{entry['product_id']}", icon="🔔",
            use_container_width=True,
        ):
            alerts.new_alert_dialog(entry)


def _ranking_panel(group: str, lines: list[dict]) -> None:
    """The verdict, shown under the list it is a verdict on."""
    ranking = state.current_ranking()
    if not ranking or state.ranking_group() != group:
        return

    st.write("")
    st.markdown(
        "##### ⭐ The verdict"
        if group == UNASSIGNED
        else f"##### ⭐ The verdict for {group}"
    )

    if state.ranking_is_stale([line["product_id"] for line in lines]):
        # Shown rather than silently discarded: a ranking of three listings
        # is still useful after a fourth is added, as long as the page is
        # honest that the new one wasn't considered.
        st.info(
            "This list has changed since the ranking. Re-run it to include "
            "what's new.",
            icon="🔄",
        )

    if ranking.get("summary"):
        st.markdown(
            f'<div class="bw-summary">{ui.esc(ranking["summary"])}</div>',
            unsafe_allow_html=True,
        )

    for position, entry in enumerate(ranking["ranking"], start=1):
        _rank_card(entry, position)

    if ranking.get("closing"):
        with st.expander("What BuyWise said"):
            st.markdown(ranking["closing"])

    if st.button("Clear the ranking", key="rank_clear"):
        state.clear_ranking()
        st.rerun()


def _compare_panel(group: str, lines: list[dict]) -> None:
    """The control that turns one person's list into a decision."""
    selected = _selected_ids(group, lines)
    slug = _slug(group)

    with st.container(border=True):
        # "Rank Unassigned's list" reads like a person called Unassigned.
        heading = (
            "Rank these for me" if group == UNASSIGNED
            else f"Rank {group}'s list for me"
        )
        st.markdown(f"**{heading}**")

        pick, clear = st.columns([1.4, 1])
        if pick.button("Select all", key=f"sel_all_{slug}", use_container_width=True):
            _set_all(group, True)
            st.rerun()
        if clear.button("Clear selection", key=f"sel_none_{slug}",
                        use_container_width=True):
            _set_all(group, False)
            st.rerun()

        priorities = st.text_input(
            "What matters most? (optional)",
            key=f"prio_{slug}",
            placeholder=PRIORITY_PLACEHOLDER,
            help="In your own words. It goes straight to the agent — "
                 "\"cheapest that isn't junk\" works as well as anything.",
        )

        too_many = len(selected) > MAX_TO_RANK
        if too_many:
            st.warning(
                f"Pick at most {MAX_TO_RANK} — past that a comparison stops "
                "being one you can act on.",
                icon="⚠️",
            )

        ready = MIN_TO_RANK <= len(selected) <= MAX_TO_RANK
        if st.button(
            f"⚖️  Compare & rank {ui.plural(len(selected), 'listing')}"
            if selected else "⚖️  Compare & rank",
            key=f"rank_go_{slug}",
            type="primary",
            use_container_width=True,
            disabled=not ready,
            help=None if ready else f"Tick at least {MIN_TO_RANK} listings above",
        ):
            _run_ranking(selected, priorities.strip(), group)

        st.caption(
            "BuyWise looks each one up properly — delivered cost, seller "
            "history, warranty, 90 days of prices — then scores them out of "
            "five and says why."
        )


# --- page --------------------------------------------------------------------

def _group_names(cart: dict) -> list[str]:
    """Every list a row can be moved to: the ones that exist, the catalog's
    own gift tags, and Unassigned. Users can also type a new one."""
    existing = [g["recipient"] for g in cart["groups"]]
    known = services.recipients() + [UNASSIGNED]
    return existing + [name for name in known if name not in existing]


def render() -> None:
    alerts.banner()

    cart = services.get_cart()
    count = len(cart["items"])
    groups = cart["groups"]

    ui.page_header(
        "Shortlist",
        "Everything you're weighing up, priced with delivery and filed under "
        "who it's for. Tick the ones you're torn between on someone's list "
        "and BuyWise will compare them properly and rank them — it "
        "recommends, it never buys.",
        count=(
            f"{ui.plural(count, 'listing')} · {ui.plural(len(groups), 'list')}"
            if count else None
        ),
    )

    if cart["empty"]:
        ui.empty_state(
            "🎁",
            "Nothing shortlisted yet",
            "Ask BuyWise for something in the chat, then add the options you "
            "like here. Two or more on one person's list, and it can rank them.",
        )
        st.write("")
        if st.button("Ask BuyWise for something", type="primary"):
            st.switch_page(st.session_state["_pages"]["chat"])
        return

    for problem in cart["problems"]:
        st.warning(problem, icon="⚠️")

    names = _group_names(cart)
    by_group = {g["recipient"]: [] for g in groups}
    for line in cart["items"]:
        by_group[line["recipient"]].append(line)

    for group in groups:
        who = group["recipient"]
        lines = by_group[who]

        st.markdown(
            ui.group_header(who, group["count"], group["total"]),
            unsafe_allow_html=True,
        )
        if who == UNASSIGNED:
            st.caption(
                "BuyWise couldn't tell who these are for. Use the dropdown on "
                "each one to file it — or type a name to start a new list."
            )

        for line in lines:
            _line(line, who, names)

        if len(lines) >= MIN_TO_RANK:
            _compare_panel(who, lines)
        else:
            st.caption(
                f"Add {MIN_TO_RANK - len(lines)} more to this list and BuyWise "
                "can rank them side by side."
            )

        _ranking_panel(who, lines)

    st.write("")
    if st.button("Empty the shortlist", key="sl_clear"):
        services.clear_cart()
        state.clear_ranking()
        state.add_event("Emptied the shortlist", ok=False)
        st.rerun()
