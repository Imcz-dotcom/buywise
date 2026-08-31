"""Price alerts — the page that tells you a price fell while you weren't looking.

An alert is a standing instruction: *watch this listing, and tell me when the
delivered cost reaches RM1,200.* Three things make that useful rather than
decorative, and each one shows up in this page:

* **Prices have to move.** They do — see ``catalog/market.py`` on the backend.
  **Check prices now** advances the market and re-checks every target, which
  is the job a scheduled price feed would do in a real deployment.
* **A crossing has to stick.** An alert that un-fires when the price rebounds
  only ever tells you what you could already see for yourself. Once a target
  is met it stays flagged, and the page shows the price *at the moment it was
  met* alongside today's.
* **You have to find out.** Fired-but-unseen alerts drive the badge on the
  nav and the banner at the top of this page, and stay loud until acknowledged.

The other half of the page is setting one: search the catalog, pick a listing,
name a target. Which is the answer to "how do I set a price alert" without
having to phrase it to an agent first.
"""

from __future__ import annotations

import streamlit as st

from lib import api, state, ui


def unseen_count() -> int:
    """How many fired alerts haven't been acknowledged. Drives the nav badge,
    so it has to fail quietly when the backend is down."""
    try:
        return api.get_alerts()["unseen_count"]
    except api.BackendError:
        return 0


def banner() -> None:
    """The notification itself, shown on other pages so a drop finds you."""
    try:
        alerts = api.get_alerts()
    except api.BackendError:
        return
    if not alerts["unseen_count"]:
        return

    hit = [a for a in alerts["alerts"] if a["unseen"]]
    if len(hit) == 1:
        headline = (
            f"**{hit[0]['name']}** hit your target — "
            f"{ui.money(hit[0]['triggered_price'])}, you asked for "
            f"{ui.money(hit[0]['target_price'])}."
        )
    else:
        headline = f"**{len(hit)} price alerts** hit their target."
    st.success(headline, icon="🔔")


def _add_to_cart(alert: dict) -> None:
    try:
        result = api.add_to_cart(alert["product_id"], 1)
    except api.BackendError as exc:
        st.error(str(exc))
        return
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't add that."), icon="⚠️")
        return
    state.add_event(
        f"Added {alert['name']} to the cart at {ui.money(alert['current_total_cost'])} "
        f"— price alert met"
    )
    st.rerun()


def _remove(alert: dict) -> None:
    try:
        api.delete_alert(alert["product_id"])
    except api.BackendError as exc:
        st.error(str(exc))
        return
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

        if not fired and current > 0:
            # Full bar means the price has come all the way down to the target.
            st.progress(min(1.0, max(0.0, target / current)))

        buy, drop, _ = st.columns([2, 1.6, 3])
        if fired:
            if buy.button(
                "Add to cart", key=f"alert_buy_{alert['id']}", type="primary",
                icon="➕", use_container_width=True,
                disabled=not alert["in_stock"],
                help="Out of stock" if not alert["in_stock"] else None,
            ):
                _add_to_cart(alert)
        if drop.button("Stop watching", key=f"alert_rm_{alert['id']}",
                       use_container_width=True):
            _remove(alert)


@st.dialog("Watch a price", width="small")
def new_alert_dialog(listing: dict) -> None:
    """Set a target for one listing. Prefilled 10% below what it costs now,
    because that's the ask people actually make and a target above the
    current price is rejected by the backend anyway."""
    current = listing["total_cost"]

    with st.container(border=True):
        st.markdown(ui.listing_card(listing), unsafe_allow_html=True)

    target = st.number_input(
        "Tell me when the delivered cost reaches",
        min_value=1.0,
        max_value=float(round(current - 1, 2)),
        value=float(round(current * 0.9, 2)),
        step=10.0,
        format="%.2f",
        help=f"Must be below the current {ui.money(current)}.",
    )
    st.markdown(
        f'<p class="bw-dialog-note">That\'s '
        f"{(1 - target / current) * 100:.0f}% below today's price. "
        "It stays flagged once it's met, even if the price goes back up.</p>",
        unsafe_allow_html=True,
    )

    cancel, confirm = st.columns(2)
    if cancel.button("Cancel", use_container_width=True, key="alert_cancel"):
        st.rerun()
    if confirm.button("Watch it", type="primary", use_container_width=True,
                      key="alert_confirm"):
        try:
            result = api.create_alert(listing["id"], float(target))
        except api.BackendError as exc:
            st.error(str(exc))
            return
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

        try:
            found = api.browse(query, limit=6)
        except api.BackendError as exc:
            st.error(str(exc))
            return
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
        "Price alerts",
        "Listings you're waiting on. BuyWise re-checks every target against "
        "the current delivered cost — and once a target is met it stays "
        "flagged, even if the price climbs back.",
    )

    try:
        alerts = api.get_alerts()
    except api.BackendError as exc:
        st.error(f"{exc} Start it with `docker compose up` from the repo root.")
        return

    if alerts["unseen_count"]:
        banner()
        if st.button("Got it", key="ack_alerts"):
            api.acknowledge_alerts()
            st.rerun()

    check, _ = st.columns([2, 4])
    if check.button("Check prices now", icon="🔄", use_container_width=True):
        try:
            moved = api.refresh_market()
        except api.BackendError as exc:
            st.error(str(exc))
        else:
            st.toast(
                f"{moved['listings_cheaper']} listings got cheaper "
                f"({moved['listings_changed']} moved).",
                icon="🔄",
            )
            st.rerun()

    _new_alert_search()

    if not alerts["count"]:
        ui.empty_state(
            "🔔",
            "Nothing on watch",
            "Ask BuyWise to watch something — \"tell me if this drops below "
            "RM1200\" — or search above and set a target yourself.",
        )
        return

    st.write("")
    for alert in alerts["alerts"]:
        _alert_card(alert)
