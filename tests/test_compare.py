"""Tests for the comparison and ranking tools.

These two carry the shortlist feature, and they fail in opposite directions.
``compare_products`` is retrieval, so the risk is a payload that quietly says
different amounts about different listings — the model then "compares" things
it knows unequal amounts about. ``rank_products`` is the model's judgement
coming back in, so the risk is the opposite: whatever it invents, arriving on
screen as though the catalog had confirmed it.
"""

from __future__ import annotations

from core.catalog import loader
from core.tools import compare


def _two_listings() -> list[str]:
    """Two listings of the same product from different storefronts — the case
    the shortlist exists for."""
    products = loader.search("headphones")
    name = products[0]["name"]
    same = [p["id"] for p in products if p["name"] == name][:2]
    assert len(same) == 2
    return same


class TestCompare:
    def test_returns_one_aligned_row_per_listing(self):
        ids = _two_listings()
        result = compare.compare_products(ids)

        assert result["ok"] is True
        assert result["count"] == 2
        assert [row["product_id"] for row in result["listings"]] == ids
        # Same keys for every listing, or the model is comparing unlike things.
        assert len({tuple(sorted(row)) for row in result["listings"]}) == 1

    def test_every_row_carries_trust_and_price_context(self):
        """The two things the decision actually turns on. A comparison without
        them is a price list."""
        result = compare.compare_products(_two_listings())
        for row in result["listings"]:
            assert row["seller_trust"]["years_active"] is not None
            assert row["price_context"]["average_90d"] > 0
            assert "vs_average_pct" in row["price_context"]

    def test_highlights_name_real_listings(self):
        result = compare.compare_products(_two_listings())
        ids = {row["product_id"] for row in result["listings"]}
        highlights = result["highlights"]
        assert highlights["cheapest_delivered"] in ids
        assert highlights["best_reviewed"] in ids
        assert highlights["best_price_vs_own_history"] in ids

    def test_one_listing_is_not_a_comparison(self):
        result = compare.compare_products([_two_listings()[0]])
        assert result["ok"] is False
        assert "at least two" in result["error"]

    def test_duplicates_collapse_rather_than_producing_two_columns(self):
        one = _two_listings()[0]
        assert compare.compare_products([one, one])["ok"] is False

    def test_too_many_is_refused_with_advice(self):
        ids = [p["id"] for p in loader.all_products()[:12]]
        result = compare.compare_products(ids)
        assert result["ok"] is False
        assert "at most" in result["error"]

    def test_invented_ids_are_reported_not_silently_dropped(self):
        """The model invents plausible ids. Comparing what's left while saying
        nothing would present a two-way comparison as a three-way one."""
        ids = _two_listings()
        result = compare.compare_products(ids + ["shopee-not-a-real-listing"])
        assert result["ok"] is True
        assert result["count"] == 2
        assert result["unknown_ids"] == ["shopee-not-a-real-listing"]

    def test_all_invented_ids_fails_loudly(self):
        result = compare.compare_products(["nope-one", "nope-two"])
        assert result["ok"] is False
        assert "browse_products" in result["hint"]

    def test_a_bare_string_is_tolerated(self):
        """Models pass a string where an array is declared often enough that
        crashing on it is a choice."""
        assert compare.compare_products(_two_listings()[0])["ok"] is False


class TestRank:
    def _ranking(self, stars: list[float]) -> dict:
        ids = _two_listings()
        return compare.rank_products(
            [
                {
                    "product_id": pid,
                    "stars": star,
                    "verdict": f"verdict for {pid}",
                    "pros": ["local warranty"],
                    "cons": ["pricier"],
                }
                for pid, star in zip(ids, stars)
            ],
            summary="It comes down to warranty.",
        )

    def test_sorts_best_first(self):
        result = self._ranking([3.0, 4.5])
        assert result["ok"] is True
        assert [e["stars"] for e in result["ranking"]] == [4.5, 3.0]
        assert result["top_pick"] == result["ranking"][0]["product_id"]

    def test_resolves_every_entry_against_the_catalog(self):
        """The stars are the model's; the price and seller printed next to
        them must not be."""
        result = self._ranking([5.0, 2.0])
        for entry in result["ranking"]:
            product = loader.get_product(entry["product_id"])
            assert entry["name"] == product["name"]
            assert entry["seller"] == product["seller"]
            assert entry["total_cost"] == product["total_cost"]

    def test_keeps_the_reasoning(self):
        result = self._ranking([4.0, 3.0])
        assert result["summary"] == "It comes down to warranty."
        assert all(e["verdict"] for e in result["ranking"])
        assert all(e["pros"] and e["cons"] for e in result["ranking"])

    def test_out_of_range_scores_are_clamped_not_rejected(self):
        """A model that says 9 stars means "the best one". Throwing away the
        whole ranking over the scale would discard the judgement we asked for."""
        result = self._ranking([9.0, -4.0])
        assert [e["stars"] for e in result["ranking"]] == [5.0, 1.0]

    def test_scores_are_rounded_to_halves(self):
        result = self._ranking([4.3, 2.8])
        assert [e["stars"] for e in result["ranking"]] == [4.5, 3.0]

    def test_invented_listings_never_reach_the_screen(self):
        real = _two_listings()[0]
        result = compare.rank_products([
            {"product_id": real, "stars": 5, "verdict": "real"},
            {"product_id": "shopee-imaginary-earbuds", "stars": 4, "verdict": "fake"},
        ])
        assert result["count"] == 1
        assert result["unknown_ids"] == ["shopee-imaginary-earbuds"]

    def test_a_ranking_of_nothing_real_is_an_error(self):
        result = compare.rank_products([
            {"product_id": "made-up", "stars": 5, "verdict": "nope"}
        ])
        assert result["ok"] is False

    def test_a_listing_ranked_twice_is_counted_once(self):
        real = _two_listings()[0]
        result = compare.rank_products([
            {"product_id": real, "stars": 5, "verdict": "first"},
            {"product_id": real, "stars": 2, "verdict": "second"},
        ])
        assert result["count"] == 1
        assert result["ranking"][0]["verdict"] == "first"

    def test_results_are_labelled_as_simulated(self):
        assert "simulated" in self._ranking([4.0, 3.0])["environment"].lower()
