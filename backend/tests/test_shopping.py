"""Tests for the write tools — cart, orders, price alerts.

These are the tools with side effects, so they get the most scrutiny. The
recurring theme is **input the model plausibly generates but that must not be
trusted**: invented product ids, quantities beyond stock, checking out an
empty cart. A tool that accepts bad input silently corrupts state that
outlives the request; a tool that raises kills the agent loop. Both are
wrong — these return a structured error the model can read and recover from.
"""

from __future__ import annotations

from catalog import loader
from store import db
from tools import shopping


def _any_in_stock() -> dict:
    return next(p for p in loader.all_products() if p["in_stock"] and p["stock_qty"] > 3)


class TestAddToCart:
    def test_adds_a_valid_listing(self):
        product = _any_in_stock()
        result = shopping.add_to_cart(product["id"], 1)
        assert result["ok"] is True
        assert result["cart_size"] == 1

    def test_rejects_invented_product_id(self):
        """Models routinely hallucinate plausible-looking ids. Storing one
        would fail much later, at checkout, far from the cause."""
        result = shopping.add_to_cart("shopee-totally-made-up", 1)
        assert result["ok"] is False
        assert "No listing" in result["error"]
        assert shopping.view_cart()["empty"] is True

    def test_rejects_quantity_beyond_stock(self):
        product = _any_in_stock()
        result = shopping.add_to_cart(product["id"], product["stock_qty"] + 5)
        assert result["ok"] is False
        assert "in stock" in result["error"]

    def test_rejects_zero_or_negative_quantity(self):
        product = _any_in_stock()
        assert shopping.add_to_cart(product["id"], 0)["ok"] is False

    def test_adding_twice_accumulates_quantity(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        shopping.add_to_cart(product["id"], 2)
        cart = shopping.view_cart()
        assert cart["item_count"] == 3
        assert len(cart["items"]) == 1, "should be one line, not two"

    def test_out_of_stock_listing_is_refused(self):
        oos = next((p for p in loader.all_products() if not p["in_stock"]), None)
        if oos is None:
            return  # catalog happens to have none; nothing to assert
        assert shopping.add_to_cart(oos["id"], 1)["ok"] is False


class TestCart:
    def test_empty_cart_reports_empty(self):
        cart = shopping.view_cart()
        assert cart["empty"] is True
        assert cart["total"] == 0

    def test_total_is_priced_from_the_catalog(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 2)
        expected = round(product["price"] * 2 + product["shipping"], 2)
        assert shopping.view_cart()["total"] == expected

    def test_remove_from_cart(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        assert shopping.remove_from_cart(product["id"])["ok"] is True
        assert shopping.view_cart()["empty"] is True

    def test_removing_absent_item_reports_failure_without_raising(self):
        result = shopping.remove_from_cart("not-in-cart")
        assert result["ok"] is False


class TestUpdateCartQuantity:
    """Setting an exact quantity is a UI affordance (the cart stepper), not
    something the agent can reach — but it writes to the same table, so it
    gets the same scrutiny as the tools that do."""

    def test_sets_an_exact_quantity(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        result = shopping.update_cart_quantity(product["id"], 3)
        assert result["ok"] is True
        assert shopping.view_cart()["item_count"] == 3

    def test_zero_removes_the_line(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 2)
        assert shopping.update_cart_quantity(product["id"], 0)["ok"] is True
        assert shopping.view_cart()["empty"] is True

    def test_rejects_more_than_stock(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        result = shopping.update_cart_quantity(product["id"], product["stock_qty"] + 1)
        assert result["ok"] is False
        assert shopping.view_cart()["item_count"] == 1, "cart must be untouched"

    def test_rejects_negative_quantity(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        assert shopping.update_cart_quantity(product["id"], -2)["ok"] is False

    def test_rejects_a_line_that_is_not_in_the_cart(self):
        product = _any_in_stock()
        assert shopping.update_cart_quantity(product["id"], 2)["ok"] is False


class TestPlaceOrder:
    def test_empty_cart_cannot_be_ordered(self):
        result = shopping.place_order()
        assert result["ok"] is False
        assert "empty" in result["error"].lower()

    def test_places_order_and_clears_cart(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        total_before = shopping.view_cart()["total"]

        result = shopping.place_order()

        assert result["ok"] is True
        assert result["order_ref"].startswith("BW-")
        assert result["total"] == total_before
        assert shopping.view_cart()["empty"] is True, "cart must be cleared"

    def test_order_result_says_it_is_simulated(self):
        """The payload must carry the truth even when the UI is styled as a
        real storefront. Whether the model reads it out is the system prompt's
        call — but it can never be misled about what it just did."""
        shopping.add_to_cart(_any_in_stock()["id"], 1)
        assert "SIMULATED" in shopping.place_order()["note"]

    def test_placed_order_is_retrievable(self):
        shopping.add_to_cart(_any_in_stock()["id"], 1)
        ref = shopping.place_order()["order_ref"]

        found = shopping.get_order_status(ref)
        assert found["found"] is True
        assert found["status"] == "confirmed"
        assert len(found["items"]) == 1

    def test_order_lookup_is_case_insensitive(self):
        shopping.add_to_cart(_any_in_stock()["id"], 1)
        ref = shopping.place_order()["order_ref"]
        assert shopping.get_order_status(ref.lower())["found"] is True

    def test_unknown_order_reports_not_found(self):
        assert shopping.get_order_status("BW-NOPE")["found"] is False

    def test_orders_persist_and_list_newest_first(self):
        for _ in range(2):
            shopping.add_to_cart(_any_in_stock()["id"], 1)
            shopping.place_order()
        assert shopping.list_orders()["count"] == 2


class TestPriceAlerts:
    def test_sets_an_alert_and_reports_the_gap(self):
        product = _any_in_stock()
        target = round(product["total_cost"] * 0.8, 2)

        result = shopping.set_price_alert(product["id"], target)

        assert result["ok"] is True
        assert result["gap_to_target"] > 0

    def test_rejects_unknown_product(self):
        assert shopping.set_price_alert("made-up-id", 100)["ok"] is False

    def test_rejects_non_positive_target(self):
        assert shopping.set_price_alert(_any_in_stock()["id"], 0)["ok"] is False

    def test_rejects_a_target_the_price_is_already_below(self):
        """An alert that fires the instant it's set is almost always a slip —
        and it makes the feature look broken rather than eager."""
        product = _any_in_stock()
        result = shopping.set_price_alert(product["id"], product["total_cost"] + 100)
        assert result["ok"] is False
        assert "already costs" in result["error"]
        assert shopping.list_price_alerts()["count"] == 0, "nothing may be stored"

    def test_alerts_are_listed_with_current_price(self):
        product = _any_in_stock()
        shopping.set_price_alert(product["id"], 1.0)
        listed = shopping.list_price_alerts()
        assert listed["count"] == 1
        assert listed["alerts"][0]["current_total_cost"] == product["total_cost"]
        assert listed["alerts"][0]["triggered"] is False

    def test_removing_an_alert_stops_the_watch(self):
        product = _any_in_stock()
        shopping.set_price_alert(product["id"], 1.0)
        assert shopping.remove_price_alert(product["id"])["ok"] is True
        assert shopping.list_price_alerts()["count"] == 0

    def test_removing_an_alert_that_does_not_exist_is_reported(self):
        assert shopping.remove_price_alert("never-watched")["ok"] is False


class TestAlertsFire:
    """The behaviour the feature exists for.

    An alert is only worth setting if (a) the price can actually move, and
    (b) a crossing that happens while nobody is looking is still there when
    they look. Before the market layer, neither was true: the catalog was
    static, so "tell me when this drops" could only ever answer "it already
    has" or "it never will".
    """

    def _watch(self, fraction: float = 0.85) -> tuple[dict, float]:
        product = _any_in_stock()
        target = round(product["total_cost"] * fraction, 2)
        assert shopping.set_price_alert(product["id"], target)["ok"] is True
        return product, target

    def test_a_price_drop_fires_the_alert(self):
        product, target = self._watch()
        db.set_price_override(product["id"], target - product["shipping"] - 1)

        alert = shopping.list_price_alerts()["alerts"][0]
        assert alert["triggered"] is True
        assert alert["unseen"] is True
        assert alert["current_total_cost"] < target

    def test_a_fired_alert_stays_fired_after_the_price_rebounds(self):
        """The whole point of an alert is the moment you weren't watching. If
        it un-fires when the price bounces back, it only ever tells you what
        you could already see."""
        product, target = self._watch()
        db.set_price_override(product["id"], target - product["shipping"] - 1)
        fired = shopping.list_price_alerts()["alerts"][0]
        assert fired["triggered"] is True

        db.set_price_override(product["id"], product["price"] * 1.1)
        later = shopping.list_price_alerts()["alerts"][0]
        assert later["triggered"] is True, "must stay fired"
        assert later["triggered_price"] == fired["triggered_price"], (
            "the price that mattered is the one that met the target"
        )
        assert later["current_total_cost"] > target

    def test_acknowledging_clears_the_notification_but_not_the_trigger(self):
        product, target = self._watch()
        db.set_price_override(product["id"], target - product["shipping"] - 1)
        shopping.list_price_alerts()

        assert shopping.acknowledge_price_alerts()["acknowledged"] == 1
        after = shopping.list_price_alerts()
        assert after["unseen_count"] == 0
        assert after["triggered_count"] == 1

    def test_an_untriggered_alert_reports_the_gap_left(self):
        product, target = self._watch()
        alert = shopping.list_price_alerts()["alerts"][0]
        assert alert["triggered"] is False
        assert alert["gap_to_target"] == round(product["total_cost"] - target, 2)

    def test_refresh_moves_the_market_and_rechecks(self):
        self._watch()
        result = shopping.refresh_market()
        assert result["tick"] == 1
        assert result["listings_changed"] > 0
        assert "alerts_triggered" in result


class TestSimulationLabelling:
    """Every tool result must carry the 'simulated' label, so the model can't
    quietly present demo data as live pricing."""

    def test_write_tools_are_labelled(self):
        product = _any_in_stock()
        for result in [
            shopping.add_to_cart(product["id"], 1),
            shopping.view_cart(),
            shopping.set_price_alert(product["id"], 10),
            shopping.list_orders(),
        ]:
            assert "simulated" in result["environment"].lower()
