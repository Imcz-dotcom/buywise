# BuyWise

An AI shopping **adviser** for the Malaysian market. You tell it who you're
buying for and what you can spend; it searches a marketplace of 286 listings,
checks who's selling, looks at 90 days of price history, and tells you what to
get and why.

**It recommends. It never buys.** There is no checkout, no order and no
payment anywhere in this repo — see [§2](#2-why-there-is-no-buy-button).

> This README is written for someone who has never built an AI agent before.
> It explains not just *what* the code does, but *why* it's built this way.
> For the higher-level "what is agentic AI" writeup, see [`REPORT.md`](REPORT.md).

---

## 1. What it looks like

You say:

> "A gift for my girlfriend — she likes animals, under RM150. Shortlist your
> top 3 for her."

And it does this, one step at a time:

```
🔎 browse_products    query: "animal gift", max_price: 150, recipient: girlfriend
📈 get_price_history  product_id: taobao-animal-plushie
📈 get_price_history  product_id: shopee-animal-plushie
📈 get_price_history  product_id: taobao-cat-mug-set
🛡️ get_seller_info    seller: "Miniso Official Store"
🛡️ get_seller_info    seller: "Cath Kidston Official Store"
➕ add_to_cart        product_id: taobao-animal-plushie,  recipient: girlfriend
➕ add_to_cart        product_id: shopee-animal-plushie,  recipient: girlfriend
➕ add_to_cart        product_id: taobao-cat-mug-set,     recipient: girlfriend

→ "**1. Miniso Large Animal Plushie – Taobao — RM69.45.** The cheapest option
   and 3% below its 90-day average. Downside: overseas import, no warranty.
   **2. Same plushies on Shopee — RM86.42.** RM17 more, but the official
   Miniso store (4.9★, 18,700+ reviews), local fulfilment, 14-day returns.
   **3. Cath Kidston Cat Mug & Coaster Set — RM100.95.** Prettier, but the
   price has risen 19.5% in two weeks.
   **My pick:** the Shopee plushies. Still affordable, official store,
   safest bet. All three are on your girlfriend's shortlist."
```

Nobody scripted that sequence. The model chose each tool and each argument
from what the previous step returned. **That is what makes it an agent** rather
than a chatbot: it plans, acts, observes the result, and decides again.

Then, on the **Shortlist** page, you tick the ones you're torn between and
press **Compare & rank**. That runs a second agent turn which has to gather
the facts before it may judge, and hands back a star rating, a one-line
verdict and pros/cons for each — see [§6](#6-the-shortlist-and-the-ranking).

---

## 2. Why there is no "buy" button

Most shopping-agent demos end with a checkout. This one deliberately doesn't,
for a simple reason: **no real marketplace lets a third party place an order
on your behalf.** A "buy" button here could only ever have been theatre — a
row written into a local SQLite table, dressed up as a purchase.

So BuyWise does everything up to the decision, and every one of those actions
is real:

| It does | It doesn't |
|---|---|
| Search 286 listings across 6 platforms | Take payment |
| Check seller trust, warranty, stock | Place an order |
| Read 90 days of price history and judge today's price against it | Track a delivery |
| Compare listings side by side and rank them out of five | Talk to a real marketplace |
| Keep a shortlist per person you're buying for | |
| Record the price you're waiting for, and tell you when it's met | |

Everything it writes is a note you can undo in one click. That is also why
nothing in the UI has a confirmation dialog: the interesting agentic moment
here isn't "may I spend your money", it's the ranking, where the model has to
fetch evidence before it is allowed to give a verdict.

---

## 3. Running it

You need **Python 3.11+**, [`uv`](https://docs.astral.sh/uv/), and an
Anthropic API key.

```bash
# 1. Put your key in .env at the repo root
echo 'ANTHROPIC_API_KEY=sk-ant-...' > .env

# 2. Run it
uv run streamlit run app.py
```

That's the whole thing — **one process**. Open http://localhost:8501.

Docker, if you prefer:

```bash
docker compose up
```

The repo is bind-mounted into the container and Streamlit is told to poll for
changes, so **editing a file on your machine updates the running app** — no
rebuild. (Polling rather than the default file-event watcher because macOS
bind mounts don't forward filesystem events into a Linux container, so the
normal watcher never fires and your edits sit there unnoticed.)

One case still needs a rebuild — and needs `-v`, because the named volume that
holds the container's virtualenv would otherwise survive it with the old
packages inside:

```bash
docker compose down -v && docker compose up -d --build   # after changing dependencies
```

Optional `.env` settings:

| Variable | Default | What it does |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Required. |
| `ANTHROPIC_MODEL` | `claude-haiku-4-5` | Any Claude model id. |
| `ANTHROPIC_WORKSPACE_ID` | empty | Only needed for identity-linked API keys. |
| `BUYWISE_DB` | `./buywise.db` | Where the SQLite file lives — the shortlist and your price alerts. Delete it to start over. |

---

## 4. How the code is laid out

```
app.py                  Streamlit entry point — the three pages and the nav

core/                   the application
  agent.py              the agent loop, the tool schemas, the system prompt
  services.py           the operations the interface may perform  ← the seam
  config.py             .env
  db.py                 SQLite: the shortlist, the alerts, and the last
                        price you saw for each — see §7
  catalog/
    products.json       286 listings + 90 days of prices, committed
    loader.py           read-only access, search and ranking
    build_catalog.py    dev-only generator that produced products.json
  tools/
    marketplace.py      browse, product detail, price history, seller trust
    shopping.py         shortlist writes, price alerts
    compare.py          compare_products (facts) and rank_products (verdict)
    calculate_total.py  delivered-cost arithmetic

ui/                     the interface, and nothing else
  components.py         the stylesheet and the reusable markup
  state.py              session state: the transcript and the last ranking
  picks.py              works out which listings an answer is recommending
  views/
    chat.py             Shop
    cart.py             Shortlist
    alerts.py           Price watch

tests/                  222 tests (1 skipped), no API key needed
```

### The layers, and which way the arrows point

Five layers. **Every import points downward, and there are no cycles** — the
same shape as a service-layer web app, minus the HTTP.

```
┌───────────────────────────────────────────────────────────┐
│  1. UI          app.py, ui/                               │
│                 draws pages, holds session state          │
└──────────────────────────┬────────────────────────────────┘
                           │  may import core.services — nothing else
┌──────────────────────────▼────────────────────────────────┐
│  2. SERVICES    core/services.py                          │
│                 the 21 operations the UI is allowed to do │
└──────────┬───────────────────────────────┬────────────────┘
           │                               │
           │ a sentence                    │ a button
┌──────────▼──────────────┐                │
│  3. AGENT  core/agent.py│                │
│     the loop + Claude   │                │
└──────────┬──────────────┘                │
           │  _HANDLERS[name](**args)      │
┌──────────▼───────────────────────────────▼────────────────┐
│  4. TOOLS       core/tools/                               │
│                 validate input, do one job, return a dict │
└──────────┬───────────────────────────────┬────────────────┘
           │ reads                         │ writes
┌──────────▼──────────────┐     ┌──────────▼────────────────┐
│  5a. CATALOG (read-only)│     │  5b. STORE (read-write)   │
│      catalog/loader.py  │     │      core/db.py           │
│      → products.json    │     │      → buywise.db (SQLite)│
└─────────────────────────┘     └───────────────────────────┘
```

**The fork under SERVICES is not a decision in the code.** Nothing inspects a
request and routes it. It is two different functions, called from two
different widgets, about 200 lines apart in `ui/views/chat.py`:

```python
prompt = st.chat_input("Ask BuyWise what to buy…")   # line 323
if prompt:
    _run_turn(prompt)             # → services.stream_agent(...)  → the agent

if st.button("Shortlist", ...):                      # line 200
    _add_pick(shown, for_whom)    # → services.add_to_cart(...)   → tools directly
```

Streamlit hands back your typed string from one widget and `True` from the
other; what runs next is just the code under each. By the time control is
inside `services.py` the choice is already made, because the caller picked a
function. There is no router in this repo — the diagram shows where control
*can* go, the way a call graph does, not a branch being taken.

One shortcut the diagram doesn't show: `services.py` also reaches layer 5
directly, for reads that have no business being a tool — `loader.search` for
the alerts page's search box, `loader.same_product` for the cross-shop panel,
`db.init_db` on startup. Downward, so it doesn't break the rule; worth knowing
before you go looking for a `browse_products` tool call that isn't there.

Two things to notice, because they're the whole architecture:

**The agent is layer 3, not the top.** It is one of two ways to reach the
tools. Buttons skip it entirely and call layer 4 directly — same functions,
same validation, no model, no latency, no cost.

**Data is split in two.** The catalog is a read-only file the app never
writes; the store is a SQLite database the app never reads *product* facts
from. What the store holds is the small amount of state that isn't in either
place: what you shortlisted, who for, and *what it cost when you saw it*.

### Every file, and what it's for

**Layer 1 — the interface.** Nothing here knows SQL, HTTP, or Anthropic.

| File | Lines | What it does |
|---|---|---|
| `app.py` | 146 | Streamlit entry point. Builds the nav (with live counts in the labels), injects CSS, and runs the page you're on. The sidebar's destructive "Erase saved data" lives here, behind the app's only confirmation step. |
| `ui/views/chat.py` | 326 | The **Shop** page. Owns `_run_turn`, which sends one message and draws the agent's steps live. Also the recommendation cards, the shop picker and the two action buttons. |
| `ui/views/cart.py` | 494 | The **Shortlist** page. One section per person, quantity and recipient controls, the per-row shop picker, and the "Compare & rank" button that starts a second agent turn. |
| `ui/views/alerts.py` | 281 | The **Price watch** page. What you're waiting for, how far away it is, and what has moved since you saved it. |
| `ui/components.py` | 694 | Every piece of markup and the whole stylesheet. Pure functions: dict in, HTML string out. No state, no I/O — which is why they're trivially testable. |
| `ui/state.py` | 150 | The wrapper around `st.session_state`: the transcript, the last ranking, and `history_payload()` — the previous turns, trimmed, that get re-sent to the model. |
| `ui/picks.py` | 149 | Reads the agent's prose and works out *which* listings it just recommended, by scoring price/seller/name mentions. That's what decides which cards appear under an answer. |

**Layer 2 — the seam.**

| File | Lines | What it does |
|---|---|---|
| `core/services.py` | 456 | The one module `ui/` may import. 21 public functions: catalog reads, shortlist and alert writes, `market_changes()` for the banner, `storefronts()` for the cross-shop panel, and `stream_agent()` / `stream_comparison()` — the only two that involve a model. Mostly thin delegation; the real logic here is the storefront comparison, which is arithmetic the model is not trusted to do. |

**Layer 3 — the agent.**

| File | Lines | What it does |
|---|---|---|
| `core/agent.py` | 515 | Three things: `SYSTEM_PROMPT` (the procedure), `TOOLS` (14 JSON schemas), and `run_agent_stream` (the loop). Plus `_HANDLERS`, the dict that maps a tool name to a real function. See [§5](#5-how-a-request-actually-works). |
| `core/config.py` | 24 | Reads `.env`. API key, model id, workspace. That's all. |

**Layer 4 — the tools.** Every one returns a plain dict and **never raises**:
a failure is `{"ok": false, "error": ...}` the model can read and recover
from.

| File | Lines | What it does |
|---|---|---|
| `core/tools/marketplace.py` | 160 | The four read tools: `browse_products`, `get_product`, `get_price_history` (90 days *plus* the summary that makes them judgeable), `get_seller_info`. |
| `core/tools/shopping.py` | 441 | Every write: shortlist add/remove/quantity/recipient, `switch_store`, and the price alerts. Most of the file is refusing bad input — invented ids, out-of-stock, quantities beyond stock, a target already met. |
| `core/tools/compare.py` | 234 | `compare_products` (flattens listings into one aligned table) and `rank_products` (the model's verdict coming *back in*, validated against the catalog). |
| `core/tools/calculate_total.py` | 34 | price + shipping + tax − discount. A tool because a model doing arithmetic in prose gets it wrong. |

**Layer 5 — the data.**

| File | Lines | What it does |
|---|---|---|
| `core/catalog/loader.py` | 400 | Read-only access to `products.json`, plus all the search logic: tokenising, field weights, the recipient boost, `diversify()`, price history. Reloads the file whenever it changes on disk — that's the price feed ([§7](#price-alerts-the-file-is-the-feed)). |
| `core/catalog/products.json` | — | 286 listings, 60 products, 121 sellers, 90 days of prices. Committed, generated from a fixed seed. |
| `core/catalog/build_catalog.py` | 628 | Dev-only. Produced the file above. **Never imported at runtime.** |
| `core/db.py` | 271 | SQLite. Two tables, raw `sqlite3`, no ORM. Opens a connection per call — at this scale that is genuinely cheaper than managing a pool. |

### The database, in full

Two tables. That's the entire persistent state of the app.

```sql
CREATE TABLE cart_items (          -- the shortlist
    product_id   TEXT PRIMARY KEY, -- points into products.json, not a FK
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    recipient    TEXT NOT NULL DEFAULT 'Unassigned',   -- free text, no enum
    price_at_add REAL,             -- delivered cost when you saved it
    added_at     TEXT NOT NULL
);

CREATE TABLE price_alerts (        -- the price watches
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id      TEXT NOT NULL,
    target_price    REAL NOT NULL,
    created_at      TEXT NOT NULL,
    created_price   REAL,          -- what it cost when you set the watch
    triggered_at    TEXT,          -- when the target was first met…
    triggered_price REAL,          -- …and at what price
    seen            INTEGER NOT NULL DEFAULT 0,
    UNIQUE (product_id, target_price)
);
```

**No product table.** Product facts live in the catalog file; the database
stores only what the catalog cannot know.

The three columns that look redundant are the interesting ones.
`price_at_add`, `created_price` and `triggered_price` exist because *"the
price dropped"* is not a fact about the catalog — it's a fact about the
catalog **and what you last saw**. With no remembered number there is nothing
to compare today's price against, and nothing to report.

### Exact flow #1: a button click (no AI at all)

You press **Shortlist** on a recommendation card. Six hops, all synchronous
function calls, no model involved:

```
1.  ui/views/chat.py:121      services.add_to_cart(listing["id"], 1, for_whom)
2.  core/services.py:263      return shopping.add_to_cart(product_id, quantity, recipient)
3.  core/tools/shopping.py    loader.get_product(product_id)   ← does this exist?
                              product["in_stock"]              ← is it buyable?
                              quantity <= product["stock_qty"] ← is there enough?
                              normalise_recipient(recipient)   ← "  ali " → "Ali"
4.  core/db.py:126            INSERT INTO cart_items ... ON CONFLICT DO UPDATE
5.  buywise.db                one row written
6.  ← back up the stack       {"ok": true, "added": {...}, "cart_total": 411.83}
```

Then the UI does what it always does after a state change:

```python
state.add_event(f"Added to {group}'s shortlist")
st.rerun()                    # redraw everything from the new state
```

**Step 3 is the important one.** The validation lives in the *tool*, not in
`services.py` and not in the UI — because that same function is what the
model calls, and the model is the caller most likely to pass a product id
that doesn't exist.

### Exact flow #2: a chat message

```
1.  ui/views/chat.py:323      st.chat_input() → _run_turn(prompt)
2.  ui/state.py               history_payload()          ← previous turns
3.  core/services.py:402      stream_agent(prompt, history)
4.  core/agent.py:404         run_agent_stream(...)
      ↻ loop, up to 12 times:
        a. POST to Anthropic: SYSTEM_PROMPT + 14 tool schemas + all messages
        b. Claude replies with a tool NAME and JSON arguments
        c. _HANDLERS[name](**args) → core/tools/… → loader.py / db.py
        d. result appended to messages → go to (a)
      ↳ Claude replies with text instead of a tool call → that's the answer
5.  ui/views/chat.py          each yielded event drawn live in "Thought process"
6.  ui/picks.py               which listings is the answer about?
7.  ui/state.py               add_message(...) → st.rerunf()
```

Steps 4a–4d are the agent, and they're the only part of this repo that isn't
ordinary Python. [§5](#5-how-a-request-actually-works) takes that loop apart
line by line.

**Note what layer 3 does *not* do:** it never touches `services.py` and never
touches SQLite. It calls the same layer-4 tools the buttons call. The model
picks *which* tool; your code decides whether anything happens.

### If you're reading the code to learn it

1. `core/agent.py` — start at `run_agent_stream` at the bottom. Everything
   above it is the two things that function needs: the tool schemas and the
   system prompt. Read [§5](#5-how-a-request-actually-works) alongside it.
2. `core/tools/marketplace.py` — one read tool, start to finish. Notice it
   returns a plain dict and never raises.
3. `core/tools/shopping.py` — one write tool. Notice how much of it is
   refusing bad input.
4. `core/services.py` — the list of everything the interface may do. Skim the
   names; it's a table of contents for the app.
5. `ui/views/chat.py` — `_run_turn` at the bottom. It's the other half of the
   generator in step 1.

Skip `core/catalog/build_catalog.py` entirely on a first pass — it's a
dev-only script that produced the data file and is never imported at runtime.

### One process, not two

BuyWise used to be two: a **FastAPI** backend and a **Streamlit** frontend
that called it over HTTP. Every interaction went

> Streamlit → `requests` → uvicorn → *the exact Python function Streamlit
> could have called itself* → JSON → back

That bought two Docker images, two lockfiles, a `BACKEND_URL` to
misconfigure, and a permanent "can't reach the backend" failure mode — for a
single client running on the same machine.

The **seam** was worth keeping, though: one named place that lists everything
the interface is allowed to do. That is `core/services.py`. What went away is
the socket, not the boundary. If BuyWise ever grows a second client — a mobile
app, a public API — that file is what you put a web framework in front of,
unchanged.

A test enforces it. `tests/test_services.py` walks the AST of every source
file and fails if anything imports `requests`, `httpx`, `fastapi` or
`uvicorn`, and separately fails if anything under `ui/` imports from `core`
other than `core.services`. The way an architecture like this regresses is by
accident — one module reaching for HTTP "just for this bit" — so it's checked
rather than documented.

---

## 5. How a request actually works

This is the section to read if you've never built an agent before. It follows
**one message** — "a gift for my girlfriend under RM150" — from the text box
to the answer on screen, naming every file it passes through.

### The one-paragraph version

Streamlit collects your sentence. `services.py` hands it to `agent.py`.
`agent.py` sends it to Claude **together with a list of 14 tools it is allowed
to ask for**. Claude replies "call `browse_products` with these arguments" —
it does not run anything. `agent.py` looks that name up in a plain Python
dictionary, runs the real function, and sends the result back. Claude asks for
another tool, or writes the final answer. The loop ends when it stops asking.

### The trace

```
you type "a gift for my girlfriend under RM150"
        │
        ▼
ui/views/chat.py      st.chat_input() catches it → _run_turn(prompt)
        │             state.history_payload()  ← the previous turns
        ▼
core/services.py      stream_agent(prompt, history)
        │             the ONE door ui/ is allowed to knock on
        ▼
core/agent.py         run_agent_stream(...)
        │
        │  ┌──────────────────── the loop, up to 12 times ───────────────┐
        │  │                                                            │
        ├──┤ 1. POST to Anthropic:  system prompt + 14 tool schemas      │
        │  │                        + every message so far              │
        │  │                                                            │
        │  │ 2. Claude answers one of two ways:                         │
        │  │                                                            │
        │  │    stop_reason == "tool_use"      stop_reason == "end_turn" │
        │  │            │                              │                │
        │  │            ▼                              ▼                │
        │  │    _run_tool("browse_products",     take the trailing      │
        │  │              {...})                 text blocks → yield    │
        │  │            │                        → return. DONE.        │
        │  │            ▼                                               │
        │  │    core/tools/marketplace.py                               │
        │  │            │                                               │
        │  │            ▼                                               │
        │  │    core/catalog/loader.py  → products.json                 │
        │  │            │                                               │
        │  │            ▼                                               │
        │  │    append the result to messages, loop again ──────────────┤
        │  └────────────────────────────────────────────────────────────┘
        │
        ▼
ui/views/chat.py      each yielded event drawn live in "Thought process"
                      state.add_message(...) → st.rerun()
```

### What Claude actually receives, and sends back

This is the part that surprises people. **The API is stateless.** Nothing is
remembered between calls; the entire conversation is re-sent every single
time. `messages` is just a Python list that grows:

```python
# ── iteration 1 ─────────────────────────────────────────────────────────
messages = [
    {"role": "user", "content": "a gift for my girlfriend under RM150"},
]
# → Claude: stop_reason "tool_use"
#   content: [ToolUseBlock(id="toolu_01", name="browse_products",
#                          input={"query": "gift", "max_price": 150,
#                                 "recipient": "girlfriend"})]

# ── iteration 2 ─────────────────────────────────────────────────────────
messages = [
    {"role": "user",      "content": "a gift for my girlfriend under RM150"},
    {"role": "assistant", "content": [ToolUseBlock(...)]},          # what it asked for
    {"role": "user",      "content": [{"type": "tool_result",       # what we ran
                                       "tool_use_id": "toolu_01",
                                       "content": [{"type": "text",
                                                    "text": "{...12 listings...}"}]}]},
]
# → Claude: stop_reason "tool_use" again — now get_price_history on the top 3

# ── iteration 5 ─────────────────────────────────────────────────────────
# ...same list, twice as long...
# → Claude: stop_reason "end_turn"
#   content: [TextBlock("**1. Miniso Large Animal Plushie — RM69.45.** ...")]
```

Three things follow from that, and they explain most of the code:

**A tool result is a `user` message.** Not a special kind of message — the
protocol only has `user` and `assistant`. Your program plays the role of the
user when it's reporting what a tool returned.

**The model never touches your data.** It emits a name and a JSON object.
Whether `add_to_cart` actually writes a row is entirely your program's choice,
which is why every write tool validates its arguments (§8) — a hallucinated
product id reaching SQLite is your bug, not the model's.

**"Agentic" is that loop, and nothing more.** No framework, no magic. The
difference between a chatbot and an agent is the `continue` at
`core/agent.py:495`: the ability to go round again with what it just learned.

### `run_agent_stream`, line by line

One function, `core/agent.py:404`, about 85 lines. It is the agent; everything
else in this repo is plumbing around it. Hand-rolled on purpose — a loop this
short is worth reading rather than importing.

**What it does in one sentence:** take a sentence, talk to Claude repeatedly —
running whatever tools Claude asks for — until Claude answers instead of
asking, reporting each step as it happens.

**1. Setup** (`:429`)

```python
if not ANTHROPIC_API_KEY:  raise RuntimeError(...)   # fail now, not mid-loop
db.init_db()                                        # tables exist before a tool writes
client = Anthropic(api_key=..., timeout=90)

messages = [ ...history... ]                        # earlier turns
messages.append({"role": "user", "content": user_request})
```

`messages` is the whole conversation, as a plain Python list. **The API is
stateless** — this list is re-sent in full on every call; nothing is
remembered server-side.

History is text-only. Past *answers* are replayed, past tool calls are not:
the model needs the context ("she likes animals"), not a transcript of every
search it ran — and replaying raw `tool_use` blocks would mean keeping each
one paired with its matching result forever.

**2. The loop** (`:453`)

```python
for _ in range(MAX_ITERATIONS):        # 12
```

A `while True` here is a bug that bills you. Twelve is enough for search →
history → seller → shortlist → answer, with room to recover from a mistake.

**3. Ask Claude** (`:455`)

```python
response = client.messages.create(
    model=MODEL, system=SYSTEM_PROMPT, tools=TOOLS, messages=messages,
)
except RateLimitError:
    time.sleep(2); continue            # costs an iteration, not the request

messages.append({"role": "assistant", "content": response.content})
```

The reply is appended **whatever it is**. That is what keeps the next
iteration coherent — Claude sees what it said last time.

**4. The fork** (`:470`) — `stop_reason` is `"tool_use"`, or it isn't.

*It wants a tool:*

```python
for block in response.content:
    if block.type != "tool_use": continue
    yield {"type": "tool_call", "name": block.name, "input": arguments}   # → the UI

    try:
        result = _run_tool(block.name, arguments)      # the real Python runs HERE
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    yield {"type": "tool_result", ...}
    tool_results.append({"type": "tool_result",
                         "tool_use_id": block.id,      # must echo the id back
                         "content": [{"type": "text",
                                      "text": json.dumps(result)}]})

messages.append({"role": "user", "content": tool_results})
continue                                               # ← round again
```

The `tool_use_id` is how Claude matches an answer to its question. A tool
crash becomes **data**, not an exception — one bad argument must not kill the
request. And that `continue` is the agent: without it, this is a chatbot that
can call a function once.

*It's finished:*

```python
tail = []
for block in reversed(response.content):
    if block.type != "text": break
    tail.append(block.text)
text = "\n\n".join(reversed(tail)).strip()

yield {"type": "text", "text": text}
return
```

Read **backwards**, deliberately. A model that narrates before acting produces
`[text "Let me check…"] [tool_use] [text <the answer>]`, and taking the first
block returns the preamble while discarding the answer.

**5. The safety net** (`:514`)

```python
yield {"type": "text", "text": "I couldn't reach a recommendation after several steps."}
```

Twelve iterations with no answer. The user gets a sentence, not a hang.

### Why `yield` and not `return`

`run_agent_stream` is a generator. It hands each event out **as it happens**
and pauses, so the page fills in live:

```
🔎 browse_products …        ← yielded during iteration 1, drawn immediately
📈 get_price_history …      ← iteration 2
🛡️ get_seller_info …        ← iteration 3
```

With `return` you would collect everything and hand back a list at the end:
one spinner for forty seconds, then a wall of text. `ui/views/chat.py` is a
`for event in …:` on the other end of these yields — that loop **is** the
Thought process panel.

Three details in there are load-bearing, and each one is a bug that was fixed:

**Tool failures come back as data, not exceptions.** The model regularly calls
tools with imperfect arguments. If that raised out of the loop the whole
request would die; as a `tool_result` the model reads the error and corrects
itself on the next turn.

**The final answer is the *trailing* run of text blocks, not the first.**
Described above — it looked like the agent had stopped working rather than
like a parsing mistake.

**The loop yields events as it goes**, which is what makes the Thought process
panel possible at all.

### Why Streamlit needs `state.py`

One more thing that trips up newcomers reading `ui/`. **Streamlit re-runs
`app.py` from the first line to the last on every single interaction** — every
click, every keystroke that submits. There is no event handler that fires in
isolation.

So local variables die constantly, and anything that must survive lives in
`st.session_state`, wrapped by `ui/state.py`. That is also why the transcript
is *replayed from state* after each turn rather than left on screen: one code
path draws the conversation, whether it's a message from ten minutes ago or
the one that just finished.

It's the same reason the shop picker in §7 works the way it does — the radio
writes to session state, the script re-runs top-down, and the card above it
redraws from the new value.

### The 14 tools

| | Tool | What it does |
|---|---|---|
| **Read** | `browse_products` | Search by text, budget, category, platform and *who it's a gift for* |
| | `get_product` | Full detail for one listing |
| | `get_price_history` | 90 days of prices **plus the summary that makes them judgeable** |
| | `get_seller_info` | Official store? Verified? Years active? Warranty support? |
| | `compare_products` | Several listings flattened into one aligned table |
| | `view_cart` / `list_price_alerts` | What's on the shortlist, what's being watched |
| | `calculate_total_cost` | price + shipping + tax − discount |
| **Write** | `add_to_cart` | Shortlist a listing, filed under who it's for |
| | `set_cart_recipient` | Move one to someone else's list |
| | `remove_from_cart` | Take it off |
| | `set_price_alert` / `remove_price_alert` | Record a price you're waiting for |
| **Verdict** | `rank_products` | The model's judgement, coming *back* through a tool |

The three groups are not a Claude concept — the API has one kind of tool. They
are a design distinction worth holding on to, because the risk is different in
each. A **read** tool that returns nonsense produces a bad answer. A **write**
tool that accepts nonsense corrupts state that outlives the request. And the
**verdict** tool doesn't fetch anything at all — it's how the model's opinion
comes *back in*, described below.

### What a tool definition actually is

A tool is not code the model can see. It's a **name, a sentence, and a JSON
Schema** — that's the entire contract. Here is a trimmed `browse_products` as
it leaves `core/agent.py`:

```python
{
    "name": "browse_products",
    "description": "Search the marketplace. Returns the best matches first, "
                   "cheapest delivered cost within that, thinned so you see "
                   "distinct products rather than the same item from six "
                   "shops. Call this before recommending anything.",
    "input_schema": {
        "type": "object",
        "properties": {
            "query":     {"type": "string",
                          "description": "Free text. Matched against name, brand, "
                                         "category, tags and who the item suits…"},
            "max_price": {"type": "number",
                          "description": "Cap on DELIVERED cost (price + shipping) in RM."},
            "platform":  {"type": "string",
                          "enum": ["shopee", "lazada", "taobao",
                                   "zalora", "lelong", "tiktok"]},
            "recipient": {"type": "string",
                          "description": "Who it's for, in the user's own words — "
                                         "'girlfriend', 'my dad', 'Ali'. It RANKS "
                                         "gift-appropriate listings higher; it does "
                                         "not exclude anything."},
        },
        "required": [],
    },
}
```

**The descriptions are the program.** The model has never seen
`marketplace.py`; those sentences are everything it knows about what the
function does. So each one is written against a specific way the call can go
wrong, not as documentation:

| The sentence | What it's there to prevent |
|---|---|
| "Don't strip a request down to one keyword" | Sending `query: "headphones"` for "noise cancelling headphones for my dad" — the discarded words are exactly the ones that rank |
| "Cap on **DELIVERED** cost (price + shipping)" | An RM150 budget filtered on listed price, then blown by RM45 of Taobao shipping |
| "It RANKS … it does not exclude anything" | Avoiding `recipient` for fear it hides results, or trusting it to have filtered — see [§6](#who-its-for-comes-from-the-user-not-the-catalog) |

Note what's *not* in the schema: `platform` has an `enum`, so six values are
the only ones possible; `recipient` deliberately has none, because any name a
person might use has to be legal. An `enum` is a promise you can keep — a
description is a request you hope is honoured. Where correctness depends on
it, use the schema; the tool then validates on top of that anyway.

There is no `web_search`. It was removed: Shopee, Lazada and Taobao are
JavaScript apps behind bot protection, so search snippets were the only thing
reachable and they lag the listing they claim to describe. An agent that can
only reach stale prices will quote them as current ones. Every tool here is
now backed by data this repo actually contains.

### The tools, one by one

Every tool follows the same contract, so read one and you can skim the rest:

* **Takes** plain JSON — strings, numbers, lists. No objects.
* **Returns** a dict. Always. Success and failure are both dicts.
* **Never raises.** A problem is `{"ok": false, "error": "...", "hint": "..."}`.
* **Validates its own arguments**, because the caller may be a language model
  that has never seen the catalog.

The `hint` field is not decoration. It's the difference between the model
retrying blindly and retrying correctly.

---

#### Read tools — `core/tools/marketplace.py`

**`browse_products(query, max_price, platform, category, recipient, limit)`**

The entry point for almost every conversation. Scores every listing against
the query, drops anything outside the filters, thins near-duplicates, returns
the top 12.

```python
{"count": 12, "total_matches": 47, "distinct_products": 9,
 "listings": [...],
 "nothing_matched": None}          # populated ONLY when the search came back empty
```

Three decisions worth understanding:

*`max_price` filters on **delivered** cost*, not the listed price. A RM150
budget that lets through a RM148 listing with RM45 of Taobao shipping is
useless.

*Results are thinned* (`loader.diversify`). Most products are carried by five
or six shops, so an unthinned list is the same item over and over. `count` is
what you got; `total_matches` tells the model how much it didn't see.

*`nothing_matched` appears only on an empty result*, and carries the
categories and platforms that exist. Told what's available, the model retries
with a filter that works instead of guessing. On a successful search the key
is `None` — otherwise it's noise on every call.

**`get_product(product_id)`** — full detail for one listing. A bad id returns
`{"found": false, "note": "No such listing. Use browse_products to find valid ids."}`
rather than an error, because the fix is a different call, not a retry.

**`get_price_history(product_id)`** — the most interesting read tool, because
it returns *conclusions*, not just data:

```python
"summary": {
    "current": 1086.95,
    "average_90d": 1181.40,
    "vs_average_pct": -8.0,
    "assessment": "below average — a good time to buy",
    "lowest_seen": 1042.10, "lowest_seen_on": "2026-07-14",
    "current_is_lowest": False, "above_lowest_by": 44.85,
    "trend_14d": "falling", "change_14d_pct": -3.2,
}
```

Nobody wants ninety numbers, and a model handed ninety numbers will
approximate rather than compute. **"8% below its 90-day average" is a claim
the agent can make because Python calculated it.** Two windows, because
"cheaper than it was in June" and "climbing since last week" are different
facts and a shopper needs both. The raw series still comes back, thinned to
weekly points.

**`get_seller_info(seller)`** — official store, verified, years active,
rating, returns policy. This is what turns "RM274 more" into "RM274 more, from
the official store with local warranty."

---

#### Write tools — `core/tools/shopping.py`

**`add_to_cart(product_id, quantity, recipient)`** — four checks before it
touches SQLite:

```python
if quantity < 1:                    → "quantity must be at least 1"
if loader.get_product(id) is None:  → "No listing with id '…'."  + hint
if not product["in_stock"]:         → "'…' is out of stock."
if quantity > product["stock_qty"]: → "Only 2 left in stock."
```

Then `normalise_recipient` tidies the name (`"  ali "` → `"Ali"`), and — the
rule from [§6](#who-its-for-comes-from-the-user-not-the-catalog) — **if nobody
said who it's for, nobody is guessed.** It goes to `Unassigned`, not to
whoever the catalog's gift tag suggests.

Returns the whole shortlist state, not just an acknowledgement: `cart_size`,
`cart_total` and the per-person `groups`. One call, and the model knows what
the screen now shows.

**`set_cart_recipient(product_id, recipient)`** — moves a row to someone
else's list. Free text; any name is legal.

**`remove_from_cart(product_id)`** — note it returns `ok: false` with an
error for a row that isn't there, rather than pretending. The model needs to
know the thing it thought it saved was never saved.

**`view_cart()`** — everything on the shortlist, **priced from the catalog on
every read**, never from stored numbers. A saved total goes stale the moment a
price moves; pricing here means the shortlist and the agent can never disagree
about what something costs. Returns `groups` (per person), `moved` (rows whose
price changed since you saved them) and `problems` (rows that left the
catalog).

**`set_price_alert(product_id, target_price)`** — refuses a target that is
already met:

```python
{"ok": False,
 "error": "'…' already costs 95.3 delivered, which is at or below 100.",
 "hint": "Set a target below the current delivered cost."}
```

Not an error in the strict sense — but an alert that fires the instant it's
created looks like a broken feature, so it's rejected with the number that
explains why.

**`remove_price_alert(product_id)`**, **`list_price_alerts()`** — and the
second one is where alerts are *evaluated*. There is no scheduler: reading the
list is what fires them. See [§7](#price-alerts-the-file-is-the-feed).

---

#### Judgement tools — `core/tools/compare.py`

**`compare_products(product_ids)`** — the same fields for every listing, so a
difference in the payload is a real difference between listings, not a
difference in how much was looked up about each. Refuses fewer than 2 ("a
comparison of one isn't one") and more than 6, and silently drops duplicate
ids.

It also pre-computes the extremes so the model doesn't re-derive them:

```python
"highlights": {
    "cheapest_delivered": "taobao-…",
    "best_reviewed": "shopee-…",
    "best_price_vs_own_history": "lazada-…",
    "out_of_stock": None,
}
```

That's deliberate division of labour: **arithmetic in Python, trade-off in the
model.** Which is cheapest is a fact; whether cheapest is worth it is not.

**`rank_products(rankings, summary)`** — the odd one out, and the most
interesting. It fetches nothing. It's how the model's *verdict* gets back into
the program:

```python
rank_products(rankings=[
    {"product_id": "shopee-animal-plushie", "stars": 4.5,
     "verdict": "Official store, local returns, RM17 more.",
     "pros": ["4.9★ seller", "14-day returns"], "cons": ["Not the cheapest"]},
    ...
], summary="Comes down to whether the warranty is worth RM17.")
```

Why route an opinion through a tool instead of just reading it out of the
prose? Because it gets **validated**: every `product_id` is resolved against
the catalog, so the ranking can only ever talk about listings that exist, at
today's prices. Unknown ids are dropped into `unknown_ids`. Stars are
*clamped* rather than rejected — a model that says 6 means "the best one", and
failing the whole ranking over it would throw away the judgement you asked
for. The UI then renders a structured result instead of parsing stars out of
English.

**`calculate_total_cost(price, shipping, tax, discount)`** — 20 lines, and it
exists because language models are unreliable at mental arithmetic. The system
prompt says to use it rather than summing in prose. A wrong total isn't a
wrong answer, it's a *confident* wrong answer.

---

#### Not every function in `tools/` is a tool

`shopping.py` also holds `update_cart_quantity`, `switch_store` and
`clear_cart`, which are **not** in `TOOLS` and not in `_HANDLERS`. The UI
calls them through `services.py`; the model cannot call them at all.

That's the line: the agent adds and removes, the *user* sets exact quantities
and overrides which shop to buy from. Letting the model also set a quantity is
one more way for it to silently undo something the user did on purpose.

### The prompt is a procedure, not a personality

`SYSTEM_PROMPT` spells out the flow a careful shopper follows:

```
intake → search → narrow → enrich → compare → recommend → refine
```

with a tool behind each step that needs facts and **nothing** behind the steps
that need judgement. Narrowing twelve results to three candidates is
reasoning, not retrieval, so there is deliberately no tool for it.

Two rules in there are worth calling out:

- *"Always call `get_price_history` on your top candidates before
  recommending them. A recommendation without price context is just a search
  result."* Without this the agent searched and answered, and every reason it
  gave was a restatement of the listing.
- *"If the request is specific enough to search on, search immediately. Only
  if it is too vague to act on, ask ONE targeted follow-up."* Agents love to
  open with a questionnaire. This one gets to work.

---

## 6. The shortlist, and the ranking

### One list per person

Almost everything people ask BuyWise for is a gift, and they arrive shopping
for several people at once. In one flat tray, "which of these should I get?"
has no answer — a perfume and a massage gun aren't alternatives unless
they're for the same person.

So every shortlisted listing carries a **recipient**, and the page renders one
group per person, each with its own count, total and ranking button. The
recipient comes from, in order:

1. what the agent passed (`add_to_cart(..., recipient="girlfriend")` — it
   heard "for my girlfriend" three messages ago);
2. failing that, the trace of the turn the button lives under — if the agent
   searched with `recipient: friends`, the **Shortlist** button under that
   answer files against Friends;
3. failing that, *Unassigned* — a visible pile with a dropdown on it;
4. and you can always change it from that dropdown, including by typing a name
   nothing else has ever heard of ("Mum", "Ali", "Secret Santa").

### Who it's for comes from the user, not the catalog

Every listing carries gift tags, and there is an obvious shortcut in them:
file an untagged shortlist row under whatever the listing says it suits. That
shortcut used to be step 3 above, and it was wrong in a way that is worth
recording, because the same mistake sat in three places at once.

A tag is the catalog's guess about a stranger. The person shopping has just
said who they are shopping for, and they are the authority on that. When the
two disagree, the catalog used to win:

* **Search filtered on it.** *"a PS5 for my girlfriend"* returned no
  PlayStation at all — the PS5 is tagged for boyfriends, siblings, friends and
  kids, so the one product the request named by name was the one thing the
  search removed.
* **The shortlist filed by it**, so a present could land on the list of
  somebody the user had never mentioned.
* **The tool schema was an `enum` of four names**, so the model had nowhere at
  all to put "for my dad".

All three are gone. `recipient` now **ranks and never filters** — a tag is
worth `_RECIPIENT_BOOST = 1`, deliberately less than the weakest field weight,
so it breaks ties between listings that already answer the query and can never
pull one in or push one out. The schema is free text. Nothing is filed under
anyone the user didn't name. The eight tags
(`girlfriend`, `boyfriend`, `friends`, `siblings`, `parents`, `grandparents`,
`colleagues`, `kids`) survive only as a prior for vague requests and as the
suggestions in that dropdown, and the system prompt says in as many words that
they are to be ignored the moment the user is specific.

### The verdict comes back through a tool

The ranking is a full agent run, not a scoring formula. The model calls
`compare_products` to get the facts, then calls **`rank_products`** with its
judgement — stars (1–5, halves fine), a one-line reason per listing, pros and
cons.

That last part is the interesting bit. The model could have written the
ranking in prose, and then the UI would be parsing stars out of English.
Making it a **tool call** means:

- the Anthropic API validates the shape before it ever reaches us;
- every `product_id` is checked against the catalog, so an invented one fails
  loudly instead of becoming a card for something that doesn't exist;
- the prices on the cards are the ones that were true when the judgement was
  made;
- the UI renders structured data, so the stars on screen and the model's
  actual verdict cannot drift apart.

The out-of-range case is clamped rather than rejected: a model that says "6
stars" means "the best one", and failing the whole ranking over it would throw
away the judgement we asked for.

---

## 7. The marketplace

`core/catalog/products.json` — 286 listings, 60 distinct products, 121
storefronts across Shopee, Lazada, Taobao, Zalora, Lelong and TikTok Shop, in
15 categories. Generated once from a fixed seed by `build_catalog.py` and
**committed**, so what you review in the file is exactly what the agent sees
and the tests can assert exact values.

Three properties of the data are what make the agent's job a real one:

**The same product costs different amounts in different shops.** That's the
whole decision: the cheapest listing is usually the grey import with no
warranty, and the trustworthy one costs more. A catalog where every product
had one price would make "which should I buy?" trivial and pointless.

**Search results are thinned.** Most products are carried by five or six
storefronts, so a relevance-ranked list is mostly the same item over and over.
`loader.diversify` keeps each product's *cheapest* listing **and** its
cheapest *official-store* listing — exactly the pair the agent is meant to
weigh — and drops the rest.

**…but the thinning is undone in the UI.** Once the agent has picked a
product, the shops it picked *between* are the interesting part, and they'd
otherwise never reach the screen. So every recommendation gets a collapsed
panel, labelled with the two facts that decide whether it's worth opening:

```
⚖️  Chosen from 5 shops · RM417.67 – RM563.02
```

Open it and you get every shop, cheapest first, with the reasons that justify
paying more than the cheapest:

```
  TAOBAO       Overseas Value Store   cheapest              RM417.67
               ★ 4.6 (559) · ⚠️ None (overseas import) · 🚚 RM23.21   lowest price
  TIKTOK SHOP  TrendyFinds MY                               RM476.05
               ★ 4.1 (117) · 🛡️ 1 year local · 🚚 RM4.90         +RM58.38
  SHOPEE       Urban Republic         out of stock          RM524.68
▍ LAZADA       JBL Official LazMall   picked  official      RM539.21
               ★ 4.9 (10,476) · 🛡️ 1 year local (JBL) · 🚚 free  +RM121.54
  SHOPEE       JBL Official Store     official              RM563.02

RM121.54 more than the cheapest of 5 shops (Taobao, Overseas Value Store)
— but official store: 1 year local (JBL Malaysia).

💰 Save RM121.54 by taking Taobao instead (Overseas Value Store, ★4.6)
   — but no warranty (overseas import).
```

That last line answers the question people ask immediately after being told to
pay more — *"so what if I just buy the cheap one?"* — with the number in it.

**All of it is computed, not written by the model** (`services.storefronts`).
It sits directly under the agent's prose, so if it could be wrong it would be
a second, unchecked opinion contradicting the first.
`tests/test_storefronts.py` asserts every RM figure in the verdict is either a
price in the table or a gap between two of them.

**And the choice is handed back.** Under the table is a radio, preselected to
BuyWise's pick:

```
Buy from
 ( ) Taobao — Overseas Value Store · RM417.67 · cheapest
 ( ) Tiktok — TrendyFinds MY · RM476.05 · +RM58.38
 (•) Lazada — JBL Official LazMall · RM539.21 · BuyWise pick · +RM121.54 · official store
```

Pick another shop and the card, the **Shortlist** button and the **Watch
price** button all follow it, and the panel adds one more computed line:

```
Your pick: Overseas Value Store on Taobao — RM121.54 less than
BuyWise's pick (JBL Official LazMall), with no warranty (overseas import).
```

That is the whole reason the panel is worth showing. Laying out that the
official store costs RM121.54 more for a warranty, and then refusing to let
someone take the other side of that trade, would make the explanation
decorative. **The recommendation is a default, not a verdict** — so it is
stated, priced, and overridable, and the override is reported in numbers
rather than argued with. The same picker sits on every shortlist row
(`services.switch_store`), because a shortlist is where people go back and
think again; switching keeps the quantity and whose list it's on, and resets
the remembered price, since *"down RM121 since you saved it"* would otherwise
be said about a price that never moved.

Search is **scored, not all-or-nothing**. An earlier version required every
word of the query to appear in the listing, which reads reasonable and behaves
terribly: *"a gift for my grandparents"* returned nothing at all, because no
listing contains the word "my". Zero results is the worst possible answer for
an agent — it can't tell "we don't sell that" from "you phrased it wrong", so
it retries vaguer and ends up recommending whatever is cheap.

### Price alerts: the file is the feed

`core/catalog/products.json` is **re-read whenever it changes on disk**. Edit a
price in it and a running app picks it up within seconds — no restart, no
import reload. That is the whole price-feed mechanism, and it is deliberately
the same shape a real one would have: something updates the data, and BuyWise
notices.

Try it. With the app running:

```bash
# change any listing's "price" in core/catalog/products.json
```

Only `"price"`. There is no `"total_cost"` in the file to keep in step with it
— delivered cost is `price + shipping`, derived on read, so a hand edit cannot
leave a second copy behind saying something else.

Within about four seconds the banner says so, on whatever page you're looking
at.

Two different things get reported, and they're kept apart on purpose:

| | What it means | How it's shown |
|---|---|---|
| **Target met** | The delivered cost reached a number *you picked* | Loud, green, and **permanent** — it stays flagged even if the price climbs back |
| **Price moved** | It's simply cheaper (or dearer) than when you saved it | Quiet, on the row: `RM1,361.66  ↓ RM211.66 (16%)` |

The second one is often the more useful. A RM211 drop is worth knowing whether
or not it happened to cross a line you guessed at three days ago.

**This is what the SQLite database is for.** "The price changed" is not a fact
about the catalog — the catalog only knows today. It's a fact about the
catalog *and what you last saw*, so `cart_items.price_at_add` and
`price_alerts.created_price` record the delivered cost at the moment you saved
each thing. Without a remembered number there is no comparison to make.

There is no scheduler, and there doesn't need to be one. Reading the alerts is
what evaluates them, and the UI polls: `banner()` is a Streamlit fragment with
`run_every="4s"`, so it re-checks on a timer without disturbing a half-typed
message or a ranking on screen. Each poll is one `stat()` call, and only
re-prices anything if the file actually changed.

**What this replaced.** There used to be a `catalog/market.py` that moved every
price on a tick, driven by an **Advance a week** button. It was removed because
it made the feature read as *fake*: prices only ever changed because you
pressed the thing that changed them, and every target fired the moment you set
it. A file you can edit is both simpler and more honest — and it makes the
alert genuinely detect something rather than perform it.

The cache has one sharp edge worth knowing about, because it cost a bug:
`lru_cache` returns a hit **before** the function body runs, so a body that
clears caches on a changed file never gets the chance. Every cached derivation
in `loader.py` is therefore a thin wrapper that touches `_data()` first (which
reloads, and drops those caches) and only then consults the cache. There's a
test for it.

---

## 8. Tests

```bash
uv run pytest
# 221 passed, 1 skipped
```

No API key needed — the Anthropic client is faked, so the loop is tested
without spending anything.

| File | What it holds the line on |
|---|---|
| `test_agent_loop.py` | The loop itself: does a `tool_use` response actually run the right Python? Does a failing tool come back as data? Is the *trailing* text taken as the answer? Is history replayed? Does it stop? |
| `test_catalog.py` | Properties of the committed data — ids unique, prices sane, every listing's seller known, no stored `total_cost` for a hand edit to contradict, and that a `recipient` reorders results without ever removing one. |
| `test_history.py` | The arithmetic behind "13% below its 90-day average". If this is wrong the agent doesn't fail, it says something confident and false. |
| `test_shopping.py` | The write tools: invented ids, out-of-stock, quantities beyond stock, alerts already met — the recipient grouping, and switching a shortlisted row to another shop. |
| `test_compare.py` | `compare_products` refuses a set of one; `rank_products` clamps out-of-range stars and rejects ids that aren't in the catalog. |
| `test_services.py` | The architecture: one process, and `ui/` may only reach `core` through `services.py`. |
| `test_picks.py` | Which listing an answer is about, and who a turn was about. |
| `test_storefronts.py` | The cross-shop comparison, the override that lets the user take a different shop, and that neither line ever quotes a number the catalog doesn't contain. |
| `test_live_prices.py` | The whole feed chain, against a real file on disk: edit it → the app sees the new price → the alert fires → the shortlist reports the drop. |

The recurring theme in the tool tests is **input the model plausibly generates
but that must not be trusted**: hallucinated product ids, quantities beyond
stock, a ranking of a listing that doesn't exist. A tool that accepts bad
input silently corrupts state that outlives the request; a tool that raises
kills the agent loop. Both are wrong — every one of these returns a structured
error the model can read and recover from.

---

## 9. Things that are deliberately not here

- **A checkout.** See [§2](#2-why-there-is-no-buy-button).
- **`web_search`.** See [§5](#the-14-tools).
- **A simulated market.** Prices change because the data changed, not because
  a random walk moved them — see [§7](#price-alerts-the-file-is-the-feed).
- **A background scheduler.** Alerts are evaluated on read. A daemon would
  make every test timing-dependent and buy nothing at this scale.
- **A second process.** See [§4](#one-process-not-two).
- **Long-term memory across sessions.** The agent remembers the conversation;
  it doesn't remember you.
