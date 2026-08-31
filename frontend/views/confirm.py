"""The confirmation dialog — the human-in-the-loop checkpoint.

This is the part of BuyWise that decides *who* commits a write. The agent
proposes; the person disposes. Concretely: the backend runs the agent with
``confirm_writes=True``, so ``add_to_cart`` and ``place_order`` never execute
inside the agent loop. They come back as ``confirm_required`` events, land in
a queue, and are shown here. The action only happens when a human clicks the
button, and then it happens through a plain REST call — no second LLM turn
between the click and the effect.

Why a dialog rather than "are you sure?" in the chat:

* A typed "yes" is an *instruction to a model*, which it can misread, act on
  twice, or attach to the wrong item. A button click is an unambiguous
  decision about one specific listing at one specific price.
* The user can see exactly what they're approving — seller, warranty,
  delivered cost — at the moment they approve it, instead of scrolling back
  through prose to check what "it" referred to.

The dialog is deliberately **not dismissible**: clicking away from a pending
purchase would leave it in an "asked but never answered" state, and the queue
would just show it again on the next rerun. Confirm or cancel — both are
recorded in the transcript so the agent knows what happened.
"""

from __future__ import annotations

import streamlit as st

from lib import api, state, ui


def _add_to_cart_body(proposal: dict) -> None:
    product = proposal["product"]
    quantity = proposal.get("quantity", 1)
    unit = product["price"]
    shipping = product["shipping"]
    line_total = proposal.get("line_total", round(unit * quantity + shipping, 2))

    with st.container(border=True):
        st.markdown(ui.listing_card(product, quantity=quantity), unsafe_allow_html=True)

    st.markdown(
        ui.total_row(f"{quantity} × {ui.money(unit)}", ui.money(round(unit * quantity, 2)))
        + ui.total_row("Shipping", ui.money(shipping) if shipping else "Free")
        + ui.total_row("Added to cart", ui.money(line_total), grand=True),
        unsafe_allow_html=True,
    )
    st.markdown(
        '<p class="bw-dialog-note">Adding to the cart doesn\'t buy anything. '
        "You can change the quantity or remove it on the Cart page, and nothing "
        "is ordered until you confirm the order itself.</p>",
        unsafe_allow_html=True,
    )


def _place_order_body(proposal: dict) -> None:
    cart = proposal["cart"]

    for line in cart["items"]:
        with st.container(border=True):
            st.markdown(ui.listing_card(line), unsafe_allow_html=True)

    st.markdown(
        ui.total_row(ui.plural(cart["item_count"], "item"), ui.money(cart["total"]))
        + ui.total_row("Order total", ui.money(cart["total"]), grand=True),
        unsafe_allow_html=True,
    )
    st.warning(
        "This one can't be undone — it checks out your cart and creates an order.",
        icon="⚠️",
    )


def _confirm_add(proposal: dict) -> None:
    product = proposal["product"]
    quantity = proposal.get("quantity", 1)
    try:
        result = api.add_to_cart(product["id"], quantity)
    except api.BackendError as exc:
        st.error(str(exc))
        return

    if not result.get("ok"):
        st.error(result.get("error", "The backend refused that."))
        return

    state.add_event(
        f"Added {quantity} × {product['name']} to the cart — "
        f"{ui.money(proposal.get('line_total', product['total_cost']))}"
    )
    state.resolve_confirmation()
    st.rerun()


def _confirm_order(proposal: dict) -> None:
    try:
        result = api.checkout()
    except api.BackendError as exc:
        st.error(str(exc))
        return

    if not result.get("ok"):
        st.error(result.get("error", "The backend refused that."))
        return

    st.session_state.last_order = result
    state.add_event(f"Order {result['order_ref']} placed — {ui.money(result['total'])}")
    state.resolve_confirmation()
    st.rerun()


def _decline(proposal: dict) -> None:
    if proposal["action"] == "add_to_cart":
        state.add_event(
            f"Declined to add {proposal['product']['name']} to the cart", ok=False
        )
    else:
        state.add_event("Declined to place the order", ok=False)
    state.resolve_confirmation()
    st.rerun()


@st.dialog("Confirm", width="small", dismissible=False)
def confirmation_dialog(proposal: dict) -> None:
    """Show the proposal at the head of the queue and wait for a decision."""
    is_order = proposal["action"] == "place_order"

    st.markdown(
        f"**{'Place this order?' if is_order else 'Add this to your cart?'}**"
    )
    st.caption(
        "BuyWise proposed this — it doesn't happen until you say so."
        if proposal.get("source") == "agent"
        else "You asked for this from the cart."
    )

    if is_order:
        _place_order_body(proposal)
    else:
        _add_to_cart_body(proposal)

    remaining = len(st.session_state.confirm_queue) - 1
    if remaining > 0:
        st.caption(f"{remaining} more action waiting after this one.")

    left, right = st.columns(2)
    if left.button("Cancel", use_container_width=True, key="bw_confirm_no"):
        _decline(proposal)
    confirm_label = "Place order" if is_order else "Add to cart"
    if right.button(
        confirm_label, type="primary", use_container_width=True, key="bw_confirm_yes"
    ):
        _confirm_order(proposal) if is_order else _confirm_add(proposal)


def show_if_pending() -> None:
    """Open the dialog if anything is waiting. Call this at the top of a page."""
    proposal = state.pending_confirmation()
    if proposal is not None:
        confirmation_dialog(proposal)


def request_order_confirmation() -> None:
    """Queue an order confirmation the user asked for from the cart page."""
    try:
        cart = api.get_cart()
    except api.BackendError as exc:
        st.error(str(exc))
        return
    if cart["empty"]:
        st.warning("Your cart is empty.")
        return
    state.queue_confirmations([
        {"action": "place_order", "cart": cart, "source": "cart"}
    ])
    st.rerun()
