"""Price watch — the listings you've marked and the price you're waiting for.

An alert is a standing instruction: *watch this listing, and flag it when the
delivered cost reaches RM1,200.* Three things make that work, and each shows
up in this page:

* **A crossing sticks.** An alert that un-fires when the price rebounds only
  ever tells you what you could already see for yourself. Once a target is
  met it stays flagged, and the page shows the price *at the moment it was
  met* alongside today's.
* **You find out.** Met-but-unseen alerts drive the badge on the nav and the
  banner at the top of every page, and stay loud until acknowledged.
* **Setting one doesn't need the agent.** Search the catalog, pick a listing,
  name a target — the answer to "how do I watch a price" without having to
  phrase it to a model first.

**The catalog file is the price feed.** An earlier version had a button that
advanced a *simulated* market a week per press, and it made the feature read
as fake: prices only ever changed because you pressed the thing that changed
them, and every target fired the moment you set it. That is gone. What
replaced it is real: ``core/catalog/products.json`` is re-read whenever it
changes on disk, and this page polls for that. Edit a price in the file and
within a few seconds the banner here says so — no restart, no simulation, no
scheduler. Whatever writes to that file in a production deployment, the
mechanism on this side is the same one.
"""

from __future__ import annotations

import streamlit as st

from core import services
from ui import components as ui
from ui import state


def unseen_count() -> int:
    """How many met alerts haven't been acknowledged. Drives the nav badge."""
    return services.get_alerts()["unseen_count"]


# How often the page re-checks the catalog file. Each poll is one stat() and,
# only if the file actually changed, a re-price of what you're tracking — so
# this can be frequent without being expensive. Slower than this and a price
# edit feels like it didn't register; faster and the reruns start fighting
# with typing in the chat box.
POLL = "4s"


@st.fragment(run_every=POLL)
def banner() -> None:
    """Live notification, shown on every page.

    A fragment with ``run_every`` so it re-checks the marketplace on a timer
    rather than only when the user happens to click something. That is what
    makes a price change *arrive* instead of being discovered: edit the
    catalog, and this appears on whatever page you were already looking at.

    Only the fragment reruns, so the poll doesn't disturb a half-typed message
    or a ranking on screen.
    """
    changes = services.market_changes()

    hits = changes["hits"]
    if hits:
        if len(hits) == 1:
            headline = (
                f"**{hits[0]['name']}** hit your target — "
                f"{ui.money(hits[0]['triggered_price'])}, you asked for "
                f"{ui.money(hits[0]['target_price'])}."
            )
        else:
            headline = f"**{len(hits)} price alerts** hit their target."
        st.success(headline, icon="🔔")

    # A drop worth knowing about even though it crossed no line you picked.
    drops = [d for d in changes["drops"] if d["product_id"] not in
             {h["product_id"] for h in hits}]
    if drops:
        first = drops[0]
        headline = (
            f"**{first['name']}** is {ui.money(abs(first['price_change']))} "
            f"cheaper than when you saved it — now "
            f"{ui.money(first['price_now'])}."
            if len(drops) == 1
            else f"**{len(drops)} things you're tracking** got cheaper."
        )
        st.info(headline, icon="📉")


def _shortlist(alert: dict) -> None:
    result = services.add_to_cart(alert["product_id"], 1)
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't add that."), icon="⚠️")
        return
    state.add_event(
        f"Shortlisted {alert['name']} at {ui.money(alert['current_total_cost'])} "
        f"— price target met"
    )
    st.rerun()


def _alert_card(alert: dict) -> None:
    current = alert["current_total_cost"]
    target = alert["target_price"]
    fired = alert["triggered"]

    with st.container(border=True):
        left, right = st.columns([4, 2])

        badge = (
            '<span class="bw-badge bw-good">Target met</span>'
            if fired
            else '<span class="bw-badge bw-ghost">Watching</span>'
        )
        new = '<span class="bw-badge bw-warn">New</span>' if alert["unseen"] else ""
        left.markdown(
            f'<div class="bw-badges">{badge}{new}'
            f'{ui.platform_badge(alert["platform"])}</div>'
            f'<div class="bw-title">{ui.esc(alert["name"])}</div>'
            f'<div class="bw-meta">{ui.esc(alert["seller"])}'
            f'{ui.SEP}target {ui.money(target)}</div>',
            unsafe_allow_html=True,
        )

        # When it fired, the number that matters is the one that met the
        # target — not whatever it drifted to since.
        headline = alert["triggered_price"] if fired else current
        sub = (
            f"now {ui.money(current)}" if fired and abs(current - headline) >= 0.01
            else "delivered" if fired
            else f"{ui.money(alert['gap_to_target'])} to go"
        )
        right.markdown(
            f'<div class="bw-price"><div class="bw-price-main">{ui.money(headline)}</div>'
            f'<div class="bw-price-sub">{ui.esc(sub)}</div></div>',
            unsafe_allow_html=True,
        )

        move = ui.price_move(alert)
        if move:
            # "Down RM162 since you started watching" is worth knowing even
            # when the target hasn't been reached.
            st.markdown(move, unsafe_allow_html=True)

        if not fired and current > 0:
            # Full bar means the price has come all the way down to the target.
            st.progress(min(1.0, max(0.0, target / current)))

        add, drop, _ = st.columns([2, 1.6, 3])
        if fired:
            if add.button(
                "Shortlist", key=f"alert_buy_{alert['id']}", type="primary",
                icon="➕", use_container_width=True,
                disabled=not alert["in_stock"],
                help="Out of stock" if not alert["in_stock"] else None,
            ):
                _shortlist(alert)
        if drop.button("Stop watching", key=f"alert_rm_{alert['id']}",
                       use_container_width=True):
            services.delete_alert(alert["product_id"])
            st.rerun()


@st.dialog("Watch a price", width="small")
def new_alert_dialog(listing: dict) -> None:
    """Set a target for one listing.

    Prefilled 10% below what it costs now, because that's the ask people
    actually make. A target at or above the current price is rejected by
    ``set_price_alert``: an alert that is already met the moment you set it
    is nearly always a slip, and it makes the feature look broken.
    """
    # Called from three pages with three shapes of the same thing: a catalog
    # listing (``id``/``total_cost``), a shortlist line and a ranking entry
    # (both ``product_id``/``line_total``). Normalise once, here.
    product_id = listing.get("id") or listing["product_id"]
    current = listing.get("total_cost") or listing.get("line_total", 0)

    with st.container(border=True):
        st.markdown(ui.listing_card(listing), unsafe_allow_html=True)

    # Derived rather than written out, so the bounds can't invert on a cheap
    # listing and hand st.number_input a max below its min.
    ceiling = float(round(max(current - 1, 0.01), 2))
    floor = min(1.0, ceiling)
    default = float(min(max(round(current * 0.9, 2), floor), ceiling))

    target = st.number_input(
        "Flag it when the delivered cost reaches",
        min_value=floor,
        max_value=ceiling,
        value=default,
        step=10.0,
        format="%.2f",
        help=f"It costs {ui.money(current)} delivered today. The target has to "
             "be below that.",
    )
    st.markdown(
        f'<p class="bw-dialog-note">That\'s '
        f"{(1 - target / current) * 100:.0f}% below today's price. BuyWise "
        "re-checks the marketplace every few seconds and will flag this the "
        "moment the delivered cost reaches your target. Once met it stays "
        "flagged, even if the price climbs back.</p>",
        unsafe_allow_html=True,
    )

    cancel, confirm = st.columns(2)
    if cancel.button("Cancel", use_container_width=True, key="alert_cancel"):
        st.rerun()
    if confirm.button("Watch it", type="primary", use_container_width=True,
                      key="alert_confirm"):
        result = services.create_alert(product_id, float(target))
        if not result.get("ok"):
            st.error(result.get("error", "Couldn't set that alert."))
            return
        state.add_event(
            f"Watching {listing['name']} for {ui.money(target)} "
            f"(now {ui.money(current)})"
        )
        st.rerun()


def _new_alert_search() -> None:
    """Find something to watch without going through the agent."""
    with st.expander("➕  Watch a new price", expanded=False):
        query = st.text_input(
            "Search the marketplace",
            placeholder="headphones, perfume, air fryer…",
            key="alert_search",
        )
        if not query:
            st.caption("Search for a listing, then set the price you're waiting for.")
            return

        found = services.browse(query, limit=6)
        if not found["listings"]:
            st.caption("Nothing matched. Try a broader word.")
            return

        for listing in found["listings"]:
            with st.container(border=True):
                st.markdown(ui.listing_card(listing), unsafe_allow_html=True)
                _, action = st.columns([3, 1.5])
                if action.button("Watch price", key=f"watch_{listing['id']}",
                                 icon="🔔", use_container_width=True):
                    new_alert_dialog(listing)


def render() -> None:
    ui.page_header(
        "Price watch",
        "Listings you're waiting on, and the delivered price you want each to "
        "reach. BuyWise re-reads its marketplace whenever the data changes and "
        "re-checks every target — once one is met it stays flagged, even if "
        "the price climbs back.",
    )

    banner()
    alerts = services.get_alerts()

    if alerts["unseen_count"]:
        if st.button("Got it", key="ack_alerts"):
            services.acknowledge_alerts()
            st.rerun()

    _new_alert_search()

    if not alerts["count"]:
        ui.empty_state(
            "🔔",
            "Nothing on watch",
            "Ask BuyWise to watch something — \"tell me if this drops below "
            "RM1200\" — or search above and set a target yourself. Then edit a "
            "price in `core/catalog/products.json` and watch it fire.",
        )
        return

    st.write("")
    for alert in alerts["alerts"]:
        _alert_card(alert)
