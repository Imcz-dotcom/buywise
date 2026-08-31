"""Tests for the recommendation matcher (``lib/picks.py``).

This is the only piece of the frontend with real logic in it — everything
else is layout, or a thin call to the backend. It's also the piece that fails
*quietly*: a bad match doesn't raise, it just puts an Add-to-cart button next
to the wrong headphones, and you don't notice until you've bought them.

The cases below are the ones that actually decide whether it's useful: the
same product at two prices (does it pick the one the answer quoted?), a
comparison of two products (does it offer both?), and a clarifying question
(does it correctly offer nothing?).
"""

from __future__ import annotations

import pytest

from lib import picks


def listing(id_, name, seller, total, price=None):
    return {
        "id": id_,
        "name": name,
        "seller": seller,
        "price": price if price is not None else total,
        "total_cost": total,
        "in_stock": True,
    }


@pytest.fixture
def seen():
    """One turn's worth of listings — including the same product twice, which
    is the case the whole module exists to disambiguate."""
    rows = [
        listing("shopee-xm5-reseller", "Sony WH-1000XM5 Wireless Noise Cancelling "
                "Headphones", "Urban Republic", 1337.35),
        listing("shopee-xm5", "Sony WH-1000XM5 Wireless Noise Cancelling Headphones",
                "Sony Official Store", 1421.00),
        listing("taobao-jbl-770", "JBL Tune 770NC Wireless Over-Ear Headphones",
                "Overseas Value Store", 421.46, price=401.69),
        listing("lazada-band-8", "Xiaomi Smart Band 8 Fitness Tracker Watch",
                "Xiaomi Official LazMall", 149.00),
    ]
    return {row["id"]: row for row in rows}


class TestFromAnswer:
    def test_picks_the_listing_whose_price_was_quoted(self, seen):
        """Two storefronts, same product, different prices. The quoted number
        is the only thing that says which one the agent meant."""
        answer = ("I'd go with Urban Republic's Sony WH-1000XM5 at RM1,337.35 "
                  "delivered — authorized reseller with local warranty.")
        assert [p["id"] for p in picks.from_answer(answer, seen)] == ["shopee-xm5-reseller"]

    def test_offers_both_when_the_answer_compares_two(self, seen):
        answer = ("Two options: the Xiaomi Smart Band 8 at RM149.00 for a light "
                  "tracker, or the JBL Tune 770NC at RM421.46 for headphones.")
        got = {p["id"] for p in picks.from_answer(answer, seen)}
        assert got == {"lazada-band-8", "taobao-jbl-770"}

    def test_offers_nothing_for_a_clarifying_question(self, seen):
        """No recommendation, no button. Guessing here would put a purchase
        one click away from a question the user hasn't answered yet."""
        assert picks.from_answer("Who is this for, and what's your budget?", seen) == []

    def test_never_offers_the_same_product_twice(self, seen):
        """The agent naming a product without a price matches every storefront
        carrying it — three buttons for one decision."""
        answer = "The Sony WH-1000XM5 is the one I'd pick, from Urban Republic."
        got = picks.from_answer(answer, seen)
        assert len({p["name"] for p in got}) == len(got)

    def test_matches_on_the_list_price_too(self, seen):
        """Some answers quote the item price and mention shipping separately."""
        answer = "The JBL Tune 770NC is RM401.69 plus RM19.77 shipping."
        assert [p["id"] for p in picks.from_answer(answer, seen)] == ["taobao-jbl-770"]

    def test_respects_the_limit(self, seen):
        answer = ("Sony WH-1000XM5 at RM1,337.35, JBL Tune 770NC at RM421.46, "
                  "Xiaomi Smart Band 8 at RM149.00.")
        assert len(picks.from_answer(answer, seen, limit=2)) == 2

    def test_empty_inputs_are_safe(self, seen):
        assert picks.from_answer("", seen) == []
        assert picks.from_answer("anything at RM149.00", {}) == []


class TestFallback:
    def test_offers_distinct_products_only(self, seen):
        got = picks.fallback(seen, limit=3)
        assert len({p["name"] for p in got}) == len(got)

    def test_respects_the_limit(self, seen):
        assert len(picks.fallback(seen, limit=2)) == 2

    def test_empty_is_empty(self):
        assert picks.fallback({}) == []
