"""The cart page — everything the agent proposed and you approved, in one place.

This page exists because a shopping agent that only talks is hard to trust.
The chat says "added to your cart"; this is where you check that it did, see
what it actually costs delivered, change your mind about the quantity, and
place the order yourself.

Every control here writes through the same REST endpoints the confirmation
dialog uses, which call the same tool functions the agent would have called.
One code path, one set of validations — the cart can't reach a state through
the UI that the agent couldn't have reached, or vice versa.
"""

from __future__ import annotations

import streamlit as st

from lib import api, state, ui
from views import alerts, confirm


def _receipt(order: dict) -> None:
    """Shown once, right after an order goes through."""
    st.success(
        f"Order **{order['order_ref']}** placed — {ui.money(order['total'])}. "
        "You'll find it under Orders.",
        icon="📦",
    )
    left, right = st.columns(2)
    if left.button("View orders", use_container_width=True):
        st.session_state.last_order = None
        st.switch_page(st.session_state["_pages"]["orders"])
    if right.button("Keep shopping", type="primary", use_container_width=True):
        st.session_state.last_order = None
        st.switch_page(st.session_state["_pages"]["chat"])


def _line(line: dict) -> None:
    product_id = line["product_id"]
    quantity = line["quantity"]

    with st.container(border=True):
        st.markdown(ui.listing_card(line), unsafe_allow_html=True)

        minus, count, plus, spacer, remove = st.columns([1, 1.2, 1, 5, 2])

        if minus.button("−", key=f"dec_{product_id}", use_container_width=True,
                        help="Reduce quantity", disabled=quantity <= 1):
            _set_quantity(product_id, quantity - 1)
        count.markdown(
            f"<div style='text-align:center;padding-top:0.35rem;font-weight:650;'>"
            f"{quantity}</div>",
            unsafe_allow_html=True,
        )
        if plus.button("+", key=f"inc_{product_id}", use_container_width=True,
                       help="Add another", disabled=quantity >= line.get("stock_qty", 99)):
            _set_quantity(product_id, quantity + 1)
        spacer.write("")
        if remove.button("Remove", key=f"rm_{product_id}", use_container_width=True):
            _remove(product_id, line["name"])

        if not line["in_stock"]:
            st.warning("This listing is out of stock — remove it to check out.", icon="⚠️")


def _set_quantity(product_id: str, quantity: int) -> None:
    try:
        result = api.set_quantity(product_id, quantity)
    except api.BackendError as exc:
        st.error(str(exc))
        return
    if not result.get("ok"):
        st.toast(result.get("error", "Couldn't update that."), icon="⚠️")
        return
    st.rerun()


def _remove(product_id: str, name: str) -> None:
    try:
        api.remove_from_cart(product_id)
    except api.BackendError as exc:
        st.error(str(exc))
        return
    # Recorded in the transcript so the agent isn't left describing a cart
    # that no longer contains what it thinks it does.
    state.add_event(f"Removed {name} from the cart", ok=False)
    st.rerun()


def _summary(cart: dict) -> None:
    items_total = sum(line["unit_price"] * line["quantity"] for line in cart["items"])
    shipping = sum(line["shipping"] for line in cart["items"])

    with st.container(border=True):
        st.markdown(
            ui.total_row(ui.plural(cart["item_count"], "item"), ui.money(round(items_total, 2)))
            + ui.total_row("Shipping", ui.money(shipping) if shipping else "Free")
            + ui.total_row("Total delivered", ui.money(cart["total"]), grand=True),
            unsafe_allow_html=True,
        )
        st.write("")
        blocked = bool(cart["problems"])
        if st.button(
            "Place order",
            type="primary",
            use_container_width=True,
            disabled=blocked,
            help="Sort the problems above first" if blocked else None,
        ):
            confirm.request_order_confirmation()
        st.caption("You'll get one more confirmation before anything is ordered.")


def render() -> None:
    confirm.show_if_pending()
    alerts.banner()

    try:
        cart = api.get_cart()
    except api.BackendError as exc:
        ui.page_header("Cart", "What the agent has proposed and you've approved.")
        st.error(f"{exc} Start it with `docker compose up` from the repo root.")
        return

    count = cart["item_count"]
    ui.page_header(
        "Cart",
        "Everything you've approved so far, priced with delivery. Nothing here "
        "is ordered until you place the order.",
        count=ui.plural(count, "item") if count else None,
    )

    if st.session_state.last_order and cart["empty"]:
        _receipt(st.session_state.last_order)
        return

    if cart["empty"]:
        ui.empty_state(
            "🛒",
            "Your cart is empty",
            "Ask BuyWise for something in the chat — when it finds a good option "
            "it'll propose adding it, and you decide.",
        )
        st.write("")
        if st.button("Ask BuyWise for something", type="primary"):
            st.switch_page(st.session_state["_pages"]["chat"])
        return

    for problem in cart["problems"]:
        st.warning(problem, icon="⚠️")

    for line in cart["items"]:
        _line(line)

    st.write("")
    _summary(cart)
