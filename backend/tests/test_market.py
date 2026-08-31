"""Tests for the live-price layer (``catalog/market.py``).

The catalog file is immutable by design; this module is what lets prices move
anyway, by composing it with a delta table in SQLite. Two things have to hold
for that split to be worth having:

* **The base data stays untouched.** Reset the store and you're back to the
  committed catalog exactly — otherwise the reproducibility the whole test
  suite leans on quietly erodes as soon as the market runs.
* **Everything reads the same number.** If search filters on catalog prices
  while the cart charges live ones, you get a split-brain bug that only
  appears once prices actually start moving — which is to say, in front of a
  user rather than in a test.
"""

from __future__ import annotations

import random

from catalog import loader, market
from store import db


def _a_product() -> dict:
    return next(p for p in loader.all_products() if p["in_stock"] and p["shipping"] == 0)


class TestOverrides:
    def test_an_untouched_catalog_reads_exactly_as_committed(self):
        assert market.all_products() == loader.all_products()

    def test_an_override_changes_price_and_delivered_cost_together(self):
        product = _a_product()
        db.set_price_override(product["id"], 12.34)

        live = market.get_product(product["id"])
        assert live["price"] == 12.34
        assert live["total_cost"] == round(12.34 + product["shipping"], 2)

    def test_a_moved_listing_remembers_where_it_started(self):
        """The UI shows "was RM1,301" next to the new price, and the agent
        needs the same context to say whether now is a good time to buy."""
        product = _a_product()
        db.set_price_override(product["id"], product["price"] / 2)

        live = market.get_product(product["id"])
        assert live["catalog_price"] == product["price"]
        assert live["price_moved"] < 0

    def test_reset_restores_the_committed_catalog(self):
        product = _a_product()
        db.set_price_override(product["id"], 1.0)
        db.reset()
        assert market.get_product(product["id"])["price"] == product["price"]

    def test_unknown_id_is_still_none(self):
        assert market.get_product("no-such-listing") is None


class TestLivePricesReachEveryRead:
    def test_search_ranks_and_filters_on_the_live_price(self):
        """A listing that just went on sale has to sort — and pass a budget —
        as what it costs now, not what the file says."""
        product = _a_product()
        budget = round(product["total_cost"] / 2, 2)
        assert product["id"] not in {
            p["id"] for p in market.search(product["name"], max_price=budget)
        }

        db.set_price_override(product["id"], budget - product["shipping"] - 1)
        within = market.search(product["name"], max_price=budget)
        assert product["id"] in {p["id"] for p in within}
        assert within[0]["id"] == product["id"], "cheapest of its group now"

    def test_price_history_gains_a_point_when_the_price_moves(self):
        product = _a_product()
        before = market.price_history(product["id"])
        db.set_price_override(product["id"], product["price"] * 0.5)
        after = market.price_history(product["id"])

        assert len(after) == len(before) + 1
        assert after[-1]["date"] == "now"
        assert after[-1]["price"] == round(product["price"] * 0.5, 2)

    def test_price_history_is_unchanged_when_nothing_moved(self):
        product = _a_product()
        assert market.price_history(product["id"]) == loader.price_history(product["id"])


class TestTick:
    def test_a_tick_moves_prices_and_advances_the_clock(self):
        assert db.market_ticks() == 0
        result = market.tick()
        assert result["tick"] == 1
        assert result["listings_changed"] > 0
        assert db.market_ticks() == 1

    def test_the_same_tick_number_always_produces_the_same_prices(self):
        """Seeded from the tick counter, so a demo can be replayed and a
        failure can be reproduced."""
        market.tick()
        first = db.price_overrides()

        db.reset()
        market.tick()
        assert db.price_overrides() == first

    def test_prices_stay_inside_a_believable_band(self):
        """An unbounded random walk eventually prices headphones at RM12, and
        the whole catalog reads as broken."""
        for _ in range(40):
            market.tick()

        base = {p["id"]: p["price"] for p in loader.all_products()}
        for product in market.all_products():
            ratio = product["price"] / base[product["id"]]
            assert 0.6 <= ratio <= 1.2, f"{product['id']} drifted to {ratio:.2f}×"

    def test_movement_is_two_sided(self):
        """Prices that only ever fall would make every alert fire eventually,
        which is a countdown, not a market."""
        rises = falls = 0
        for _ in range(12):
            before = db.price_overrides()
            market.tick()
            after = db.price_overrides()
            for pid, price in after.items():
                if pid in before:
                    rises += price > before[pid]
                    falls += price < before[pid]
        assert rises > 0 and falls > 0

    def test_an_explicit_rng_makes_a_tick_fully_controllable(self):
        product = _a_product()
        market.tick(random.Random(1))
        first = market.get_product(product["id"])["price"]

        db.reset()
        market.tick(random.Random(1))
        assert market.get_product(product["id"])["price"] == first
