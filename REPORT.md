# BuyWise — Agentic AI System Report

This report answers the assignment brief directly: what an agentic AI system
is, how BuyWise implements one, how to run it, and how quality is assured.
It complements [`README.md`](README.md) (a code-level walkthrough) with the
higher-level discussion the brief asks for.

---

## 1. What was built

**BuyWise** is an AI shopping **adviser** for the Malaysian market. It finds
the best place to buy something across six marketplaces — Shopee, Lazada,
Taobao, Zalora, Lelong and TikTok Shop — by weighing delivered price, seller
reliability, warranty and 90 days of price history, the way a careful shopper
would.

It is built around **gift shopping**, because that is the query people
actually bring: "a present for my grandmother", "something for my girlfriend
who likes animals". The catalog is tagged for who each item suits, and the
shortlist keeps one list per person you're buying for.

It is the "financial analyst / travel planner / SQL agent" pattern from the
brief, applied to e-commerce: an LLM that doesn't just answer from memory, but
**acts** in an external environment it can both read and write to. That data
is simulated and every tool result says so, so the agent cannot pass demo
prices off as live ones.

| | |
|---|---|
| **Reasoning engine** | Claude via the official Anthropic SDK (`claude-haiku-4-5` by default, configurable) |
| **Agent loop** | Hand-rolled, ~100 lines — `core/agent.py` |
| **Interface** | Streamlit, three pages — `app.py`, `ui/` |
| **Environment** | 286 listings / 60 products / 121 storefronts / 15 categories, committed as JSON; plus SQLite for the state the agent writes |
| **Tools** | 14 Python functions — 7 read, 5 write, 1 calculator, 1 for the model's own verdict |
| **Tests** | 222 (1 skipped), no API key required |
| **Processes** | One |

**BuyWise recommends; it never buys.** There is no checkout, no order and no
payment anywhere in the system. That is a deliberate scope decision rather
than a missing feature, and §5.1 explains why it makes the demo *more* honest
rather than less complete.

---

## 2. Investigation: what makes a system "agentic"

### 2.1 Agent vs. chatbot

A plain chatbot is a single input → output mapping:

```
user message → LLM → text answer
```

An **agentic** system inserts a loop between the model and the outside world:

```
user message → LLM decides what to do → LLM calls a tool → environment runs it
             → result fed back to the LLM → LLM decides again → … → final answer
```

The defining difference is not that the model is "smarter". It is that the
model is put in a position to **act**, **observe the result of its own
action**, and **decide again**, rather than being asked for one answer in one
shot.

You can see it directly in BuyWise: the price-history call for
`taobao-animal-plushie` is only possible *because* the earlier
`browse_products` call returned that id. No developer wrote that sequence.

### 2.2 Core components of an agentic AI system

| Component | Role | In BuyWise |
|---|---|---|
| **LLM (reasoning engine)** | Reads the goal and current state, decides the next action | Claude, model set via `.env` |
| **Tools / actions** | The concrete things the agent can do to query or affect the environment | 14. **Read**: `browse_products`, `get_product`, `get_price_history`, `get_seller_info`, `compare_products`, `view_cart`, `list_price_alerts`, `calculate_total_cost`. **Write**: `add_to_cart`, `set_cart_recipient`, `remove_from_cart`, `set_price_alert`, `remove_price_alert`. **Verdict**: `rank_products` |
| **Environment** | The external system the agent perceives and acts on | The BuyWise marketplace: a committed JSON catalog for reads, SQLite for the state it writes |
| **Actions with consequences** | Can it change the world, or only observe it? | Yes — the shortlist and the alerts are written to SQLite and outlive the request. All of them are reversible in one click, which is precisely the scope boundary that makes a confirmation dialog unnecessary |
| **Standing instructions** | Can it leave something running after the conversation ends? | Yes — a price alert outlives the turn that created it. The catalog file is re-read whenever it changes, the UI polls every four seconds, and a crossing is recorded once and survives the price rebounding. Change a price in the data and the user is told, on whatever page they're on |
| **Orchestration loop** | Run the model, execute the tool it asked for, feed the result back, repeat | `run_agent_stream()` in `core/agent.py` |
| **Memory / state** | What carries forward between steps | Two layers. **Within a turn**: the growing `messages` list — each tool result becomes context for the next decision. **Across turns**: the UI replays prior turns as `history`, so "the second one" and "she likes animals" still mean something three messages later. There is no long-term memory across sessions |
| **Termination** | How it knows to stop acting and answer | A response with no tool call, or the hard cap `MAX_ITERATIONS = 12` so it cannot loop forever |
| **Goal / system prompt** | What "good" looks like | `SYSTEM_PROMPT` — a seven-step procedure, the trade-offs to weigh, and when to reach for each tool |

### 2.3 Key characteristics, and where each one lives

**Autonomy.** The model, not the developer, decides which tool to call and
with what arguments. Ask for "something for my grandparents and something for
my parents, RM200 each" and it runs two searches with different `recipient`
filters, without being told there should be two.

**Perception.** Every tool returns structured data the model reads and reacts
to: an empty search result carries the list of categories, platforms and
recipients that *do* exist, so the model can retry with a filter that works
instead of guessing.

**Reasoning that isn't a tool.** Narrowing twelve search results to three
plausible candidates is judgement, not retrieval. There is deliberately no
tool for it — that step is the model thinking, and adding a `pick_best` tool
would just be moving the reasoning into a function nobody wrote.

**Action with consequences.** `add_to_cart` writes to SQLite. It validates the
id and the stock level first, because the model routinely invents
plausible-looking ids and an unchecked write would store one, failing much
later when something tried to price it.

**Judgement returned as structured data.** `rank_products` is the unusual one:
it is a tool the model calls to hand its *verdict* back, rather than to fetch
anything. Stars, a one-line reason, pros and cons per listing. The API
validates the shape, the backend validates every id against the catalog, and
the UI renders that payload — so the stars on screen and the model's actual
judgement cannot drift apart. The alternative was parsing stars out of English.

**Recovery.** Tool failures return to the model as `tool_result` data, not as
exceptions. It reads the error and corrects itself on the next iteration
instead of the request dying.

**Bounded autonomy.** `MAX_ITERATIONS = 12`, a capped comparison size, a
clamped star range, and a toolset that contains nothing that spends money.

---

## 3. Implementation flow — and the thinking behind it

### 3.1 The flow the agent runs

```
intake → search → narrow → enrich → compare → recommend → refine
```

1. **Intake** — adapt to what you were given. If the request is specific
   enough to search on, search *immediately*; only if it is too vague to act
   on, ask **one** targeted follow-up. Agents love to open with a
   questionnaire; this one gets to work.
2. **Search** — `browse_products`, with the whole description in `query` and
   the filters used properly. `max_price` and `category` narrow; `recipient`
   only reorders — see §3.4.
3. **Narrow** — 3–5 plausible candidates, preferring genuinely different
   options over three variants of one product. Model judgement, no tool.
4. **Enrich** — `get_price_history` on the top candidates, always. The
   summary gives the 90-day average, how far today sits from it, the cheapest
   it has been and the 14-day trend. `get_seller_info` says whether the shop
   can be trusted.
5. **Compare** — `compare_products` puts the close ones side by side on one
   aligned table, rather than the model stitching together six lookups.
6. **Recommend** — 2–4 options, each with a reason tied to a number that was
   actually retrieved: *"RM86.42 delivered, 3% below its 90-day average"*,
   *"4.9★ over 18,700 reviews, official store, 14-day returns"*. Then the one
   it would pick, and why.
7. **Refine** — "cheaper", "not that style", "something for my dad instead"
   are adjustments to everything said so far, not new conversations.

### 3.2 Decisions worth defending

**Why the system prompt is a procedure, not a personality.** An earlier
version described the agent's tone and left the sequencing to the model. It
searched and answered, and every "reason" it gave was a restatement of the
listing. Adding *"always call `get_price_history` on your top candidates
before recommending them — a recommendation without price context is just a
search result"* changed the output completely, because it made evidence a
precondition of a verdict rather than an option.

**Why the database survived the move to a read-only catalog.** SQLite was
originally there to hold a cart and orders. The orders are gone, so the fair
question is what it's still for — and the answer is that it holds the two
things the catalog cannot: what you have decided to track, and **what the
price was when you decided**. "This dropped RM211 since you shortlisted it" is
not a fact about the marketplace; the marketplace only knows today. It is a
fact about the marketplace *and* a remembered number, and the remembered
number has to outlive the process. Two tables, `cart_items` and
`price_alerts`, each carrying a baseline price alongside the thing it refers
to.

**Why the price history is 90 daily points and not a flat line.** Every
"good deal" claim the agent makes is measured against this series. If prices
never moved, "13% below its 90-day average" could never be true and every
insight would be invented. So the generator walks each listing backwards 90
days with small daily fluctuation plus one or two 15–25% sale dips of 3–5
days, ending on exactly today's price. The result is data that supports real
claims — and the tests assert that the series ends on the listing's actual
price, because if it doesn't, the agent is reasoning about a price nobody can
pay.

**Why the storefront comparison is computed rather than asked for.** Each
recommendation shows every shop carrying that product and a one-line verdict
on the pick. That line could have come from the model — it already has all the
facts. Deriving it instead costs no tokens, cannot be wrong, and can be shown
on every card without a second round trip. The rule the split follows
throughout: **facts and arithmetic in code, judgement in the model.** "RM274.71
more, but official store with local warranty" is arithmetic. "She'd prefer the
nicer one" is judgement, and stays in the prose above it.

### 3.4 Two places the system deliberately stops deciding

Both came out of the same question — *where does the agent's authority
actually end?* — and both were bugs before they were principles.

**The user outranks the catalog about people.** Every listing carries gift
tags, and they were being used as a hard filter, as the shortlist's default
grouping, and as an `enum` on the tool schema. That is three separate places
where a guess about a stranger overruled the person actually shopping: *"a PS5
for my girlfriend"* returned no PlayStation at all, because the PS5 is tagged
for boyfriends. The tags now do exactly one job — a tie-break worth less than
the weakest field weight, so they can reorder a shelf of otherwise-equal gifts
and can never remove a match — and the system prompt says outright that they
are to be dropped the moment the user is specific. Anything nobody said about
stays in a visible *Unassigned* pile rather than being filed confidently
wrong.

**The recommendation is a default, not a verdict.** The storefront panel
exists to explain that the official store costs RM274.71 more for a warranty.
Explaining that and then refusing to let someone take the other side of it
would make the explanation decorative — so under the table is a picker,
preselected to BuyWise's choice, and the card and both action buttons follow
it. Overriding is reported in arithmetic (*"RM274.71 less than BuyWise's pick,
with no warranty (overseas import)"*) rather than argued with. The same picker
sits on every shortlist row, because that is where people go back and think
again.

This is the same line as everywhere else in the system: **the agent supplies
judgement and the facts behind it; it does not supply the decision.**

**Why the shortlist is grouped by person.** People arrive shopping for several
people at once. In one flat tray, "which of these should I get?" has no
answer — a perfume and a massage gun aren't alternatives unless they're for
the same person. Grouping is what makes the ranking a question with a real
answer. The recipient is supplied by the agent (which heard "for my
girlfriend"), is left visibly *Unassigned* when nobody said, and is always
editable — to any name at all. See §3.4 for why the catalog's own gift tags
get no vote here.

**Why the ranking is an agent run rather than a scoring formula.** A weighted
sum of columns would be shorter and would look similar on screen. It would
also be a lie about what happened: the interesting reasoning is *"this one is
RM17 more but it's the official store with local warranty, and RM17 is worth
it here"*, which is a judgement about a trade-off, not an arithmetic result.
Making the model gather the facts first (`compare_products`) and hand back a
structured verdict (`rank_products`) keeps the reasoning where it belongs and
still gives the UI something it can render reliably.

**Why one process instead of two.** The first version had a FastAPI backend
and a Streamlit frontend talking over HTTP. Every call went Streamlit →
`requests` → uvicorn → the exact Python function Streamlit could have called
directly → JSON → back. Two images, two lockfiles, a `BACKEND_URL` to
misconfigure, and a permanent "can't reach the backend" failure mode, for one
client on one machine. The *seam* was worth keeping — a single named place
listing everything the interface may do — so that stayed, as
`core/services.py`. Only the socket went away, and a test enforces that it
stays gone.

**Why there is no confirmation dialog.** There was one, when the agent could
place orders. Once BuyWise became recommendation-only, every write it makes is
a note the user can undo in one click, and a modal in front of "save this to
compare later" is friction pretending to be safety. The real safety property
is in the toolset: there is nothing in it that spends money.

---

## 4. Test strategy — how quality is assured

`uv run pytest` → **221 passed, 1 skipped**, in under a second, with no API key. The
Anthropic client is faked, so the loop is exercised without spending anything.

The suite is organised around the ways this kind of system actually goes
wrong, not around code coverage.

### 4.1 The loop itself — `test_agent_loop.py`

The loop is what makes this an agent rather than a chatbot, so it is tested
independently of the tools. A `FakeMessages` class returns a scripted sequence
of responses, and the tests assert the loop reacted correctly at each step:

- a `tool_use` response actually runs the right Python function and feeds the
  result back;
- a tool that raises becomes a `tool_result` the model can read, not an
  exception that kills the request;
- the **trailing** run of text blocks is taken as the answer, not the first —
  a model that narrates before acting was returning its preamble and
  discarding its answer, which looked like a broken agent rather than a
  parsing bug;
- prior turns are replayed as history, blank turns dropped, and consecutive
  same-role turns merged (the Messages API requires alternating roles);
- a turn with neither text nor a tool call is retried, and the loop gives up
  after `MAX_ITERATIONS`;
- a missing API key fails *before* any network call.

There are also invariants on the toolset itself: every declared tool has a
handler, no `web_search`/`web_fetch`, nothing named `place_order`/`checkout`,
and `add_to_cart` accepts an optional `recipient`. One more, added after a
real bug: **no tool may declare `recipient` as an `enum`**. Told the lists
were girlfriend/friends/parents/grandparents, the model had nowhere to put
"for my dad" and filed it under whichever of the four it liked best.

### 4.2 The data — `test_catalog.py`, `test_history.py`

The catalog is a committed fixture, so these are property tests over the real
file: ids unique, prices positive, delivered cost equal to price plus
shipping, every listing's seller present in the sellers table, every gift tag
inside the closed set of eight, no product in a category it shouldn't be in,
and every recipient shoppable across a spread of prices rather than at one
point. A separate class asserts the tag *ranks and never filters*: a
`recipient` may reorder results but the set of ids that comes back must be
identical with it and without.

`test_history.py` covers the arithmetic behind every deal claim the agent
makes — the 90-day average, the lowest seen, the 14-day trend, and that the
series ends on the price the listing actually costs. **If this is wrong the
agent does not fail; it says something confident and false**, which is worse
than an error, so it is checked directly rather than trusted.

### 4.3 The write path — `test_shopping.py`

The recurring theme is **input the model plausibly generates but that must not
be trusted**: invented product ids, quantities beyond stock, out-of-stock
listings, an alert whose target is already met. Each returns a structured
error the model can read and recover from — not silent corruption, and not an
exception that kills the loop.

Then the recipient grouping: the user's word wins over the catalog's tag —
a PS5 tagged for boyfriends goes on the girlfriend's list if that is what was
asked for; nobody said means nobody is guessed, so it goes to *Unassigned*
rather than being filed under someone the user never mentioned; any name at
all is a valid list; *Unassigned* sorts last because it is the pile you still
have to deal with, not a person. And `switch_store` moves a row to a different
shop for the same product while keeping its quantity and whose list it's on,
refuses a different product outright, and re-baselines the remembered price so
the shortlist cannot report a drop that never happened.

And the alerts, which are tested through the seam a real price feed would come
through: swap in a catalog that returns a lower price and assert the crossing
is detected, stamped **once**, and survives the price rebounding. A separate
test asserts the shipped behaviour honestly — on a static catalog, a watch
just waits — and that nothing has quietly reintroduced a price simulator.

### 4.4 The comparison — `test_compare.py`

`compare_products` refuses a set of one (a table with one column is not a
comparison), caps the set at six, dedupes ids, and reports unknown ones.
`rank_products` clamps out-of-range stars rather than failing the whole
ranking, drops ids that aren't in the catalog, sorts best-first, and returns
the verdict to the model as well as the UI so its closing summary agrees with
the cards on screen.

### 4.5 The feed — `test_live_prices.py`

The one chain that spans everything: **edit the file → the app sees the new
price → the alert fires → the shortlist reports the drop.** Tested against a
real file on disk rather than a mock, because the failure mode it exists to
catch is a caching one, and a mock would cache differently.

It has already earned its place. `price_history` was decorated with
`lru_cache`, and its body called the function that reloads the catalog and
drops those caches — but `lru_cache` returns a hit *before* the body runs, so
the clearing never happened and the price history silently kept pre-edit
numbers. Every other test passed, because they each start a fresh process
where the cache is empty.

### 4.6 The architecture — `test_services.py`

Two structural tests, because this is the kind of thing that regresses by
accident rather than by decision:

- no source file may import `requests`, `httpx`, `fastapi` or `uvicorn` —
  BuyWise is one process, and the way that stops being true is one module
  reaching for HTTP "just for this bit";
- nothing under `ui/` may import from `core` except `core.services` —
  reaching past the seam is how an interface ends up owning half the business
  rules.

Both walk the AST rather than grepping, so a comment mentioning FastAPI
doesn't fail the build and a cleverly-formatted import doesn't pass it.

### 4.7 What is deliberately *not* unit-tested

Streamlit layout. Rendering is checked by running the app; asserting on
generated HTML tests the assertion, not the interface. The one piece of UI
logic with real behaviour — working out which listings an answer is
recommending, and who a turn was about — is pure functions in `ui/picks.py`
and `ui/views/chat.py`, and both are tested.

Live model output is also not asserted. What the model *says* is not
deterministic; what the loop *does* with what it says is, and that is what the
tests pin down.

---

## 5. Known limitations, stated honestly

### 5.1 It cannot buy anything

By design. No real marketplace lets a third party place an order on your
behalf, so a checkout here could only ever have been a row written into a
local SQLite table, dressed up as a purchase. BuyWise does everything up to
the decision instead, and every one of those actions is real.

This is a narrower claim than "AI agent that shops for you", and a true one.

### 5.2 The marketplace is simulated

286 listings generated from a fixed seed, not a live scrape. This is the
standard approach for agent work — τ-bench, WebArena and AppWorld all use
simulated retail/airline/OS backends — for the same reasons: reproducibility,
no credentials, and the freedom to let the agent take write actions.

Every tool result carries an `environment` label saying so, and the system
prompt tells the model to answer straight if asked whether the data is live.
The label travels *with the payload* because that is much harder for a model
to ignore than a rule stated once in the prompt.

### 5.3 The price feed is a file

Prices change when `core/catalog/products.json` changes — the file is re-read
whenever it is modified on disk, and the UI polls for that every four seconds.
Edit a price and the running app notices, fires any alert whose target is now
met, and reports how far each tracked listing has moved since you saved it.

This is a real detection path, not a simulation: an earlier version had a
market that moved prices on a tick, driven by a button, and it made alerts
read as *fake* rather than as *early*, because prices only ever changed when
you pressed the thing that changed them.

The limitation that remains is upstream, not here: what writes to that file is
a person with an editor, rather than a marketplace API. Everything downstream
of it — reload, comparison against the remembered price, firing, notifying —
is what a production deployment would run unchanged.

### 5.4 No long-term memory

The agent remembers the conversation. It does not remember you between
sessions — no learned preferences, no "last time you bought Sony".

### 5.5 Single-turn tool concurrency

Tool calls within one model response are executed sequentially. For this
workload (a handful of local function calls) it makes no practical difference,
but a real deployment against network-bound tools would want them in parallel.

### 5.6 No authentication

One shortlist, one set of alerts, one SQLite file. Multi-user would need
identity and per-user scoping throughout the store layer.

---

## 6. Running it

```bash
echo 'ANTHROPIC_API_KEY=sk-ant-...' > .env
uv run streamlit run app.py          # → http://localhost:8501
```

Or `docker compose up`. The tests need no key and no server:

```bash
uv run pytest
```

Three pages: **Shop** (chat with the agent, with its thought process visible
on every answer), **Shortlist** (one list per person, and the star ranking),
**Alerts** (the prices you're waiting for).
