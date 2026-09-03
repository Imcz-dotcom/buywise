"""The catalog file is the price feed.

BuyWise has no simulated market and no scheduler. What it has is a data file
that gets re-read whenever it changes, and a store that remembers what each
price was when you last saw it. Those two facts together are the whole
"notify me when the price drops" feature, and this file tests the chain end to
end: **edit the file → the app sees the new price → the alert fires → the
shortlist says how much it moved.**

The chain is easy to break in ways nothing else would catch. An `lru_cache`
on the catalog makes edits invisible until restart, and everything still
passes because every other test starts a fresh process. So the reload is
tested directly, by writing to a real file on disk mid-test.
"""

from __future__ import annotations

import json

import pytest

from core import services
from core.catalog import loader
from core.tools import shopping


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    """A tiny writable catalog standing in for products.json.

    Returns a callable that rewrites one listing's price, so a test reads as
    "the marketplace changed" rather than as JSON plumbing.
    """
    path = tmp_path / "products.json"

    def write(price: float, *, total_cost: float | None = None) -> None:
        """``total_cost`` defaults to matching ``price``; pass it explicitly to
        simulate a hand edit that only touched one of the two fields."""
        path.write_text(json.dumps({
            "_meta": {"history_days": 3, "recipients": ["girlfriend"]},
            "products": [{
                "id": "shop-widget", "name": "Test Widget", "brand": "Acme",
                "category": "Gifts", "platform": "shopee", "seller": "Acme Store",
                "price": price, "shipping": 0.0,
                "total_cost": price if total_cost is None else total_cost,
                "in_stock": True, "stock_qty": 10, "seller_rating": 4.5,
                "reviews": 100, "warranty": "1 year", "tags": ["widget"],
                "recipients": ["girlfriend"], "url": "https://example.test/w",
            }],
            "sellers": {"Acme Store": {"official_store": True, "verified": True}},
            "price_history": {
                "shop-widget": {"start_date": "2026-08-29",
                                "prices": [price, price, price]},
            },
        }))

    write(100.0)
    monkeypatch.setattr(loader, "_DATA_FILE", path)
    loader._cache["stamp"] = None  # force the next read to parse the new file
    yield write
    loader._cache["stamp"] = None  # and don't leak it into the next test


class TestTheCatalogIsRereadWhenItChanges:
    def test_a_price_edit_is_picked_up_without_a_restart(self, catalog):
        assert loader.get_product("shop-widget")["price"] == 100.0

        catalog(80.0)
        assert loader.get_product("shop-widget")["price"] == 80.0, (
            "an lru_cache on the catalog would make this 100.0 — and every "
            "other test would still pass, because they each start fresh"
        )

    def test_an_unchanged_file_is_not_reparsed(self, catalog):
        loader.all_products()
        assert loader.reload() is False

    def test_the_stamp_changes_when_the_file_does(self, catalog):
        before = loader.catalog_stamp()
        catalog(80.0)
        assert loader.catalog_stamp() != before, (
            "the UI polls this to decide whether to look closer"
        )

    def test_derived_caches_are_dropped_too(self, catalog):
        """A stale token index or price series is worse than no cache: it
        disagrees with the prices being shown."""
        assert [p["price"] for p in loader.price_history("shop-widget")] == [100.0] * 3
        catalog(80.0)
        assert [p["price"] for p in loader.price_history("shop-widget")] == [80.0] * 3


class TestEditingOnlyThePriceIsEnough:
    """Delivered cost is derived on load, not trusted from the file.

    ``price`` and ``total_cost`` both live in products.json and must agree.
    Editing a price by hand is the supported way to move this market, and
    nobody should have to remember to update a second, derived field — the
    shortlist recomputes delivered cost anyway, so a stale ``total_cost`` used
    to mean the price visibly moved while the alert watching it stayed blind.
    """

    def test_a_stale_total_cost_in_the_file_is_ignored(self, catalog):
        catalog(80.0, total_cost=100.0)  # only `price` was edited
        assert loader.get_product("shop-widget")["total_cost"] == 80.0

    def test_an_alert_fires_on_a_price_only_edit(self, catalog):
        shopping.set_price_alert("shop-widget", 85.0)
        catalog(80.0, total_cost=100.0)
        assert shopping.list_price_alerts()["triggered_count"] == 1

    def test_shipping_is_still_added(self, catalog):
        """Derived means price + shipping, not price."""
        import json as _json
        data = _json.loads((tmp := loader._DATA_FILE).read_text())
        data["products"][0]["shipping"] = 12.5
        tmp.write_text(_json.dumps(data))
        assert loader.get_product("shop-widget")["total_cost"] == 112.5


class TestAnAlertFiresOnARealPriceChange:
    def test_editing_the_file_meets_the_target(self, catalog):
        assert shopping.set_price_alert("shop-widget", 85.0)["ok"] is True
        assert shopping.list_price_alerts()["triggered_count"] == 0

        catalog(80.0)  # the marketplace moved

        after = shopping.list_price_alerts()
        assert after["triggered_count"] == 1
        assert after["unseen_count"] == 1
        assert after["alerts"][0]["triggered_price"] == 80.0

    def test_an_alert_reports_how_far_the_price_moved(self, catalog):
        """Worth knowing even when the target hasn't been reached: RM100 down
        to RM90 is information, whether or not you asked for RM85."""
        shopping.set_price_alert("shop-widget", 85.0)
        catalog(90.0)

        alert = shopping.list_price_alerts()["alerts"][0]
        assert alert["triggered"] is False
        assert alert["moved"] is True
        assert alert["direction"] == "down"
        assert alert["price_then"] == 100.0
        assert alert["price_change"] == -10.0
        assert alert["price_change_pct"] == -10.0


class TestTheShortlistNoticesToo:
    def test_a_shortlisted_listing_reports_its_drop(self, catalog):
        shopping.add_to_cart("shop-widget", 1, "girlfriend")
        assert shopping.view_cart()["items"][0]["moved"] is False

        catalog(75.5)

        line = shopping.view_cart()["items"][0]
        assert line["moved"] is True
        assert line["price_then"] == 100.0
        assert line["price_change"] == -24.5
        assert line["line_total"] == 75.5

    def test_a_rise_is_reported_as_a_rise(self, catalog):
        shopping.add_to_cart("shop-widget", 1)
        catalog(120.0)

        line = shopping.view_cart()["items"][0]
        assert line["direction"] == "up"
        assert line["price_change"] == 20.0

    def test_rows_saved_before_the_baseline_existed_claim_nothing(self, catalog):
        """Reporting "unchanged" for a row with no remembered price would be a
        claim we can't support."""
        from core import db

        db.add_to_cart("shop-widget", 1, "Girlfriend", None)
        line = shopping.view_cart()["items"][0]
        assert line["moved"] is False
        assert line["price_then"] is None


class TestWhatTheBannerIsTold:
    def test_a_drop_on_a_shortlisted_listing_surfaces(self, catalog):
        shopping.add_to_cart("shop-widget", 1, "girlfriend")
        catalog(70.0)

        changes = services.market_changes()
        assert changes["any"] is True
        assert len(changes["drops"]) == 1
        assert changes["drops"][0]["name"] == "Test Widget"
        assert changes["drops"][0]["price_now"] == 70.0
        assert changes["drops"][0]["where"] == "Girlfriend"

    def test_a_met_target_and_a_drop_are_reported_separately(self, catalog):
        """Different facts. One crossed a line the user picked; the other is
        just cheaper than it was. Collapsing them loses the distinction that
        makes the loud one loud."""
        shopping.set_price_alert("shop-widget", 85.0)
        catalog(80.0)

        changes = services.market_changes()
        assert len(changes["hits"]) == 1
        assert changes["hits"][0]["product_id"] == "shop-widget"
        # Already announced as a hit — not repeated in the quiet list.
        assert [d["product_id"] for d in changes["drops"]] == ["shop-widget"]

    def test_nothing_moving_is_reported_as_nothing(self, catalog):
        shopping.add_to_cart("shop-widget", 1)
        changes = services.market_changes()
        assert changes["any"] is False
        assert changes["drops"] == []
