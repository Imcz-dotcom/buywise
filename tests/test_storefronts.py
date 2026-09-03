"""The choice between shops — the decision the catalog exists to pose.

The same Sony headphones are carried by five storefronts at RM1,086.95 to
RM1,400.86, and the cheapest is the grey import with no warranty. Search
deliberately thins that down so the agent sees distinct *products* rather than
the same one six times, which means the choice it made between shops never
reaches the screen unless something puts it back.

``services.storefronts`` is that something, and the important property is that
**its verdict is computed, not written by the model**. It sits directly under
the agent's prose, so if it could be wrong it would be a second, unchecked
opinion contradicting the first. These tests are what say it can't be.
"""

from __future__ import annotations

import pytest

from core import services
from core.catalog import loader

# The catalog is committed, so this is a fixed, real example rather than a
# fixture: five shops, a RM313.91 spread, official stores at both ends.
XM5 = "Sony WH-1000XM5 Wireless Noise Cancelling Headphones"


@pytest.fixture
def shops() -> list[dict]:
    return sorted(
        (p for p in loader.all_products() if p["name"] == XM5),
        key=lambda p: p["total_cost"],
    )


class TestSameProductAcrossShops:
    def test_it_finds_every_storefront_carrying_the_product(self, shops):
        found = loader.same_product(shops[0]["id"])
        assert {p["id"] for p in found} == {p["id"] for p in shops}
        assert len(found) > 1, "this product is the whole point of the fixture"

    def test_results_are_cheapest_delivered_first(self, shops):
        costs = [p["total_cost"] for p in loader.same_product(shops[0]["id"])]
        assert costs == sorted(costs)

    def test_an_unknown_id_compares_nothing(self):
        assert loader.same_product("no-such-listing") == []

    def test_official_is_read_from_the_sellers_table(self):
        """Sniffing "official" out of the shop name would hand the badge to a
        storefront called "Officially Cheap Gadgets"."""
        assert loader.is_official("Sony Official Store") is True
        assert loader.is_official("Overseas Value Store") is False
        assert loader.is_official("Nobody At All") is False


class TestTheComparison:
    def test_every_shop_appears_with_the_chosen_one_marked(self, shops):
        chosen = shops[-1]["id"]
        result = services.storefronts(chosen)

        assert result["count"] == len(shops)
        assert [r["chosen"] for r in result["listings"]].count(True) == 1
        assert next(r for r in result["listings"] if r["chosen"])["product_id"] == chosen

    def test_exactly_one_row_is_flagged_cheapest(self, shops):
        result = services.storefronts(shops[-1]["id"])
        cheapest = [r for r in result["listings"] if r["cheapest"]]
        assert len(cheapest) == 1
        assert cheapest[0]["total_cost"] == min(
            r["total_cost"] for r in result["listings"]
        )

    def test_the_premium_is_the_gap_to_the_cheapest(self, shops):
        result = services.storefronts(shops[-1]["id"])
        floor = min(r["total_cost"] for r in result["listings"])
        for row in result["listings"]:
            assert row["premium"] == round(row["total_cost"] - floor, 2)

    def test_spread_is_the_range_across_shops(self, shops):
        result = services.storefronts(shops[0]["id"])
        assert result["spread"] == round(
            shops[-1]["total_cost"] - shops[0]["total_cost"], 2
        )

    def test_an_unknown_id_returns_an_empty_comparison(self):
        result = services.storefronts("no-such-listing")
        assert result["count"] == 0
        assert result["verdict"] == ""


class TestTheSavingsCallout:
    """"So what if I just buy the cheap one?" — answered with the number.

    It's the question people ask immediately after being told to pay more,
    and burying it inside the verdict sentence makes it easy to miss. Stated
    separately, with what you give up.
    """

    def test_a_dearer_pick_says_what_the_cheap_one_would_save(self, shops):
        official = next(p for p in shops if loader.is_official(p["seller"]))
        saving = services.storefronts(official["id"])["saving"]

        assert saving is not None
        assert saving["product_id"] == shops[0]["id"]
        assert saving["amount"] == round(
            official["total_cost"] - shops[0]["total_cost"], 2
        )
        assert saving["warranty"] == shops[0]["warranty"]

    def test_the_cheapest_pick_has_nothing_to_save(self, shops):
        """There is no cheaper option, so offering one would be nonsense."""
        assert services.storefronts(shops[0]["id"])["saving"] is None

    def test_the_range_spans_the_shops(self, shops):
        result = services.storefronts(shops[0]["id"])
        assert result["floor"] == shops[0]["total_cost"]
        assert result["ceiling"] == shops[-1]["total_cost"]
        assert result["floor"] <= result["ceiling"]


class TestTheCollapsedSummary:
    """The label has to be worth reading without opening the panel."""

    def test_it_carries_the_shop_count_and_the_price_range(self, shops):
        from ui import components

        label = components.storefront_summary(services.storefronts(shops[0]["id"]))
        assert str(len(shops)) in label
        assert f"{shops[0]['total_cost']:,.2f}" in label
        assert f"{shops[-1]['total_cost']:,.2f}" in label

    def test_the_savings_line_does_not_say_none_twice(self, shops):
        """"no warranty — None (overseas import)" reads as a stutter. The
        catalog puts the reason in the parenthetical, so keep that and drop
        the word."""
        from ui import components

        official = next(p for p in shops if loader.is_official(p["seller"]))
        html = components.storefront_panel(services.storefronts(official["id"]))
        assert "no warranty (overseas import)" in html
        assert "None (overseas import)" not in html.split("bw-shop-save")[-1]

    def test_a_single_shop_gets_no_panel_at_all(self):
        """A comparison of one is a row, not a comparison — no expander."""
        from ui import components

        assert components.storefront_summary({"count": 1}) == ""
        assert components.storefront_panel({"listings": [{}]}) == ""


class TestTheRecommendationIsADefault:
    """BuyWise picks a shop; the user may take a different one.

    The panel exists to explain that the official store costs RM274.71 more
    for a warranty. Explaining that and then refusing to let someone take the
    other side of it would make the explanation decorative — so the choice is
    handed back, and the only thing the app insists on is that both halves of
    the trade get stated.
    """

    def test_the_recommendation_is_marked_even_when_it_is_not_the_choice(self, shops):
        official = next(p for p in shops if loader.is_official(p["seller"]))
        result = services.storefronts(shops[0]["id"], recommended=official["id"])

        assert result["switched"] is True
        assert result["recommended_id"] == official["id"]
        assert result["chosen"] == shops[0]["id"]
        marked = [r for r in result["listings"] if r["recommended"]]
        assert [r["product_id"] for r in marked] == [official["id"]]

    def test_choosing_the_recommendation_is_not_a_switch(self, shops):
        result = services.storefronts(shops[0]["id"], recommended=shops[0]["id"])
        assert result["switched"] is False
        assert result["switch_note"] == ""

    def test_no_recommendation_means_the_choice_is_the_recommendation(self, shops):
        """The shortlist has no recommendation to compare against — the row
        is simply the shop the user has. It must not read as an override."""
        result = services.storefronts(shops[0]["id"])
        assert result["switched"] is False
        assert result["recommended_id"] == shops[0]["id"]
        assert not any(r["recommended"] for r in result["listings"]), (
            "nothing may claim to be BuyWise's pick when BuyWise wasn't asked"
        )

    def test_an_unknown_recommendation_is_ignored_rather_than_invented(self, shops):
        result = services.storefronts(shops[0]["id"], recommended="no-such-listing")
        assert result["switched"] is False

    def test_a_cheaper_choice_says_how_much_less_and_what_it_costs_you(self, shops):
        official = next(p for p in shops if loader.is_official(p["seller"]))
        note = services.storefronts(
            shops[0]["id"], recommended=official["id"]
        )["switch_note"]

        gap = round(official["total_cost"] - shops[0]["total_cost"], 2)
        assert f"{gap:,.2f}" in note
        assert "less" in note
        assert shops[0]["seller"] in note
        assert official["seller"] in note

    def test_a_dearer_choice_says_how_much_more(self, shops):
        official = next(p for p in shops if loader.is_official(p["seller"]))
        note = services.storefronts(
            official["id"], recommended=shops[0]["id"]
        )["switch_note"]

        gap = round(official["total_cost"] - shops[0]["total_cost"], 2)
        assert f"{gap:,.2f}" in note
        assert "more" in note

    def test_the_note_never_says_none_twice(self, shops):
        """Same stutter as the savings line: the catalog writes "None
        (overseas import)" and the reason is the half worth keeping."""
        official = next(p for p in shops if loader.is_official(p["seller"]))
        grey = next(p for p in shops if p["warranty"].lower().startswith("none"))
        note = services.storefronts(grey["id"], recommended=official["id"])["switch_note"]
        assert "no warranty (" in note
        assert "None" not in note

    def test_the_note_never_invents_a_price(self, shops):
        import re

        official = next(p for p in shops if loader.is_official(p["seller"]))
        costs = {p["total_cost"] for p in shops}
        gaps = {round(abs(a - b), 2) for a in costs for b in costs}
        for product in shops:
            note = services.storefronts(
                product["id"], recommended=official["id"]
            )["switch_note"]
            for figure in re.findall(r"RM([\d,]+\.\d{2})", note):
                assert float(figure.replace(",", "")) in costs | gaps


class TestThePickerLabels:
    """The radio label is plain text, so it has to say in words what the
    panel above says with badges."""

    def test_it_names_the_shop_and_the_delivered_cost(self, shops):
        from ui import components

        row = services.storefronts(shops[0]["id"])["listings"][0]
        label = components.shop_option(row)
        assert row["seller"] in label
        assert f"{row['total_cost']:,.2f}" in label

    def test_the_recommendation_is_labelled_as_one(self, shops):
        from ui import components

        official = next(p for p in shops if loader.is_official(p["seller"]))
        rows = services.storefronts(shops[0]["id"], recommended=official["id"])
        labels = {
            r["product_id"]: components.shop_option(r) for r in rows["listings"]
        }
        assert "BuyWise pick" in labels[official["id"]]
        assert "BuyWise pick" not in labels[shops[0]["id"]]

    def test_the_same_figure_is_not_stated_twice(self, shops):
        """The verdict measures against the cheapest shop and the note against
        BuyWise's. When those are the same listing both lines carry the same
        number, and the panel keeps only the more specific one."""
        from ui import components

        official = next(p for p in shops if loader.is_official(p["seller"]))
        compared = services.storefronts(official["id"], recommended=shops[0]["id"])
        assert compared["recommended_id"] == compared["cheapest"], (
            "this test is only meaningful when the two lines coincide"
        )

        html = components.storefront_panel(compared)
        gap = f"{official['total_cost'] - shops[0]['total_cost']:,.2f}"
        assert html.count(f"RM{gap} more") == 1
        assert components.esc(compared["verdict"]) not in html
        assert components.esc(compared["switch_note"]) in html

    def test_the_verdict_stays_when_it_says_something_else(self, shops):
        """BuyWise picked a middle shop, so "vs the cheapest" and "vs
        BuyWise's" are genuinely different facts and both belong."""
        from ui import components

        middle = shops[len(shops) // 2]
        compared = services.storefronts(shops[-1]["id"], recommended=middle["id"])
        assert compared["recommended_id"] != compared["cheapest"]

        html = components.storefront_panel(compared)
        assert components.esc(compared["verdict"]) in html
        assert components.esc(compared["switch_note"]) in html

    def test_a_dearer_shop_carries_its_premium(self, shops):
        from ui import components

        dearest = services.storefronts(shops[-1]["id"])["listings"][-1]
        assert f"+RM{dearest['premium']:,.2f}" in components.shop_option(dearest)
        assert "cheapest" in components.shop_option(
            services.storefronts(shops[0]["id"])["listings"][0]
        )


class TestTheVerdictIsArithmetic:
    """It renders under the model's answer, so it has to be derivable.

    Each case below asserts the branch says something the catalog actually
    supports — a premium that matches the numbers, a warranty quoted verbatim
    — because a confident line that contradicts the table above it is worse
    than no line at all.
    """

    def test_the_cheapest_listing_is_told_it_is_the_cheapest(self, shops):
        verdict = services.storefronts(shops[0]["id"])["verdict"]
        assert "cheapest" in verdict.lower()

    def test_the_cheapest_is_pointed_at_the_official_alternative(self, shops):
        """"You can have the warranty for RM274 more" is the actual decision,
        and the cheap listing is exactly where someone needs to be told."""
        result = services.storefronts(shops[0]["id"])
        official = next(r for r in result["listings"] if r["official"])
        gap = official["total_cost"] - shops[0]["total_cost"]
        assert f"{gap:,.2f}" in result["verdict"]
        assert "warranty" in result["verdict"].lower()

    def test_a_dearer_pick_states_the_premium_and_the_reason(self, shops):
        official = next(
            p for p in shops if loader.is_official(p["seller"])
        )
        result = services.storefronts(official["id"])
        premium = official["total_cost"] - shops[0]["total_cost"]

        assert f"{premium:,.2f}" in result["verdict"], "the number must be real"
        assert shops[0]["seller"] in result["verdict"], "name who is cheaper"
        assert official["warranty"] in result["verdict"], "quote it verbatim"

    def test_a_sole_storefront_says_so_rather_than_comparing(self):
        lonely = next(
            (p for p in loader.all_products()
             if sum(q["name"] == p["name"] for q in loader.all_products()) == 1),
            None,
        )
        if lonely is None:
            pytest.skip("every product in this catalog is multi-storefront")
        assert "one shop" in services.storefronts(lonely["id"])["verdict"].lower()

    def test_the_verdict_never_invents_a_price(self, shops):
        """Every RM figure in the line has to be a number from the table."""
        import re

        for product in shops:
            result = services.storefronts(product["id"])
            quoted = re.findall(r"RM([\d,]+\.\d{2})", result["verdict"])
            costs = {r["total_cost"] for r in result["listings"]}
            gaps = {round(abs(a - b), 2) for a in costs for b in costs}
            for figure in quoted:
                assert float(figure.replace(",", "")) in costs | gaps, (
                    f"{figure} appears in the verdict but nowhere in the data"
                )
