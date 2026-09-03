"""Tests for the read-only catalog layer.

These run against the committed ``products.json``, which is generated from a
fixed seed and never changes at runtime — so exact-value assertions are safe.
"""

from __future__ import annotations

import json

from core.catalog import loader


class TestSearch:
    def test_finds_by_partial_name(self):
        """The top of the list is what the user asked for. Further down,
        scored matching also surfaces things tagged as related — a gaming
        headset for "headphones" — which is a feature, not a leak, so the
        assertion is about ranking rather than exclusion."""
        results = loader.search("headphones")
        assert results
        assert all("headphone" in p["name"].lower() for p in results[:5])
        for p in results:
            haystack = f"{p['name']} {' '.join(p['tags'])}".lower()
            assert any(w in haystack for w in ("headphone", "headset", "earbud"))

    def test_extra_terms_rank_rather_than_exclude(self):
        """Adding a word makes the thing you named win, not the result set
        shrink. The old behaviour — every term must appear — turned one
        unlucky word into zero results, which is the worst answer an agent
        can get: it can't tell "not stocked" from "phrased it wrong"."""
        results = loader.search("sony headphones")
        assert results
        assert results[0]["brand"] == "Sony"
        assert "headphone" in results[0]["name"].lower()

    def test_unknown_product_returns_empty(self):
        """Scored matching must still be able to say "no"."""
        assert loader.search("flux capacitor 3000") == []

    def test_natural_phrasing_is_not_punished(self):
        """Regression: "a gift for my grandparents" used to return nothing at
        all, because no listing contains the word "my"."""
        results = loader.search("a gift for my grandparents")
        assert results
        assert any(
            "grandparents" in p["recipients"] for p in results[:5]
        ), "the top of the list should be things grandparents would want"

    def test_a_category_query_returns_that_category(self):
        """Regression: asking for a wearable returned plushies. Partly a
        ranking bug, partly that nothing wearable was affordable — both sides
        are asserted here."""
        results = loader.search("wearable")
        assert results
        assert results[0]["category"] == "Wearables"
        assert all(p["category"] == "Wearables" for p in results[:5])

    # Phones and laptops are allowed to be expensive — nobody is surprised
    # that there's no RM200 MacBook. These are the categories someone browses
    # *with a gift budget in mind*, where an empty result set is a dead end.
    GIFT_CATEGORIES = [
        "Audio", "Beauty", "Fashion", "Gaming", "Gifts", "Health", "Hobby",
        "Home", "Jewellery", "Kitchen", "Wearables",
    ]

    def test_every_gift_category_has_an_affordable_entry_point(self):
        """The plushie bug's real cause: the only wearables cost RM1899+, so a
        RM200 budget matched nothing and the agent fell back to whatever was
        cheap. Thin price coverage is a data bug, not a search bug — but it
        reaches the user as a nonsense recommendation either way."""
        for category in self.GIFT_CATEGORIES:
            listings = [p for p in loader.all_products() if p["category"] == category]
            assert listings, f"{category} has no listings at all"
            cheapest = min(p["total_cost"] for p in listings)
            assert cheapest < 350, f"nothing under RM350 in {category}"

    def test_sorted_by_delivered_cost_within_equal_relevance(self):
        for group in ("", "headphones"):
            results = loader.search(group)
            scores_and_totals = [
                (loader.relevance(p, ["headphones"] if group else []), p["total_cost"])
                for p in results
            ]
            # Ranked by score descending, then price ascending — so the list is
            # sorted by (-score, total_cost) as a whole.
            keys = [(-score, total) for score, total in scores_and_totals]
            assert keys == sorted(keys)

    def test_recipient_alone_browses_that_shelf(self):
        """With nothing else to go on, who it's for *is* the query."""
        results = loader.search("", recipient="grandparents")
        assert results
        assert all("grandparents" in p["recipients"] for p in results)

    def test_recipient_and_budget_compose(self):
        results = loader.search("", recipient="girlfriend", max_price=200)
        assert results, "there must be something for her under RM200"
        assert all(p["total_cost"] <= 200 for p in results)


class TestWhoItsForRanksRatherThanFilters:
    """The catalog's gift tags are a prior, not a rule.

    They were a hard filter once, and the bug that produced was not subtle:
    "a PS5 for my girlfriend" returned no PlayStation at all, because the PS5
    is tagged for boyfriends, siblings, friends and kids. The one product the
    user named by name was the one thing the search removed — the catalog
    overruling somebody about their own girlfriend.

    So the tag is worth a couple of points and nothing more: enough to order a
    shelf of otherwise-equal gifts, never enough to delete a match.
    """

    PS5 = "Sony PlayStation 5 Slim Disc Console"

    def test_the_named_product_survives_a_contradicting_recipient(self):
        results = loader.search("playstation 5", recipient="girlfriend")
        assert results, "the PS5 must still be findable"
        assert results[0]["name"] == self.PS5
        assert "girlfriend" not in results[0]["recipients"], (
            "this test is only meaningful while the tags disagree"
        )

    def test_a_recipient_never_removes_a_match(self):
        """Whatever the query returns without a recipient, it returns with
        one. Only the order may change."""
        plain = {p["id"] for p in loader.search("headphones")}
        for who in ("girlfriend", "boyfriend", "colleagues", "Ali"):
            assert {
                p["id"] for p in loader.search("headphones", recipient=who)
            } == plain

    def test_the_tag_breaks_ties_between_equal_matches(self):
        """It has to actually do something, or it is a no-op parameter the
        agent is being told to pass for nothing."""
        neutral = loader.search("gift set")
        boosted = loader.search("gift set", recipient="grandparents")
        assert [p["id"] for p in boosted] != [p["id"] for p in neutral]
        assert "grandparents" in boosted[0]["recipients"]

    def test_an_unknown_recipient_is_harmless(self):
        """Lists are named by users, so 'Ali' and 'my dad' arrive here and
        must simply match no tag rather than blow up or empty the results."""
        assert loader.search("headphones", recipient="Ali")
        assert loader.search("headphones", recipient="my dad")

    def test_the_boost_cannot_outrank_a_real_match(self):
        from core.catalog import loader as ldr

        assert ldr._RECIPIENT_BOOST < min(ldr._FIELD_WEIGHTS.values()), (
            "a gift tag must never beat a name, brand or category hit"
        )

    def test_max_price_filters_on_delivered_cost_not_listed_price(self):
        """A cheap listing with expensive shipping must not slip past a budget
        the user meant as all-in."""
        cap = 1200.0
        results = loader.search("headphones", max_price=cap)
        assert results
        assert all(p["total_cost"] <= cap for p in results)

    def test_platform_filter(self):
        results = loader.search("", platform="taobao")
        assert results
        assert all(p["platform"] == "taobao" for p in results)

    def test_category_filter_is_case_insensitive(self):
        assert loader.search("", category="audio") == loader.search("", category="Audio")


class TestDiversify:
    """A relevance-ranked list is mostly the same product from six shops.
    Thinning it is what makes the top of the list useful."""

    def test_keeps_distinct_products_over_duplicate_listings(self):
        raw = loader.search("gift", recipient="girlfriend")
        thinned = loader.diversify(raw)
        assert len({p["name"] for p in thinned}) > len({p["name"] for p in raw[:12]})

    def test_keeps_the_cheap_and_the_trusted_listing_of_a_product(self):
        """Collapsing to one listing per product would delete the decision the
        agent exists to make."""
        raw = loader.search("Sony WH-1000XM5")
        group = [p for p in loader.diversify(raw) if "WH-1000XM5" in p["name"]]
        assert len(group) == 2
        assert any("official" in p["seller"].lower() for p in group)
        assert group[0]["total_cost"] <= group[1]["total_cost"] or any(
            "official" in p["seller"].lower() for p in group
        )

    def test_preserves_relevance_order(self):
        raw = loader.search("headphones")
        thinned = loader.diversify(raw)
        assert thinned[0]["name"] == raw[0]["name"]

    def test_empty_in_empty_out(self):
        assert loader.diversify([]) == []


class TestCatalogIntegrity:
    """Properties the agent's reasoning depends on."""

    def test_total_cost_equals_price_plus_shipping(self):
        for p in loader.all_products():
            assert abs(p["total_cost"] - (p["price"] + p["shipping"])) < 0.01

    def test_the_file_does_not_store_the_sum_it_could_derive(self):
        """The shipped catalog carries ``price`` and ``shipping``, and stops.

        Storing the sum too would mean two places to keep in step, and moving
        the market here is a hand edit to a price — which would update one of
        them and leave the other lying. Alerts compare against delivered cost,
        so the lie would be the difference between an alert firing and an
        alert staying blind while the number on screen dropped.
        """
        raw = json.loads(loader._DATA_FILE.read_text())
        stored = [p["id"] for p in raw["products"] if "total_cost" in p]
        assert stored == [], f"{len(stored)} listings store a derived total"

    def test_the_loader_supplies_it_anyway(self):
        """Nothing downstream had to learn about the change: every consumer
        still reads ``product["total_cost"]`` and still gets a number."""
        assert all("total_cost" in p for p in loader.all_products())

    def test_listing_ids_are_unique(self):
        ids = [p["id"] for p in loader.all_products()]
        assert len(ids) == len(set(ids))

    def test_every_listing_has_price_history_ending_at_current_price(self):
        for p in loader.all_products():
            points = loader.price_history(p["id"])
            assert points, f"no history for {p['id']}"
            assert points[-1]["price"] == p["price"]

    def test_every_seller_has_a_profile(self):
        for p in loader.all_products():
            assert loader.seller_info(p["seller"]) is not None

    def test_every_listing_is_tagged_for_search_and_for_a_person(self):
        """Untagged products are invisible to the queries people actually
        type — they only surface if you name the product you wanted."""
        known = set(loader.recipients())
        assert known, "_meta must publish the recipient vocabulary"
        for p in loader.all_products():
            assert p["tags"], f"{p['id']} has no tags"
            assert p["recipients"], f"{p['id']} suits nobody"
            assert set(p["recipients"]) <= known, f"{p['id']}: unknown recipient"

    def test_every_recipient_has_gifts_across_price_points(self):
        """Each name has to be shoppable on a small budget and a larger one.

        A tag with only trinkets under it makes the ranking useless the moment
        someone has RM400 to spend on their sister — everything the boost
        promotes is the wrong end of the shelf. The spread is asserted as a
        ratio rather than a fixed ceiling, because the ceilings genuinely
        differ: nobody buys a colleague a RM1,400 pair of headphones, and a
        catalog that pretended otherwise would be the less realistic one.
        """
        for who in loader.recipients():
            totals = [p["total_cost"] for p in loader.search("", recipient=who)]
            assert min(totals) < 200, f"nothing under RM200 for {who}"
            assert max(totals) > 4 * min(totals), (
                f"everything for {who} sits at one price point"
            )

    def test_storefronts_only_carry_plausible_categories(self):
        """Zalora selling a PlayStation is the kind of detail that makes a
        catalog read as generated."""
        for p in loader.all_products():
            if p["platform"] == "zalora":
                assert p["category"] in {"Beauty", "Jewellery", "Fashion", "Wearables"}
            if p["platform"] == "taobao":
                assert p["category"] != "Health", "no grey-market medical devices"

    def test_taobao_listings_have_no_local_warranty(self):
        """The core trade-off the agent must reason about: cheapest option is
        a grey import without warranty."""
        for p in loader.all_products():
            if p["platform"] == "taobao":
                assert p["warranty"] == "None (overseas import)"
                assert p["shipping"] > 0


class TestPriceHistory:
    """The 90 days behind every "is this a good price?" answer.

    Flat or near-flat history is worse than none: the agent reads it, finds
    nothing to say, and says something anyway. These assert the series has
    the texture the reasoning depends on.
    """

    def test_ninety_daily_points_per_listing(self):
        expected = loader.history_days()
        assert expected == 90
        for p in loader.all_products():
            assert len(loader.price_history(p["id"])) == expected

    def test_days_are_consecutive_and_end_today(self):
        from datetime import date, timedelta

        points = loader.price_history(loader.all_products()[0]["id"])
        days = [date.fromisoformat(point["date"]) for point in points]
        assert days[-1].isoformat() == "2026-08-31", "history ends at the anchor date"
        assert all(b - a == timedelta(days=1) for a, b in zip(days, days[1:]))

    def test_prices_actually_move(self):
        """A series where every day is the same makes "13% below its 90-day
        average" a sentence about nothing."""
        for p in loader.all_products():
            prices = [point["price"] for point in loader.price_history(p["id"])]
            assert len(set(prices)) > 30, f"{p['id']} barely moves"

    def test_every_listing_has_seen_a_real_dip(self):
        """The sale windows. Without one, no listing ever looks like a deal
        and the price-alert feature has nothing to catch."""
        for p in loader.all_products():
            prices = [point["price"] for point in loader.price_history(p["id"])]
            assert min(prices) < max(prices) * 0.88, f"{p['id']} never went on sale"

    def test_some_listings_are_a_bargain_today_and_some_are_not(self):
        """If every current price sat above its own average, the agent could
        only ever say "wait" — and if none did, only ever "buy now"."""
        below = above = 0
        for p in loader.all_products():
            prices = [point["price"] for point in loader.price_history(p["id"])]
            average = sum(prices) / len(prices)
            below += prices[-1] < average * 0.95
            above += prices[-1] > average * 1.05
        assert below > 20, "nothing is a good deal today"
        assert above > 20, "nothing is worth waiting on"

    def test_history_stays_in_a_believable_band(self):
        """One RM380 headphone in the chart makes the whole catalog read as
        generated."""
        for p in loader.all_products():
            prices = [point["price"] for point in loader.price_history(p["id"])]
            assert min(prices) > p["price"] * 0.45
            assert max(prices) < p["price"] * 2.2


class TestLookups:
    def test_get_product_by_id(self):
        first = loader.all_products()[0]
        assert loader.get_product(first["id"])["name"] == first["name"]

    def test_unknown_id_returns_none(self):
        assert loader.get_product("nope-does-not-exist") is None

    def test_price_history_oldest_first(self):
        pid = loader.all_products()[0]["id"]
        dates = [p["date"] for p in loader.price_history(pid)]
        assert dates == sorted(dates)

    def test_seller_lookup_tolerates_case_and_whitespace(self):
        """The model retypes seller names by hand, so exact-match is too brittle."""
        name = loader.all_products()[0]["seller"]
        assert loader.seller_info(f"  {name.lower()}  ") is not None

    def test_unknown_seller_returns_none(self):
        assert loader.seller_info("Definitely Not A Real Store") is None
