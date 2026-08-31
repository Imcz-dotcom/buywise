"""Shared look and feel: the stylesheet, and the bits of markup reused across pages.

Streamlit gives you working widgets and a default theme that looks like every
other Streamlit app. The gap between "a demo that works" and "a product" is
mostly here: consistent spacing, one type scale, cards that read as objects,
and prices that look like prices.

Two rules this module follows:

* **Every HTML string is emitted on a single line.** Streamlit renders these
  through Markdown, and Markdown turns an indented line into a code block —
  so pretty-printed HTML silently renders as source. Hence the ``"".join``
  style below rather than triple-quoted blocks.
* **Colours come from Streamlit's own theme variables** wherever possible
  (``--text-color``, ``--background-color``, ``--primary-color``), with
  ``color-mix`` for the in-between tones. That way the app follows the user's
  light/dark setting instead of hard-coding one and looking broken in the
  other.
"""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

# The catalog has no images — it's generated data — so each listing gets the
# emoji for its category instead. A flat grey box would read as "image failed
# to load"; this reads as deliberate.
CATEGORY_EMOJI = {
    "Audio": "🎧",
    "Beauty": "💄",
    "Coffee": "☕",
    "Fashion": "👜",
    "Gaming": "🎮",
    "Gifts": "🎁",
    "Health": "🩺",
    "Hobby": "🎨",
    "Home": "🏠",
    "Jewellery": "💍",
    "Kitchen": "🍳",
    "Laptops": "💻",
    "Phones": "📱",
    "TV": "📺",
    "Wearables": "⌚",
}

PLATFORM_LABEL = {
    "shopee": "Shopee",
    "lazada": "Lazada",
    "taobao": "Taobao",
    "zalora": "Zalora",
    "lelong": "Lelong",
    "tiktok": "TikTok Shop",
}

# Middle dot between metadata fragments. Kept as a constant because an
# f-string expression can't contain a backslash-escaped quote on Python 3.11.
SEP = "<span class='sep'>·</span>"

# Tool name -> (icon, human label). Keys match the backend's agent.py.
TOOL_LABELS = {
    "web_search": ("🌐", "Searching the web"),
    "browse_products": ("🔎", "Browsing the marketplace"),
    "get_product": ("🏷️", "Looking up a listing"),
    "get_price_history": ("📈", "Checking price history"),
    "get_seller_info": ("🛡️", "Checking seller trust"),
    "add_to_cart": ("➕", "Proposing an item for your cart"),
    "remove_from_cart": ("➖", "Removing from cart"),
    "view_cart": ("🛒", "Checking the cart"),
    "place_order": ("✅", "Proposing to place the order"),
    "get_order_status": ("📦", "Checking order status"),
    "list_orders": ("📦", "Listing orders"),
    "set_price_alert": ("🔔", "Setting a price alert"),
    "list_price_alerts": ("🔔", "Checking price alerts"),
    "calculate_total_cost": ("🧮", "Calculating delivered cost"),
}

CSS = """
<style>
  /* ---- layout -------------------------------------------------------- */
  .block-container { padding-top: 2.4rem; padding-bottom: 6rem; max-width: 54rem; }
  footer, [data-testid="stDecoration"] { visibility: hidden; }

  /* Design tokens.

     Streamlit stopped exposing its theme as CSS variables (--text-color and
     friends resolve to nothing in 1.62), so these are built from
     `currentColor` instead: every tone is a translucent mix of the inherited
     text colour over whatever is behind it. That's not a workaround, it's the
     better dependency — flip the app to dark from the settings menu and the
     hairlines, muted text and card surfaces all invert with it, because they
     were never absolute colours to begin with. Only the accent is literal,
     and it matches primaryColor in .streamlit/config.toml. */
  :root {
    --bw-accent:  #0E7C6B;
    --bw-line:      color-mix(in srgb, currentColor 14%, transparent);
    --bw-line-soft: color-mix(in srgb, currentColor 8%, transparent);
    --bw-muted:     color-mix(in srgb, currentColor 62%, transparent);
    --bw-faint:     color-mix(in srgb, currentColor 45%, transparent);
    --bw-surface:   color-mix(in srgb, currentColor 4%, transparent);
    --bw-tint:      color-mix(in srgb, var(--bw-accent) 14%, transparent);
    --bw-radius:  14px;
  }

  /* ---- page header --------------------------------------------------- */
  .bw-head { display: flex; align-items: baseline; gap: 0.6rem; margin-bottom: 0.2rem; }
  .bw-head h1 { font-size: 1.9rem; font-weight: 700; letter-spacing: -0.025em; margin: 0; }
  .bw-head .bw-count {
    font-size: 0.85rem; font-weight: 600; color: var(--bw-muted);
    background: var(--bw-surface); border: 1px solid var(--bw-line);
    border-radius: 999px; padding: 0.1rem 0.6rem;
  }
  .bw-sub { color: var(--bw-muted); font-size: 0.93rem; margin: 0 0 1.5rem; line-height: 1.55; }

  /* ---- listing card -------------------------------------------------- */
  .bw-card { display: flex; gap: 0.9rem; align-items: flex-start; }
  .bw-thumb {
    flex: 0 0 auto; width: 54px; height: 54px; border-radius: 12px;
    background: var(--bw-tint); display: grid; place-items: center; font-size: 1.6rem;
  }
  .bw-body { flex: 1 1 auto; min-width: 0; }
  .bw-title {
    font-weight: 650; font-size: 1rem; line-height: 1.3; letter-spacing: -0.01em;
    margin: 0.15rem 0 0.2rem;
  }
  .bw-meta { font-size: 0.82rem; color: var(--bw-muted); line-height: 1.5; }
  .bw-meta .sep { opacity: 0.4; margin: 0 0.35rem; }

  /* ---- badges -------------------------------------------------------- */
  .bw-badges { display: flex; flex-wrap: wrap; gap: 0.3rem; align-items: center; }
  .bw-badge {
    font-size: 0.68rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    padding: 0.12rem 0.42rem; border-radius: 5px; white-space: nowrap;
  }
  .bw-shopee { background: rgba(238, 77, 45, 0.14); color: #d63c1c; }
  .bw-lazada { background: rgba(24, 92, 232, 0.14); color: #1b5fd0; }
  .bw-taobao { background: rgba(255, 68, 0, 0.13); color: #e04000; }
  .bw-zalora { background: rgba(124, 58, 237, 0.14); color: #6d28d9; }
  .bw-lelong { background: rgba(5, 150, 105, 0.15); color: #047857; }
  .bw-tiktok { background: rgba(236, 72, 153, 0.15); color: #db2777; }
  .bw-ghost {
    background: transparent; color: var(--bw-faint);
    border: 1px solid var(--bw-line); text-transform: none; letter-spacing: 0;
    font-weight: 600;
  }
  .bw-good, .bw-warn { text-transform: none; letter-spacing: 0; font-weight: 600; }
  .bw-good { background: color-mix(in srgb, #16a34a 16%, transparent); color: #15803d; }
  .bw-warn { background: color-mix(in srgb, #d97706 18%, transparent); color: #b45309; }

  /* ---- price --------------------------------------------------------- */
  .bw-price { flex: 0 0 auto; text-align: right; }
  .bw-price-main {
    font-size: 1.12rem; font-weight: 700; letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums; white-space: nowrap;
  }
  .bw-price-sub {
    font-size: 0.75rem; color: var(--bw-faint); white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  /* ---- totals panel -------------------------------------------------- */
  .bw-total-row {
    display: flex; justify-content: space-between; align-items: baseline;
    font-size: 0.88rem; color: var(--bw-muted); padding: 0.22rem 0;
    font-variant-numeric: tabular-nums;
  }
  .bw-total-row.grand {
    font-size: 1.15rem; font-weight: 700; color: inherit;
    border-top: 1px solid var(--bw-line); margin-top: 0.45rem; padding-top: 0.6rem;
    letter-spacing: -0.02em;
  }

  /* ---- transcript ---------------------------------------------------- */
  [data-testid="stChatMessage"] {
    background: transparent; padding: 0.15rem 0 0.5rem; gap: 0.75rem;
  }
  [data-testid="stChatMessage"] [data-testid="stChatMessageContent"] p { line-height: 1.62; }

  /* An action the user took, shown inline in the conversation so the
     transcript is a full record of what happened — not just what was said. */
  .bw-event {
    display: flex; gap: 0.5rem; align-items: center;
    font-size: 0.85rem; font-weight: 550;
    border: 1px solid var(--bw-line); border-left: 3px solid var(--bw-faint);
    border-radius: 8px; padding: 0.5rem 0.75rem; margin: 0.1rem 0 0.9rem;
    background: var(--bw-surface); color: var(--bw-muted);
  }
  .bw-event .ic { flex: 0 0 auto; }
  .bw-event.ok { border-left-color: #16a34a; color: inherit; }
  .bw-event.no { border-left-color: var(--bw-faint); }

  .bw-trace-arg {
    color: var(--bw-faint); font-size: 0.8rem; margin: -0.35rem 0 0.5rem 1.55rem;
  }

  /* ---- empty states -------------------------------------------------- */
  .bw-empty {
    border: 1px dashed var(--bw-line); border-radius: var(--bw-radius);
    padding: 2.4rem 1.5rem; text-align: center; background: var(--bw-surface);
  }
  .bw-empty .icon { font-size: 2.1rem; display: block; margin-bottom: 0.5rem; opacity: 0.85; }
  .bw-empty .title { font-weight: 650; margin-bottom: 0.25rem; }
  .bw-empty .hint { color: var(--bw-muted); font-size: 0.88rem; }

  /* ---- misc ---------------------------------------------------------- */
  .bw-dialog-note {
    font-size: 0.82rem; color: var(--bw-muted); line-height: 1.5;
    border-left: 2px solid var(--bw-line); padding-left: 0.7rem; margin: 0.2rem 0 0.4rem;
  }
  [data-testid="stSidebar"] .bw-side-label {
    font-size: 0.7rem; font-weight: 700; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--bw-faint); margin: 0.2rem 0 0.4rem;
  }
  hr { margin: 1.1rem 0; border-color: var(--bw-line-soft); }
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


# --- small formatters --------------------------------------------------------

def money(amount: float | int) -> str:
    """RM with thousands separators and two decimals — always the same shape,
    so prices line up in a column instead of jittering."""
    return f"RM{amount:,.2f}"


def plural(count: int, noun: str) -> str:
    """"1 item" / "3 items" — never "1 item(s)"."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def esc(value: Any) -> str:
    return html.escape(str(value))


def emoji_for(product: dict) -> str:
    return CATEGORY_EMOJI.get(product.get("category", ""), "🛍️")


def platform_badge(platform: str) -> str:
    key = (platform or "").lower()
    label = PLATFORM_LABEL.get(key, platform or "—")
    return f'<span class="bw-badge bw-{esc(key)}">{esc(label)}</span>'


def stars(rating: float | None) -> str:
    return f"★ {rating:.1f}" if rating else "unrated"


# --- composed markup ---------------------------------------------------------

def listing_card(product: dict, *, quantity: int | None = None) -> str:
    """One listing rendered as a card: thumb, badges, title, seller, price.

    Takes either a catalog product (``price``/``shipping``/``total_cost``) or
    a cart line (``unit_price``/``line_total``) — the two disagree on field
    names, and normalising here keeps that ugliness out of the pages.
    """
    unit = product.get("price", product.get("unit_price", 0))
    shipping = product.get("shipping", 0)
    qty = quantity if quantity is not None else product.get("quantity", 1)
    total = product.get("line_total", round(unit * qty + shipping, 2))

    badges = [platform_badge(product.get("platform", ""))]
    if product.get("category"):
        badges.append(f'<span class="bw-badge bw-ghost">{esc(product["category"])}</span>')
    warranty = (product.get("warranty") or "").lower()
    if warranty and "no " not in warranty and "none" not in warranty:
        badges.append(f'<span class="bw-badge bw-good">{esc(product["warranty"])}</span>')
    elif warranty:
        badges.append(f'<span class="bw-badge bw-warn">{esc(product["warranty"])}</span>')

    meta = [esc(product.get("seller", "—"))]
    if product.get("seller_rating"):
        reviews = product.get("reviews")
        rating = stars(product["seller_rating"])
        meta.append(f"{rating}{f' ({reviews:,})' if reviews else ''}")
    if qty and qty > 1:
        meta.append(f"{qty} × {money(unit)}")

    ship_line = f"incl. {money(shipping)} shipping" if shipping else "free shipping"

    return "".join([
        '<div class="bw-card">',
        f'<div class="bw-thumb">{emoji_for(product)}</div>',
        '<div class="bw-body">',
        f'<div class="bw-badges">{"".join(badges)}</div>',
        f'<div class="bw-title">{esc(product.get("name", "Unknown listing"))}</div>',
        f'<div class="bw-meta">{SEP.join(meta)}</div>',
        "</div>",
        '<div class="bw-price">',
        f'<div class="bw-price-main">{money(total)}</div>',
        f'<div class="bw-price-sub">{ship_line}</div>',
        "</div></div>",
    ])


def total_row(label: str, value: str, *, grand: bool = False) -> str:
    cls = "bw-total-row grand" if grand else "bw-total-row"
    return f'<div class="{cls}"><span>{esc(label)}</span><span>{esc(value)}</span></div>'


def page_header(title: str, subtitle: str, *, count: str | None = None) -> None:
    chip = f'<span class="bw-count">{esc(count)}</span>' if count else ""
    st.markdown(
        f'<div class="bw-head"><h1>{esc(title)}</h1>{chip}</div>'
        f'<p class="bw-sub">{subtitle}</p>',
        unsafe_allow_html=True,
    )


def empty_state(icon: str, title: str, hint: str) -> None:
    st.markdown(
        f'<div class="bw-empty"><span class="icon">{icon}</span>'
        f'<div class="title">{esc(title)}</div>'
        f'<div class="hint">{esc(hint)}</div></div>',
        unsafe_allow_html=True,
    )


def event_chip(text: str, *, icon: str = "", ok: bool = True) -> str:
    mark = f'<span class="ic">{icon}</span>' if icon else ""
    return f'<div class="bw-event {"ok" if ok else "no"}">{mark}<span>{esc(text)}</span></div>'
