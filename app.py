"""BuyWise — an AI shopping adviser for the Malaysian market.

One process, one command: ``streamlit run app.py``. The interface calls the
app's own Python (``core/services.py``) directly, so there is no server to
start beside it and no ``BACKEND_URL`` to get wrong.

    Shop       chat with the agent and act on what it finds  (ui/views/chat)
    Shortlist  the people you're buying for, and the ranking (ui/views/cart)
    Alerts     prices you've marked and what you're waiting for (ui/views/alerts)

Two design decisions are worth knowing about.

**The catalog file is the price feed.** ``core/catalog/products.json`` is
re-read whenever it changes on disk, and the banner polls for that, so editing
a price there shows up in a running app within seconds. There is no simulated
market and no scheduler — a data source that changes, and a UI that notices.

**BuyWise recommends and stops there.** There is no checkout and no order
anywhere in the app, so every write it makes — shortlisting a listing, filing
it under someone, watching a price — is a note the user can undo in one click.
That is why none of them needs a confirmation dialog: the interesting agentic
moment here isn't "may I spend your money", it's the shortlist ranking, where
the model has to gather facts before it may judge.

**The shortlist is one list per person.** Most people arrive shopping for
several — a present for a girlfriend, something for their parents — and a
single flat tray makes "which of these should I get?" unanswerable, because
the things being compared aren't alternatives to each other. So each listing
is filed under who it's for, and the ranking runs within one person's list.
"""

from __future__ import annotations

import streamlit as st

from core import services
from ui import components as ui
from ui import state
from ui.views import alerts, cart, chat

st.set_page_config(
    page_title="BuyWise",
    page_icon="🛒",
    layout="centered",
    initial_sidebar_state="expanded",
)

ui.inject_css()
services.init()
state.init()


def _cart_badge() -> str:
    """Count for the nav label. The nav is the one place the shortlist is
    always visible, so it doubles as the "did that actually work?" signal
    after the agent says it added something."""
    count = len(services.get_cart()["items"])
    return f"Shortlist ({count})" if count else "Shortlist"


def _alert_badge() -> str:
    """A met target has to be visible from wherever you happen to be — the
    nav is the only thing on screen on all three pages.

    Counts met targets *and* prices that simply moved under something you're
    tracking: a RM140 drop is worth a look whether or not it crossed a line
    you happened to pick.
    """
    changes = services.market_changes()
    count = len(changes["hits"]) + len(changes["drops"])
    return f"Alerts ({count})" if count else "Alerts"


pages = {
    # No url_path on the default page: Streamlit serves it at "/" regardless,
    # and naming one advertises a URL that 404s.
    "chat": st.Page(chat.render, title="Shop", icon="💬", default=True),
    "cart": st.Page(cart.render, title=_cart_badge(), icon="🎁", url_path="shortlist"),
    "alerts": st.Page(alerts.render, title=_alert_badge(), icon="🔔", url_path="alerts"),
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
        "checking 90 days of prices, weighing seller trust — then tells you "
        "what to get and why. Open **Thought process** on any answer to see "
        "the steps it took.\n\n"
        "Shortlist a few options for someone, then have it compare them "
        "properly and score them out of five. It recommends only: there is "
        "no checkout here."
    )

    st.divider()
    st.markdown('<div class="bw-side-label">Session</div>', unsafe_allow_html=True)
    if st.button("🗑️ Clear conversation", use_container_width=True):
        state.clear_conversation()
        st.rerun()

    # The one irreversible thing in the app, and it used to be a single
    # unlabelled click called "Start over" sitting directly under "Clear
    # conversation" — two buttons that look alike, one of which quietly
    # deleted every shortlisted listing and every price alert. Everything
    # else here undoes in a click precisely so it needs no confirmation;
    # this doesn't, so it gets one, and it says what it is about to destroy.
    cart = services.get_cart()
    alerts = services.get_alerts()
    holdings = len(cart["items"]) + alerts["count"]

    if st.session_state.get("confirm_reset"):
        st.warning(
            f"Delete **{ui.plural(len(cart['items']), 'shortlisted listing')}** "
            f"and **{ui.plural(alerts['count'], 'price alert')}**? "
            "This can't be undone.",
            icon="⚠️",
        )
        keep, wipe = st.columns(2)
        if keep.button("Keep them", use_container_width=True, type="primary"):
            st.session_state.confirm_reset = False
            st.rerun()
        if wipe.button("Delete", use_container_width=True):
            services.reset_demo()
            state.clear_conversation()
            state.clear_ranking()
            st.session_state.confirm_reset = False
            st.rerun()
    elif st.button(
        "♻️ Erase saved data",
        use_container_width=True,
        help="Deletes the shortlist and every price alert. The conversation "
             "goes too.",
        disabled=not holdings,
    ):
        st.session_state.confirm_reset = True
        st.rerun()

    if not holdings:
        st.caption("Nothing saved yet — your shortlist and alerts are empty.")

navigation.run()
