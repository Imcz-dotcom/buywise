"""Tests for the write tools — the shortlist and price alerts.

These are the tools with side effects, so they get the most scrutiny. The
recurring theme is **input the model plausibly generates but that must not be
trusted**: invented product ids, quantities beyond stock, a recipient nobody
mentioned. A tool that accepts bad input silently corrupts state that
outlives the request; a tool that raises kills the agent loop. Both are
wrong — these return a structured error the model can read and recover from.

Nothing here buys anything, so there is no checkout to test. What there is
instead is the grouping: a shortlist row knows who it is for, and getting
that wrong quietly files someone's birthday present under their mother.
"""

from __future__ import annotations

from core.catalog import loader
from core import db
from core.tools import shopping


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


class TestClearShortlist:
    """BuyWise never buys, so the only way a shortlist empties is on purpose."""

    def test_clearing_empties_the_shortlist(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1)
        assert shopping.view_cart()["item_count"] == 1

        result = shopping.clear_cart()
        assert result["ok"] is True
        assert shopping.view_cart()["empty"] is True

    def test_clearing_an_empty_shortlist_is_not_an_error(self):
        assert shopping.clear_cart()["ok"] is True


class TestNothingBuysAnything:
    """The scope boundary, asserted rather than assumed.

    The whole design rests on BuyWise recommending and stopping. A checkout
    tool reappearing — reintroduced by a merge, or by someone reading "cart"
    literally — would be a silent change in what the product *is*, so it
    fails here instead.
    """

    def test_there_is_no_checkout_tool(self):
        for gone in ("place_order", "checkout", "get_order_status", "list_orders"):
            assert not hasattr(shopping, gone), f"{gone} is back"

    def test_the_database_stores_no_orders(self):
        with db.connect() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        assert not {"orders", "order_items"} & tables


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

    The BuyWise catalog is a fixed snapshot, so in the running app nothing
    fires by itself — an alert records the price you're waiting for. The
    *evaluation* is real, though, and these tests are what say so: swap in a
    catalog that returns a lower price (which is exactly what a live feed
    would look like from ``list_price_alerts``'s point of view) and the
    crossing is detected, stamped once, and survives a rebound.
    """

    def _watch(self, fraction: float = 0.85) -> tuple[dict, float]:
        product = _any_in_stock()
        target = round(product["total_cost"] * fraction, 2)
        assert shopping.set_price_alert(product["id"], target)["ok"] is True
        return product, target

    def _reprice(self, monkeypatch, product: dict, price: float) -> None:
        """Pretend the catalog now says this listing costs ``price``.

        This is the one seam a real price feed would come through: everything
        downstream of ``loader.get_product`` — the shortlist, the alerts, the
        agent's tools — reads the same number.
        """
        moved = {
            **product,
            "price": round(price, 2),
            "total_cost": round(price + product["shipping"], 2),
        }
        real = shopping.loader.get_product
        monkeypatch.setattr(
            shopping.loader,
            "get_product",
            lambda pid: moved if pid == product["id"] else real(pid),
        )

    def test_a_price_drop_fires_the_alert(self, monkeypatch):
        product, target = self._watch()
        self._reprice(monkeypatch, product, target - product["shipping"] - 1)

        alert = shopping.list_price_alerts()["alerts"][0]
        assert alert["triggered"] is True
        assert alert["unseen"] is True
        assert alert["current_total_cost"] < target

    def test_a_fired_alert_stays_fired_after_the_price_rebounds(self, monkeypatch):
        """The whole point of an alert is the moment you weren't watching. If
        it un-fires when the price bounces back, it only ever tells you what
        you could already see."""
        product, target = self._watch()
        self._reprice(monkeypatch, product, target - product["shipping"] - 1)
        fired = shopping.list_price_alerts()["alerts"][0]
        assert fired["triggered"] is True

        self._reprice(monkeypatch, product, product["price"] * 1.1)
        later = shopping.list_price_alerts()["alerts"][0]
        assert later["triggered"] is True, "must stay fired"
        assert later["triggered_price"] == fired["triggered_price"], (
            "the price that mattered is the one that met the target"
        )
        assert later["current_total_cost"] > target

    def test_acknowledging_clears_the_notification_but_not_the_trigger(self, monkeypatch):
        product, target = self._watch()
        self._reprice(monkeypatch, product, target - product["shipping"] - 1)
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

    def test_a_watch_on_a_static_catalog_just_waits(self):
        """The honest behaviour of the shipped app: a target below today's
        price stays 'watching'. It is not allowed to quietly fire, which is
        what a simulated market that only moved when you pressed a button
        made it look like it was doing."""
        self._watch()
        for _ in range(3):
            alerts = shopping.list_price_alerts()
        assert alerts["triggered_count"] == 0
        assert alerts["alerts"][0]["gap_to_target"] > 0

    def test_nothing_in_the_toolset_moves_a_price(self):
        """There is no simulated market any more. If one comes back it has to
        be a deliberate decision, not a leftover."""
        assert not hasattr(shopping, "refresh_market")
        assert not hasattr(db, "set_price_override")


class TestShortlistGroups:
    """Who each shortlisted thing is for.

    Most requests here are gifts, and people shop for several people at once.
    A flat tray makes "which of these should I get?" unanswerable, because a
    perfume and a massage gun aren't alternatives unless they're for the same
    person — so every row carries a recipient and view_cart returns them
    grouped.
    """

    def _tagged(self, *tags: str) -> dict:
        """The first in-stock listing tagged for exactly these people."""
        return next(
            p for p in loader.all_products()
            if p["in_stock"] and set(p.get("recipients") or []) == set(tags)
        )

    def test_an_explicit_recipient_is_used(self):
        product = _any_in_stock()
        result = shopping.add_to_cart(product["id"], 1, "girlfriend")
        assert result["added"]["recipient"] == "Girlfriend"
        assert shopping.view_cart()["items"][0]["recipient"] == "Girlfriend"

    def test_the_users_word_beats_the_catalogs_tag(self):
        """The whole point. A PS5 is tagged for boyfriends, siblings, friends
        and kids; if the user says it's for their girlfriend, it is for their
        girlfriend, and the catalog does not get a vote."""
        ps5 = next(
            p for p in loader.all_products()
            if p["in_stock"] and "PlayStation 5" in p["name"]
        )
        assert "girlfriend" not in ps5["recipients"], "the tags must disagree"

        result = shopping.add_to_cart(ps5["id"], 1, "girlfriend")
        assert result["added"]["recipient"] == "Girlfriend"

    def test_nobody_said_means_nobody_is_guessed(self):
        """A listing tagged for exactly one person is the tempting case: it
        looks like a free answer. It isn't — the tag is the catalog's opinion
        about a stranger, and filing by it puts presents on lists the user
        never mentioned. Visible and unfiled beats confidently wrong.
        """
        product = self._tagged("girlfriend")
        assert shopping.add_to_cart(product["id"], 1)["added"]["recipient"] == db.UNASSIGNED

    def test_an_ambiguous_listing_goes_to_unassigned_too(self):
        product = self._tagged("parents", "grandparents")
        assert shopping.add_to_cart(product["id"], 1)["added"]["recipient"] == db.UNASSIGNED

    def test_a_custom_group_survives_the_round_trip(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1, "Mum")
        assert shopping.view_cart()["groups"][0]["recipient"] == "Mum"

    def test_recipients_are_normalised_so_one_person_is_one_list(self):
        """The agent passes the user's words, the UI passes a dropdown label.
        If those land on different groups the same present appears twice."""
        assert shopping.normalise_recipient("girlfriend") == "Girlfriend"
        assert shopping.normalise_recipient("Girlfriend") == "Girlfriend"
        assert shopping.normalise_recipient("  my  dad ") == "My dad"
        assert shopping.normalise_recipient("  ") == db.UNASSIGNED
        assert shopping.normalise_recipient(None) == db.UNASSIGNED

    def test_any_name_at_all_is_a_valid_list(self):
        """There is no closed set. "Ali", "my dad", "Secret Santa 2026" are
        all people someone shops for, and a group the user cannot name is a
        group they will not use."""
        for name in ("Ali", "my dad", "Secret Santa", "Mak"):
            assert shopping.normalise_recipient(name) != db.UNASSIGNED

    def test_groups_carry_a_count_and_a_total(self):
        first, second = loader.all_products()[0], loader.all_products()[1]
        shopping.add_to_cart(first["id"], 1, "Dad")
        shopping.add_to_cart(second["id"], 1, "Dad")

        group = next(g for g in shopping.view_cart()["groups"] if g["recipient"] == "Dad")
        assert group["count"] == 2
        assert group["total"] == round(
            first["total_cost"] + second["total_cost"], 2
        )
        assert set(group["product_ids"]) == {first["id"], second["id"]}

    def test_unassigned_sorts_last(self):
        """It's the pile you still have to deal with, not a person. Leading
        with it buries the lists that are ready to rank."""
        shopping.add_to_cart(loader.all_products()[0]["id"], 1, db.UNASSIGNED)
        shopping.add_to_cart(loader.all_products()[1]["id"], 1, "Zoe")

        assert [g["recipient"] for g in shopping.view_cart()["groups"]] == [
            "Zoe", db.UNASSIGNED,
        ]

    def test_a_listing_can_be_moved_to_another_list(self):
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1, "Friends")

        assert shopping.set_cart_recipient(product["id"], "parents")["ok"] is True
        assert shopping.view_cart()["items"][0]["recipient"] == "Parents"

    def test_moving_something_not_on_the_shortlist_is_reported(self):
        assert shopping.set_cart_recipient("never-added", "Mum")["ok"] is False

    def test_re_adding_refiles_rather_than_leaving_it_where_it_was(self):
        """"Put this on my dad's list too" has to visibly do something."""
        product = _any_in_stock()
        shopping.add_to_cart(product["id"], 1, "Mum")
        shopping.add_to_cart(product["id"], 1, "Dad")

        cart = shopping.view_cart()
        assert len(cart["items"]) == 1
        assert cart["items"][0]["recipient"] == "Dad"
        assert cart["items"][0]["quantity"] == 2


class TestSwitchingShops:
    """Taking a different storefront for something already shortlisted.

    BuyWise recommends one shop out of five and explains why. That
    explanation is only worth reading if the other four are still reachable —
    otherwise the panel is a justification, not a comparison. This is the
    control that makes it a comparison.
    """

    def _pair(self) -> tuple[dict, dict]:
        """Two in-stock listings of the same product at different shops."""
        for product in loader.all_products():
            others = [
                p for p in loader.same_product(product["id"])
                if p["id"] != product["id"] and p["in_stock"]
            ]
            if product["in_stock"] and others:
                return product, others[-1]
        raise AssertionError("the catalog must carry a multi-shop product")

    def test_the_row_moves_shop_and_keeps_who_it_is_for(self):
        here, there = self._pair()
        quantity = min(2, here["stock_qty"], there["stock_qty"])
        shopping.add_to_cart(here["id"], quantity, "Ali")

        result = shopping.switch_store(here["id"], there["id"])
        assert result["ok"] is True

        items = shopping.view_cart()["items"]
        assert len(items) == 1, "a switch is a move, not a second row"
        assert items[0]["product_id"] == there["id"]
        assert items[0]["recipient"] == "Ali"
        assert items[0]["quantity"] == quantity

    def test_the_remembered_price_follows_the_new_shop(self):
        """Otherwise the shortlist reports "down RM214 since you saved it"
        about a price that never moved — the user changed shops."""
        here, there = self._pair()
        shopping.add_to_cart(here["id"], 1, "Ali")
        shopping.switch_store(here["id"], there["id"])

        line = shopping.view_cart()["items"][0]
        assert line["moved"] is False
        assert line["price_then"] == there["total_cost"]

    def test_switching_to_a_different_product_is_refused(self):
        """That would be a silent replacement, and the row would keep a
        recipient chosen for a completely different present."""
        here, _ = self._pair()
        other = next(
            p for p in loader.all_products() if p["name"] != here["name"]
        )
        shopping.add_to_cart(here["id"], 1)
        assert shopping.switch_store(here["id"], other["id"])["ok"] is False
        assert shopping.view_cart()["items"][0]["product_id"] == here["id"]

    def test_switching_something_not_shortlisted_is_reported(self):
        here, there = self._pair()
        assert shopping.switch_store(here["id"], there["id"])["ok"] is False

    def test_an_out_of_stock_shop_is_refused(self):
        product = next(
            p for p in loader.all_products()
            if p["in_stock"] and any(
                not q["in_stock"] for q in loader.same_product(p["id"])
            )
        )
        gone = next(q for q in loader.same_product(product["id"]) if not q["in_stock"])
        shopping.add_to_cart(product["id"], 1)

        result = shopping.switch_store(product["id"], gone["id"])
        assert result["ok"] is False
        assert "out of stock" in result["error"]

    def test_switching_to_the_same_shop_is_a_no_op(self):
        here, _ = self._pair()
        shopping.add_to_cart(here["id"], 1, "Ali")
        assert shopping.switch_store(here["id"], here["id"])["ok"] is True
        assert shopping.view_cart()["items"][0]["quantity"] == 1

    def test_the_model_cannot_do_this(self):
        """The user read the comparison and clicked. Routing that through an
        LLM turn adds latency and a chance of it landing somewhere else."""
        from core import agent

        assert "switch_store" not in agent._HANDLERS


class TestSimulationLabelling:
    """Every tool result must carry the 'simulated' label, so the model can't
    quietly present demo data as live pricing."""

    def test_write_tools_are_labelled(self):
        product = _any_in_stock()
        for result in [
            shopping.add_to_cart(product["id"], 1),
            shopping.view_cart(),
            shopping.set_price_alert(product["id"], 10),
            shopping.list_price_alerts(),
        ]:
            assert "simulated" in result["environment"].lower()
