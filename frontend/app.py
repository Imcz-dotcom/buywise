"""BuyWise — Streamlit frontend.

A three-page app over the FastAPI backend (``../backend/main.py``). It talks
to it purely over HTTP — the same way a Next.js frontend would — so this
folder has no dependency on the backend's Python code at all; the only
contract between them is the HTTP API.

    Shop    chat with the agent, and approve what it proposes  (views/chat.py)
    Cart    what's been approved, priced with delivery         (views/cart.py)
    Orders  what was actually bought, and prices being watched (views/orders.py)

The design decision worth knowing about is that **the agent never writes to
the store on its own**. The frontend runs it with ``confirm_writes=True``, so
``add_to_cart`` and ``place_order`` come back as proposals, and a confirmation
dialog turns them into actions only when a human clicks the button. See
``views/confirm.py`` for why that's better than asking "shall I?" in chat.

Run (two terminals, or just ``docker compose up`` from the repo root):

    cd backend  && uv run uvicorn main:app --reload
    cd frontend && uv run streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from lib import api, state, ui
from views import alerts, cart, chat, orders

st.set_page_config(
    page_title="BuyWise",
    page_icon="🛒",
    layout="centered",
    initial_sidebar_state="expanded",
)

ui.inject_css()
state.init()


def _cart_badge() -> str:
    """Item count for the nav label. The nav is the one place the cart is
    always visible, so it doubles as the "did that actually work?" signal
    after the agent proposes something."""
    try:
        count = api.get_cart()["item_count"]
    except api.BackendError:
        return "Cart"
    return f"Cart ({count})" if count else "Cart"


def _alert_badge() -> str:
    """A fired alert has to be visible from wherever you happen to be — the
    nav is the only thing on screen on all four pages."""
    unseen = alerts.unseen_count()
    return f"Alerts ({unseen})" if unseen else "Alerts"


pages = {
    "chat": st.Page(chat.render, title="Shop", icon="💬", url_path="shop", default=True),
    "cart": st.Page(cart.render, title=_cart_badge(), icon="🛒", url_path="cart"),
    "alerts": st.Page(alerts.render, title=_alert_badge(), icon="🔔", url_path="alerts"),
    "orders": st.Page(orders.render, title="Orders", icon="📦", url_path="orders"),
}
# Pages are objects, and st.switch_page wants the object, not a path — so the
# ones that link to each other need somewhere to find them.
st.session_state["_pages"] = pages

navigation = st.navigation(list(pages.values()))

with st.sidebar:
    st.divider()
    st.markdown('<div class="bw-side-label">How it works</div>', unsafe_allow_html=True)
    st.caption(
        "BuyWise decides for itself which tools to use — browsing listings, "
        "checking price history and seller trust, searching the web — then "
        "proposes what to buy. Open **Thought process** on any answer to see "
        "the steps it took. Nothing is added or ordered without your say-so."
    )

    st.divider()
    st.markdown('<div class="bw-side-label">Session</div>', unsafe_allow_html=True)
    if st.button("🗑️ Clear conversation", use_container_width=True):
        state.clear_conversation()
        st.rerun()
    if st.button("♻️ Start over", use_container_width=True):
        try:
            api.reset_demo()
            state.clear_conversation()
            st.rerun()
        except api.BackendError as exc:
            st.error(str(exc))

    st.caption(f"Backend: `{api.BACKEND_URL}`")

navigation.run()
