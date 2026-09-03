"""The numbers behind "13% below its 90-day average".

Every deal claim BuyWise makes is supposed to come from
``tools.marketplace.get_price_history`` rather than from the model's
impression of a list of numbers. If the summary is wrong the agent doesn't
fail — it says something confident and false, which is worse than an error,
so the arithmetic gets tested directly.

The series itself is generated once by ``build_catalog.py`` and committed, so
these assertions are against fixed data: ninety daily points per listing, a
random walk with a couple of sale dips in it, ending on exactly the price the
listing costs today.
"""

from __future__ import annotations

from core.catalog import loader
from core.tools import marketplace


def _a_product() -> dict:
    return next(p for p in loader.all_products() if p["in_stock"] and p["shipping"] == 0)


class TestPriceHistorySummary:
    def test_summary_is_computed_from_the_series(self):
        product = _a_product()
        result = marketplace.get_price_history(product["id"])
        prices = [p["price"] for p in loader.price_history(product["id"])]
        summary = result["summary"]

        assert summary["current"] == prices[-1]
        assert summary["average_90d"] == round(sum(prices) / len(prices), 2)
        assert summary["lowest_seen"] == min(prices)
        assert summary["highest_seen"] == max(prices)

    def test_the_series_ends_on_what_the_listing_costs_today(self):
        """Otherwise "below its average" is measured against a price nobody
        can actually pay, and the shortlist and the reason disagree."""
        for product in loader.all_products()[:40]:
            points = loader.price_history(product["id"])
            assert points[-1]["price"] == product["price"]

    def test_vs_average_matches_the_assessment(self):
        for product in loader.all_products()[:40]:
            summary = marketplace.get_price_history(product["id"])["summary"]
            delta = summary["vs_average_pct"]
            if delta <= -5:
                assert "below" in summary["assessment"]
            elif delta >= 5:
                assert "above" in summary["assessment"]
            else:
                assert summary["assessment"] == "about average"

    def test_history_is_thinned_but_still_ends_today(self):
        """Ninety near-identical numbers crowd out everything else in the
        model's context; the weekly samples plus today carry the same shape."""
        product = _a_product()
        result = marketplace.get_price_history(product["id"])
        assert result["days_covered"] == 90
        assert 12 <= len(result["history"]) <= 16
        assert result["history"][-1]["price"] == product["price"]

    def test_the_window_the_claims_are_measured_over_is_the_one_advertised(self):
        """The summary key says 90 days. If the catalog ever ships a different
        window, every "90-day average" in the prompt becomes a lie."""
        assert loader.history_days() == 90

    def test_unknown_listing_reports_not_found(self):
        assert marketplace.get_price_history("nope")["found"] is False
