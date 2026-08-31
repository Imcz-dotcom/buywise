"""Orders — the one thing in BuyWise that can't be undone.

So they get their own page rather than a line in a sidebar: what was bought,
from whom, for how much, and under which reference. (Price alerts used to
share this page; they grew an interface of their own — see ``alerts.py``.)
"""

from __future__ import annotations

import streamlit as st

from lib import api, ui
from views import confirm


def _order_card(summary: dict) -> None:
    ref = summary["order_ref"]
    placed = str(summary.get("placed_at", ""))[:16].replace("T", " ")

    with st.container(border=True):
        head, total = st.columns([4, 2])
        head.markdown(
            f'<div class="bw-badges">'
            f'<span class="bw-badge bw-good">{ui.esc(summary["status"])}</span>'
            f'<span class="bw-badge bw-ghost">{ui.esc(placed)}</span></div>'
            f'<div class="bw-title">{ui.esc(ref)}</div>',
            unsafe_allow_html=True,
        )
        total.markdown(
            f'<div class="bw-price"><div class="bw-price-main">'
            f"{ui.money(summary['total'])}</div>"
            '<div class="bw-price-sub">delivered</div></div>',
            unsafe_allow_html=True,
        )

        with st.expander("What's in it"):
            try:
                detail = api.get_order(ref)
            except api.BackendError as exc:
                st.caption(str(exc))
                return
            if not detail.get("found"):
                st.caption("Order details are no longer available.")
                return
            for item in detail["items"]:
                line_total = item["unit_price"] * item["quantity"] + item["shipping"]
                st.markdown(
                    f'<div class="bw-total-row">'
                    f'<span>{item["quantity"]} × {ui.esc(item["name"])}</span>'
                    f"<span>{ui.money(round(line_total, 2))}</span></div>",
                    unsafe_allow_html=True,
                )


def render() -> None:
    # Also here, so a pending decision can't be walked away from by switching
    # pages — it follows you until you confirm or cancel it.
    confirm.show_if_pending()

    ui.page_header(
        "Orders",
        "Everything you've placed, newest first — what was in it, who sold it "
        "and what it came to.",
    )

    try:
        orders = api.get_orders()
    except api.BackendError as exc:
        st.error(f"{exc} Start it with `docker compose up` from the repo root.")
        return

    if not orders["count"]:
        ui.empty_state(
            "📦",
            "No orders yet",
            "When you approve an order, its reference and contents show up here.",
        )
        return

    for summary in orders["orders"]:
        _order_card(summary)
