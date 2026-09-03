<h1 align="center">🛒 BuyWise</h1>

<p align="center">
  <b>Your AI shopping adviser for Malaysia.</b><br>
  Tell it who you're buying for and what you can spend.<br>
  It compares Shopee, Lazada, Taobao and more — then tells you what to get, and why.
</p>

---

## The problem

You're buying a gift. You open Shopee. Then Lazada. Then Taobao. The same
product is on all three at different prices, and you still don't know:

- Is RM86 actually a good price, or was it RM69 last week?
- Is the cheap one a real seller, or a grey import with no warranty?
- Is "free shipping" free, or is it RM45 hidden at checkout?

Twenty tabs later you buy something and hope. **BuyWise does that comparison
for you in about thirty seconds.**

## What it does

Just talk to it:

> *"A gift for my girlfriend — she likes animals, under RM150."*

```
🔎  Searching 286 listings across 6 platforms…
📈  Checking 90 days of price history…
🛡️  Checking who's selling…
```

> **1. Miniso Large Animal Plushie — Taobao, RM69.45.**
> Cheapest option, and 3% below its 90-day average.
> ⚠️ Overseas import, no warranty.
>
> **2. Same plushie on Shopee — RM86.42.**
> RM17 more, but the official Miniso store (4.9★, 18,700+ reviews),
> local delivery, 14-day returns.
>
> **My pick:** the Shopee one. Still affordable, official store, safest bet.

Both are saved to your girlfriend's shortlist, ready to compare.

## Why people like it

**🎁 One list per person.** Shopping for your girlfriend, your parents and a
colleague at once? Three separate lists, so "which should I get?" actually has
an answer. Any name works — Mum, Ali, Secret Santa.

**💰 It knows what things *used* to cost.** Every listing carries 90 days of
price history, so "cheap" is a fact, not a feeling. *"8% below its 90-day
average"* — checked, not guessed.

**🏪 It finds the same thing cheaper elsewhere.** The same product sits in five
or six shops. BuyWise picks one, tells you why, and **lets you overrule it** —
pick any shop and everything follows your choice.

**🔔 It waits for the price you want.** Set a target, forget about it. When the
price hits it, BuyWise tells you — and keeps telling you, even if the price
climbs back.

**⭐ It scores your shortlist out of five.** Torn between three options? Tick
them and it compares them properly — delivered cost, seller trust, warranty,
price history — then ranks them with a verdict and pros and cons for each.

**🛡️ It never spends your money.** No checkout, no card, no orders. BuyWise
advises; you buy. Everything it saves is a note you can undo in one click.

## Try it

```bash
echo 'ANTHROPIC_API_KEY=sk-ant-...' > .env
uv run streamlit run app.py
```

Open **http://localhost:8501**. Or with Docker:

```bash
docker compose up
```

Then ask it something like:

- *"Best noise cancelling headphones under RM1500"*
- *"Something for my grandparents and something for my parents, RM200 each"*
- *"Shortlist three good 4K TVs under RM3000 so I can compare them"*

## Under the hood

Powered by **Claude**, which decides for itself what to do next — search, check
prices, check the seller, compare, recommend. Nothing is scripted. Open
**Thought process** on any answer to watch the steps it took.

| | |
|---|---|
| **AI** | Claude (Anthropic) with 14 custom tools |
| **App** | Python · Streamlit · SQLite |
| **Data** | 286 listings · 60 products · 6 platforms · 90 days of prices |
| **Tests** | 222, no API key needed |
| **Deps** | 3. No LangChain, no agent framework — the loop is 85 readable lines |

Curious how the agent actually works? → **[REPORT.md](REPORT.md)**

## A note on the data

The marketplace is realistic sample data, not live scraping — Shopee, Lazada
and Taobao don't allow it, and stale scraped prices quoted as current ones
would be worse than none. Prices, sellers, warranties and 90 days of history
are all modelled on the real thing, and the file is the price feed: edit a
price and a running BuyWise notices within seconds.

The same applies to buying. **No marketplace lets a third party place an order
for you**, so a checkout button here could only ever have been theatre.
BuyWise does everything up to the decision — and every bit of that is real.
