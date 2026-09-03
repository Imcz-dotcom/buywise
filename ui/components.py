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

# Tool name -> (icon, human label). Keys match core/agent.py's TOOLS.
TOOL_LABELS = {
    "browse_products": ("🔎", "Browsing the marketplace"),
    "get_product": ("🏷️", "Looking up a listing"),
    "get_price_history": ("📈", "Checking 90 days of prices"),
    "get_seller_info": ("🛡️", "Checking seller trust"),
    "compare_products": ("⚖️", "Comparing side by side"),
    "rank_products": ("⭐", "Scoring and ranking"),
    "add_to_cart": ("➕", "Adding to your shortlist"),
    "remove_from_cart": ("➖", "Removing from the shortlist"),
    "view_cart": ("🛒", "Checking the shortlist"),
    "set_cart_recipient": ("🎁", "Filing it under someone"),
    "set_price_alert": ("🔔", "Setting a price alert"),
    "remove_price_alert": ("🔕", "Removing a price alert"),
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

  /* ---- ranking ------------------------------------------------------- */
  /* The verdict cards on the shortlist. Deliberately louder than a listing
     card: this is the answer to the question the page exists to ask, and it
     should not look like one more row of search results. */
  .bw-rank-head {
    display: flex; align-items: center; gap: 0.55rem; margin-bottom: 0.35rem;
  }
  .bw-rank-pos {
    flex: 0 0 auto; font-size: 1.15rem; font-weight: 700;
    min-width: 1.7rem; text-align: center; color: var(--bw-muted);
  }
  .bw-stars { display: inline-flex; align-items: baseline; gap: 0.4rem; }
  .bw-stars .glyphs {
    color: #d99b12; font-size: 1.02rem; letter-spacing: 0.06em; line-height: 1;
  }
  .bw-stars .half { opacity: 0.45; }
  .bw-stars .num {
    font-size: 0.82rem; font-weight: 700; color: var(--bw-muted);
    font-variant-numeric: tabular-nums;
  }
  .bw-verdict {
    font-size: 0.92rem; line-height: 1.55; margin: 0.5rem 0 0.2rem;
  }
  .bw-pc {
    display: grid; grid-template-columns: 1fr 1fr; gap: 0.2rem 1.2rem;
    margin-top: 0.6rem;
  }
  @media (max-width: 640px) { .bw-pc { grid-template-columns: 1fr; } }
  .bw-pc div {
    font-size: 0.83rem; color: var(--bw-muted); line-height: 1.5;
    display: flex; gap: 0.4rem; align-items: flex-start;
  }
  .bw-pc .mk { flex: 0 0 auto; font-weight: 700; }
  .bw-pc .pro .mk { color: #16a34a; }
  .bw-pc .con .mk { color: #d97706; }
  .bw-summary {
    border-left: 3px solid var(--bw-accent); background: var(--bw-surface);
    border-radius: 0 8px 8px 0; padding: 0.7rem 0.9rem;
    font-size: 0.9rem; line-height: 1.6; margin-bottom: 0.9rem;
  }
  .bw-topline {
    font-size: 0.78rem; color: var(--bw-faint); margin-top: 0.35rem;
    font-variant-numeric: tabular-nums;
  }

  /* ---- shortlist groups ---------------------------------------------- */
  /* One heading per person on the shortlist. Deliberately loud: the whole
     point of the grouping is that you can tell at a glance which list you
     are looking at, and a subtle label would defeat it. */
  .bw-group {
    display: flex; align-items: baseline; gap: 0.55rem;
    margin: 1.5rem 0 0.55rem; padding-bottom: 0.4rem;
    border-bottom: 1px solid var(--bw-line);
  }
  .bw-group .who {
    font-size: 1.02rem; font-weight: 700; letter-spacing: -0.01em;
  }
  .bw-group .n {
    font-size: 0.78rem; color: var(--bw-faint);
    font-variant-numeric: tabular-nums;
  }
  .bw-group .sum {
    margin-left: auto; font-size: 0.82rem; color: var(--bw-muted);
    font-variant-numeric: tabular-nums;
  }

  /* ---- storefront comparison ------------------------------------------ */
  /* The decision the catalog exists to pose: the same product from five or
     six shops, hundreds of ringgit apart. Lives inside an expander, so it can
     afford two lines per shop — collapsed it costs nothing, open it should
     answer "why this one and not the cheap one?" without a follow-up. */
  .bw-shop {
    display: grid; grid-template-columns: 5rem 1fr auto;
    gap: 0.15rem 0.6rem; align-items: center;
    padding: 0.45rem 0.55rem; border-radius: 8px;
    font-variant-numeric: tabular-nums;
  }
  .bw-shop + .bw-shop { margin-top: 0.2rem; }
  .bw-shop .who {
    font-size: 0.86rem; font-weight: 600; color: var(--bw-text);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .bw-shop .cost { font-size: 0.92rem; font-weight: 700; text-align: right; }
  /* Second line: the reasons, under the name; the delta, under the price. */
  .bw-shop .sub {
    grid-column: 2; font-size: 0.75rem; color: var(--bw-muted);
    line-height: 1.45;
  }
  .bw-shop .delta {
    grid-column: 3; text-align: right; font-size: 0.73rem;
    color: var(--bw-faint);
  }
  .bw-shop .delta.free { color: #15803d; font-weight: 600; }
  /* The one the agent picked, so the eye lands on it first. */
  .bw-shop.pick {
    background: color-mix(in srgb, var(--bw-accent) 10%, transparent);
    box-shadow: inset 3px 0 0 var(--bw-accent);
  }
  .bw-shop.out { opacity: 0.5; }
  .bw-shop .tag {
    display: inline-block; font-size: 0.65rem; font-weight: 700;
    letter-spacing: 0.03em; padding: 0.04rem 0.34rem; border-radius: 4px;
    margin-left: 0.35rem; vertical-align: 0.06rem;
    background: var(--bw-surface); color: var(--bw-faint);
  }
  .bw-shop .tag.rec {
    background: rgba(37, 99, 235, 0.13);
    color: #1d4ed8;
  }
  .bw-shop .tag.win {
    background: color-mix(in srgb, var(--bw-accent) 16%, transparent);
    color: var(--bw-accent);
  }
  /* The two closing lines: why this one, and what the cheap one costs you. */
  .bw-shop-note {
    font-size: 0.82rem; line-height: 1.55; color: var(--bw-text);
    margin-top: 0.7rem; padding: 0.55rem 0.7rem; border-radius: 8px;
    background: var(--bw-surface);
    border-left: 3px solid var(--bw-accent);
  }
  /* The user has overridden the recommendation — stated, not scolded. */
  .bw-shop-note.switched {
    border-left-color: #16a34a;
    color: var(--bw-muted);
  }
  .bw-shop-save {
    font-size: 0.8rem; line-height: 1.55; color: var(--bw-muted);
    margin-top: 0.4rem; padding: 0.5rem 0.7rem; border-radius: 8px;
    border: 1px dashed var(--bw-line);
  }
  .bw-shop-save b { color: var(--bw-text); }

  /* ---- price movement ------------------------------------------------- */
  /* A drop is the thing you came here for, so it gets the strong colour; a
     rise is information, not an alarm, so it stays muted. */
  .bw-move {
    display: inline-flex; align-items: baseline; gap: 0.3rem;
    font-size: 0.78rem; font-variant-numeric: tabular-nums;
    padding: 0.1rem 0.42rem; border-radius: 999px; margin-top: 0.3rem;
  }
  .bw-move.down { color: #15803d; background: color-mix(in srgb, #15803d 10%, transparent); }
  .bw-move.up   { color: var(--bw-muted); background: var(--bw-surface); }
  .bw-move .was { text-decoration: line-through; opacity: 0.65; }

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
    """A seller's rating as text — "★ 4.8" — for inline use in a meta line."""
    return f"★ {rating:.1f}" if rating else "unrated"


def star_row(score: float, *, out_of: int = 5) -> str:
    """The agent's score drawn as filled, half and empty stars.

    A number tells you 4.5; a row of stars tells you 4.5 *out of 5* without
    reading anything, and the difference between the top pick and the third
    is visible from across the room. Half stars are supported because the
    ranking tool rounds to halves — drawing 4.5 as 4 would quietly contradict
    the number printed next to it.
    """
    score = max(0.0, min(float(score), float(out_of)))
    full = int(score)
    half = (score - full) >= 0.5
    empty = out_of - full - (1 if half else 0)
    # A half star is a filled star at half opacity rather than the Unicode
    # half-star glyph, which is missing from most system fonts and renders as
    # a tofu box on exactly the machine you're demoing on.
    glyphs = (
        "★" * full
        + ('<span class="half">★</span>' if half else "")
        + "☆" * empty
    )
    return (
        f'<span class="bw-stars" title="{score:g} out of {out_of}">'
        f'<span class="glyphs">{glyphs}</span>'
        f'<span class="num">{score:g}</span></span>'
    )


def rank_medal(position: int) -> str:
    """1st, 2nd, 3rd get a medal; after that the number does the work."""
    return {1: "🥇", 2: "🥈", 3: "🥉"}.get(position, f"#{position}")


def pill(text: str, kind: str = "ghost") -> str:
    return f'<span class="bw-badge bw-{kind}">{esc(text)}</span>'


def price_context_note(context: dict | None) -> str:
    """One line placing today's price against the listing's own 90 days.

    The single most useful sentence in a recommendation and the one the old
    catalog couldn't support: "RM1,208 delivered, 11% below its 90-day
    average" is a judgement about *this* listing rather than a comparison to
    whatever else happened to be on the page.
    """
    if not context:
        return ""
    delta = context.get("vs_average_pct")
    if delta is None:
        return ""
    average = money(context["average_90d"])
    if delta <= -5:
        return f"{abs(delta):g}% below its 90-day average of {average}"
    if delta >= 5:
        return f"{delta:g}% above its 90-day average of {average}"
    return f"about its 90-day average of {average}"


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


def price_move(line: dict) -> str:
    """"was RM223.00 · down RM47.85 (21%)" — or nothing if it hasn't moved.

    Takes the whole row rather than the numbers so that callers can hand it a
    shortlist line, an alert, or anything else carrying the same movement
    fields, without unpacking four values at every call site.
    """
    if not line.get("moved"):
        return ""
    change = line["price_change"]
    arrow = "↓" if line["direction"] == "down" else "↑"
    return (
        f'<div class="bw-move {esc(line["direction"])}">'
        f'<span class="was">{money(line["price_then"])}</span>'
        f'<span>{arrow} {money(abs(change))} '
        f'({abs(line["price_change_pct"]):.0f}%)</span></div>'
    )


def storefront_summary(compared: dict) -> str:
    """The one-line label for the collapsed panel.

    Has to be worth reading *without* opening it, so it carries the two facts
    that decide whether you bother: how many shops were weighed, and how far
    apart they are. "5 shops · RM1,086.95 – RM1,400.86" says there is a
    RM314 decision inside; "2 shops · RM89 – RM92" says there isn't.
    """
    if compared.get("count", 0) < 2:
        return ""
    lead = "✅  Your pick of" if compared.get("switched") else "⚖️  Chosen from"
    return (
        f"{lead} {plural(compared['count'], 'shop')} · "
        f"{money(compared['floor'])} – {money(compared['ceiling'])}"
    )


def storefront_panel(compared: dict) -> str:
    """Every shop carrying the product, with the chosen one marked.

    Two lines per shop: who and how much on the first, why on the second —
    rating, warranty and shipping, which are exactly the things that justify
    paying more than the cheapest. Then the verdict, and (when the pick isn't
    the cheapest) what taking the cheap one would actually cost you.

    Rendered from :func:`core.services.storefronts`, so every number here is
    arithmetic over the catalog rather than anything the model said.
    """
    rows = compared.get("listings") or []
    if len(rows) < 2:
        return ""

    out = []
    for row in rows:
        tags = ""
        if row["chosen"]:
            tags += '<span class="tag win">your pick</span>'
        if row.get("recommended") and not row["chosen"]:
            tags += '<span class="tag rec">BuyWise picked</span>'
        if row["cheapest"]:
            tags += '<span class="tag">cheapest</span>'
        if row["official"]:
            tags += '<span class="tag">official store</span>'
        if not row["in_stock"]:
            tags += '<span class="tag">out of stock</span>'

        warranty = row["warranty"]
        has_warranty = "none" not in warranty.lower()
        reasons = [
            f'★ {row["seller_rating"]} ({row["reviews"]:,})',
            f'{"🛡️" if has_warranty else "⚠️"} {esc(warranty)}',
            "🚚 free delivery" if not row["shipping"]
            else f'🚚 {money(row["shipping"])} delivery',
        ]
        # Literal spaces rather than ui.SEP: that span is tuned for tight
        # metadata lines and here it collides with the emoji either side.
        detail = " &nbsp;·&nbsp; ".join(reasons)

        if row["cheapest"]:
            delta = '<span class="delta free">lowest price</span>'
        else:
            delta = f'<span class="delta">+{money(row["premium"])}</span>'

        classes = "bw-shop" + (" pick" if row["chosen"] else "") + (
            "" if row["in_stock"] else " out")
        out.append(
            f'<div class="{classes}">{platform_badge(row["platform"])}'
            f'<span class="who">{esc(row["seller"])}{tags}</span>'
            f'<span class="cost">{money(row["total_cost"])}</span>'
            f'<span class="sub">{detail}</span>{delta}</div>'
        )

    # The verdict measures the choice against the cheapest shop; the note
    # measures it against BuyWise's. When those are the same listing, both
    # lines quote the same figure and one of them is noise — and the note is
    # the more specific of the two, so it is the one that stays.
    doubled = (
        compared.get("switch_note")
        and compared.get("recommended_id") == compared.get("cheapest")
    )
    if compared.get("verdict") and not doubled:
        out.append(f'<div class="bw-shop-note">{esc(compared["verdict"])}</div>')

    # Only when the user has moved off the recommendation — otherwise it would
    # be telling them their pick is the pick.
    if compared.get("switch_note"):
        out.append(
            f'<div class="bw-shop-note switched">'
            f'{esc(compared["switch_note"])}</div>'
        )

    saving = compared.get("saving")
    if saving:
        # ``cover`` is the warranty phrased to read in a sentence — the
        # catalog writes "None (overseas import)", which would otherwise come
        # out as "no warranty — None (overseas import)".
        cover = saving.get("cover") or saving["warranty"]
        cover = (
            esc(cover) if cover.startswith("no warranty")
            else f"warranty: {esc(cover)}"
        )
        out.append(
            f'<div class="bw-shop-save">💰 <b>Save {money(saving["amount"])}</b> '
            f'by taking {esc(saving["platform"].title())} instead '
            f'({esc(saving["seller"])}, ★{saving["rating"]}) — but {cover}.</div>'
        )
    return "".join(out)


def shop_option(row: dict) -> str:
    """One line for the "buy from" picker: shop, cost, and what marks it out.

    Radio labels are plain text, so this carries no markup — which means it
    has to say in words what the panel above says with badges.
    """
    marks = []
    if row.get("recommended"):
        marks.append("BuyWise pick")
    if row["cheapest"]:
        marks.append("cheapest")
    elif row["premium"]:
        marks.append(f"+{money(row['premium'])}")
    if row["official"]:
        marks.append("official store")
    if not row["in_stock"]:
        marks.append("out of stock")
    tail = f" · {' · '.join(marks)}" if marks else ""
    return (
        f"{row['platform'].title()} — {row['seller']} · "
        f"{money(row['total_cost'])}{tail}"
    )


def group_header(recipient: str, count: int, total: float) -> str:
    """The heading above one person's slice of the shortlist."""
    icon = "🎁" if recipient != "Unassigned" else "📥"
    return (
        f'<div class="bw-group"><span class="who">{icon} {esc(recipient)}</span>'
        f'<span class="n">{plural(count, "listing")}</span>'
        f'<span class="sum">{money(total)} total</span></div>'
    )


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
