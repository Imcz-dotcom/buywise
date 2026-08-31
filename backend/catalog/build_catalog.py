"""Build the marketplace catalog — a dev script, not runtime code.

Run this to regenerate ``products.json``:

    cd backend && uv run python catalog/build_catalog.py

Everything comes from a single seeded RNG, so the output is byte-identical
every run. That matters for two reasons: the demo behaves the same way every
time you record it, and tests can assert on exact values.

The catalog encodes two trade-offs the agent has to reason through.

**Who's selling it.** Every product is listed by several storefronts:

  - Official stores (Shopee Mall / LazMall / brand pages on Zalora): list at
    MSRP, high rating, many reviews, local warranty, free shipping.
  - Authorized resellers and local merchants: a bit cheaper, still
    trustworthy, local warranty.
  - Trend sellers (TikTok Shop): cheaper again, newer shop, thinner reviews.
  - Grey importers (Taobao): much cheaper up front, but you pay shipping,
    there's no local warranty, and the seller is newer and less established.

A "cheapest" question therefore has no trivially correct answer.

**Who it's for.** Every product carries ``recipients`` — the people it's
actually a good gift for — and ``tags`` of the words someone would type
without knowing the product name ("something cosy", "for her birthday").
Gift shopping is the query the catalog is built to answer: people search by
occasion and relationship, not by model number, and a catalog that only
indexes product names sends "a gift for my grandparents" to zero results.

Storefronts only carry categories they'd plausibly stock — Zalora doesn't
sell a PlayStation — so the listings per product vary, the way they do in a
real market.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

SEED = 20260830
OUT = Path(__file__).resolve().parent / "products.json"

# Six months of price history, oldest first. Fixed so the data is stable.
HISTORY_DATES = [
    "2026-03-01",
    "2026-04-01",
    "2026-05-01",
    "2026-06-01",
    "2026-07-01",
    "2026-08-01",
]

# The four people BuyWise is built to shop for. Kept as a closed set and
# validated below, so a typo in one product's list can't quietly create a
# fifth recipient that nothing else ever matches.
RECIPIENTS = ("girlfriend", "friends", "parents", "grandparents")

# Categories where a warranty is a real buying factor, versus ones where the
# question is really "can I return it". Getting this wrong produces listings
# offering a 1-year manufacturer warranty on a scented candle.
TECH = {"Audio", "Phones", "Laptops", "Wearables", "Home", "TV", "Coffee",
        "Gaming", "Kitchen", "Health"}
SOFT = {"Gifts", "Beauty", "Jewellery", "Fashion", "Hobby"}

# category, brand, slug, name, MSRP in RM, tags, recipients.
# `name` must contain the words a user would actually type ("headphones",
# "robot vacuum", "necklace") because search matches on it — and `tags` must
# contain the words they'd type when they *don't* know what they want.
CATALOG: list[dict] = [
    # --- Audio ---------------------------------------------------------------
    dict(category="Audio", brand="Sony", slug="sony-wh1000xm5",
         name="Sony WH-1000XM5 Wireless Noise Cancelling Headphones", price=1399,
         tags=["headphones", "noise cancelling", "travel", "music", "commute"],
         recipients=["parents", "friends", "girlfriend"]),
    dict(category="Audio", brand="Apple", slug="airpods-pro-2",
         name="Apple AirPods Pro 2nd Generation USB-C Wireless Earbuds", price=899,
         tags=["earbuds", "noise cancelling", "music", "iphone"],
         recipients=["girlfriend", "friends"]),
    dict(category="Audio", brand="JBL", slug="jbl-tune-770nc",
         name="JBL Tune 770NC Wireless Over-Ear Headphones", price=549,
         tags=["headphones", "noise cancelling", "budget", "music"],
         recipients=["friends", "parents"]),
    dict(category="Audio", brand="JBL", slug="jbl-go-4",
         name="JBL Go 4 Portable Bluetooth Speaker", price=159,
         tags=["speaker", "bluetooth", "portable", "party", "picnic", "cheap gift"],
         recipients=["friends", "girlfriend"]),
    dict(category="Audio", brand="Marshall", slug="marshall-emberton-iii",
         name="Marshall Emberton III Portable Bluetooth Speaker", price=899,
         tags=["speaker", "bluetooth", "retro", "music lover"],
         recipients=["friends", "girlfriend"]),

    # --- Wearables -----------------------------------------------------------
    # Deliberately spans RM149 to RM1999: "a smartwatch under RM200" has to
    # return a smartwatch, not fall through to whatever else is cheap.
    dict(category="Wearables", brand="Xiaomi", slug="xiaomi-smart-band-8",
         name="Xiaomi Smart Band 8 Fitness Tracker Watch", price=149,
         tags=["fitness tracker", "smartwatch", "steps", "health", "budget",
               "cheap gift", "wearable"],
         recipients=["parents", "friends", "grandparents", "girlfriend"]),
    dict(category="Wearables", brand="Huawei", slug="huawei-band-9",
         name="Huawei Band 9 Fitness Tracker Smart Band", price=199,
         tags=["fitness tracker", "smartwatch", "sleep tracking", "budget", "wearable"],
         recipients=["parents", "friends", "grandparents"]),
    dict(category="Wearables", brand="Amazfit", slug="amazfit-bip-5",
         name="Amazfit Bip 5 Smartwatch with GPS", price=299,
         tags=["smartwatch", "gps", "running", "affordable", "wearable"],
         recipients=["friends", "parents"]),
    dict(category="Wearables", brand="Apple", slug="apple-watch-s9",
         name="Apple Watch Series 9 GPS 45mm Smartwatch", price=1899,
         tags=["smartwatch", "fitness", "iphone", "premium", "wearable"],
         recipients=["girlfriend", "parents"]),
    dict(category="Wearables", brand="Garmin", slug="garmin-fr265",
         name="Garmin Forerunner 265 Running Smartwatch", price=1999,
         tags=["smartwatch", "running", "marathon", "gps", "sports", "wearable"],
         recipients=["friends", "parents"]),

    # --- Jewellery (mostly her) ---------------------------------------------
    dict(category="Jewellery", brand="Pandora", slug="pandora-heart-bracelet",
         name="Pandora Moments Heart Clasp Snake Chain Bracelet", price=399,
         tags=["bracelet", "romantic", "anniversary", "birthday", "silver",
               "for her", "girlfriend gift"],
         recipients=["girlfriend"]),
    dict(category="Jewellery", brand="Swarovski", slug="swarovski-pendant",
         name="Swarovski Crystal Heart Pendant Necklace", price=459,
         tags=["necklace", "romantic", "anniversary", "sparkle", "for her"],
         recipients=["girlfriend"]),
    dict(category="Jewellery", brand="Poh Kong", slug="pohkong-silver-necklace",
         name="Poh Kong Sterling Silver Initial Letter Necklace", price=299,
         tags=["necklace", "personalised", "silver", "romantic", "for her"],
         recipients=["girlfriend", "parents"]),
    dict(category="Jewellery", brand="Daniel Wellington", slug="dw-petite-watch",
         name="Daniel Wellington Petite Mesh Ladies Watch", price=649,
         tags=["watch", "elegant", "for her", "anniversary", "classic"],
         recipients=["girlfriend"]),

    # --- Beauty --------------------------------------------------------------
    dict(category="Beauty", brand="Dior", slug="miss-dior-edp",
         name="Dior Miss Dior Eau de Parfum 50ml Perfume", price=549,
         tags=["perfume", "fragrance", "romantic", "luxury", "for her",
               "anniversary"],
         recipients=["girlfriend", "parents"]),
    dict(category="Beauty", brand="Jo Malone", slug="jo-malone-cologne",
         name="Jo Malone London English Pear Cologne 30ml", price=399,
         tags=["perfume", "fragrance", "luxury", "for her", "gift set"],
         recipients=["girlfriend", "parents", "friends"]),
    dict(category="Beauty", brand="Laneige", slug="laneige-sleeping-set",
         name="Laneige Water Sleeping Mask Skincare Gift Set", price=159,
         tags=["skincare", "korean beauty", "gift set", "self care", "for her"],
         recipients=["girlfriend", "friends"]),
    dict(category="Beauty", brand="L'Occitane", slug="loccitane-hand-set",
         name="L'Occitane Shea Butter Hand Cream Trio Gift Box", price=139,
         tags=["hand cream", "gift set", "self care", "affordable", "for her",
               "cheap gift"],
         recipients=["girlfriend", "friends", "parents", "grandparents"]),

    # --- Fashion -------------------------------------------------------------
    dict(category="Fashion", brand="Charles & Keith", slug="ck-chain-bag",
         name="Charles & Keith Quilted Chain Shoulder Bag", price=249,
         tags=["handbag", "bag", "for her", "birthday", "fashion"],
         recipients=["girlfriend", "friends"]),
    dict(category="Fashion", brand="Longchamp", slug="longchamp-le-pliage",
         name="Longchamp Le Pliage Original Tote Bag", price=599,
         tags=["tote bag", "handbag", "for her", "practical", "classic"],
         recipients=["girlfriend", "parents"]),
    dict(category="Fashion", brand="Uniqlo", slug="uniqlo-cashmere-scarf",
         name="Uniqlo Cashmere Blend Knitted Scarf", price=159,
         tags=["scarf", "warm", "cosy", "winter", "travel", "practical"],
         recipients=["grandparents", "parents", "girlfriend"]),
    dict(category="Fashion", brand="Coach", slug="coach-leather-wallet",
         name="Coach Slim Leather Bifold Wallet", price=459,
         tags=["wallet", "leather", "practical", "classic", "for him"],
         recipients=["parents", "friends"]),

    # --- Health (parents and grandparents) -----------------------------------
    dict(category="Health", brand="Omron", slug="omron-hem-7156",
         name="Omron HEM-7156 Automatic Blood Pressure Monitor", price=299,
         tags=["blood pressure", "health", "elderly", "practical", "medical",
               "for parents", "for grandparents"],
         recipients=["parents", "grandparents"]),
    dict(category="Health", brand="OSIM", slug="osim-ujolly",
         name="OSIM uJolly Neck and Shoulder Massager", price=899,
         tags=["massager", "neck", "relax", "aches", "elderly", "for parents"],
         recipients=["parents", "grandparents"]),
    dict(category="Health", brand="Beurer", slug="beurer-foot-spa",
         name="Beurer FB35 Heated Foot Spa Massager", price=329,
         tags=["foot massager", "relax", "elderly", "circulation", "for grandparents"],
         recipients=["grandparents", "parents"]),
    dict(category="Health", brand="Nokia", slug="nokia-235-senior",
         name="Nokia 235 4G Big Button Senior Mobile Phone", price=189,
         tags=["senior phone", "big buttons", "simple", "elderly", "easy to use",
               "for grandparents"],
         recipients=["grandparents"]),
    dict(category="Health", brand="Brand's", slug="brands-essence-gift",
         name="Brand's Essence of Chicken Health Gift Pack", price=99,
         tags=["health drink", "traditional", "elderly", "visiting gift",
               "cheap gift", "for grandparents"],
         recipients=["grandparents", "parents"]),
    dict(category="Health", brand="Philips", slug="philips-air-purifier-800",
         name="Philips Air Purifier Series 800 with HEPA Filter", price=899,
         tags=["air purifier", "haze", "allergy", "health", "home", "practical"],
         recipients=["parents", "grandparents"]),

    # --- Kitchen -------------------------------------------------------------
    dict(category="Kitchen", brand="Philips", slug="philips-airfryer-xl",
         name="Philips Airfryer XL Digital Air Fryer", price=699,
         tags=["air fryer", "cooking", "kitchen", "practical", "for parents",
               "housewarming"],
         recipients=["parents", "friends", "grandparents"]),
    dict(category="Kitchen", brand="Zojirushi", slug="zojirushi-flask",
         name="Zojirushi Stainless Steel Vacuum Insulated Flask 1L", price=249,
         tags=["flask", "thermos", "hot water", "practical", "elderly", "travel"],
         recipients=["grandparents", "parents"]),
    dict(category="Kitchen", brand="Tefal", slug="tefal-cookware-set",
         name="Tefal Non-Stick 5-Piece Cookware Set", price=399,
         tags=["cookware", "pots and pans", "kitchen", "housewarming", "practical"],
         recipients=["parents", "friends"]),
    dict(category="Kitchen", brand="Tealife", slug="chinese-tea-set",
         name="Chinese Gongfu Tea Set with Gaiwan Gift Box", price=189,
         tags=["tea set", "traditional", "chinese new year", "visiting gift",
               "for grandparents", "elegant"],
         recipients=["grandparents", "parents"]),
    dict(category="Kitchen", brand="Stanley", slug="stanley-quencher",
         name="Stanley Quencher Insulated Tumbler 1.2L", price=189,
         tags=["tumbler", "water bottle", "trendy", "gym", "office", "practical"],
         recipients=["friends", "girlfriend"]),

    # --- Coffee --------------------------------------------------------------
    dict(category="Coffee", brand="Breville", slug="breville-barista",
         name="Breville Barista Express Espresso Coffee Machine", price=2499,
         tags=["coffee machine", "espresso", "barista", "kitchen", "premium"],
         recipients=["parents", "friends"]),
    dict(category="Coffee", brand="Hario", slug="hario-dripper-kit",
         name="Hario V60 Pour Over Coffee Dripper Starter Kit", price=139,
         tags=["coffee", "pour over", "hobby", "affordable", "cheap gift",
               "coffee lover"],
         recipients=["friends", "parents"]),

    # --- Home ----------------------------------------------------------------
    dict(category="Home", brand="Xiaomi", slug="xiaomi-x20-plus",
         name="Xiaomi Robot Vacuum X20 Plus", price=1299,
         tags=["robot vacuum", "cleaning", "home", "practical", "for parents"],
         recipients=["parents", "grandparents", "friends"]),
    dict(category="Home", brand="Dyson", slug="dyson-v15",
         name="Dyson V15 Detect Cordless Vacuum Cleaner", price=3399,
         tags=["vacuum", "cleaning", "home", "premium"],
         recipients=["parents"]),
    dict(category="Home", brand="Muji", slug="muji-aroma-diffuser",
         name="Muji Ultrasonic Aroma Diffuser with Essential Oil Set", price=229,
         tags=["diffuser", "aromatherapy", "relax", "cosy", "self care",
               "housewarming"],
         recipients=["girlfriend", "friends", "parents"]),
    dict(category="Home", brand="Yankee Candle", slug="yankee-candle-set",
         name="Yankee Candle Scented Soy Candle Trio Gift Set", price=119,
         tags=["candle", "scented", "cosy", "relax", "cheap gift", "housewarming"],
         recipients=["girlfriend", "friends"]),
    dict(category="Home", brand="Daylight", slug="reading-magnifier-lamp",
         name="Daylight Adjustable Reading Magnifier Floor Lamp", price=129,
         tags=["reading lamp", "magnifier", "elderly", "eyesight", "practical",
               "for grandparents"],
         recipients=["grandparents"]),

    # --- Gifts (the explicitly gift-shaped things) ---------------------------
    dict(category="Gifts", brand="Miniso", slug="animal-plushie",
         name="Miniso Large Animal Plushie Soft Toy Collection", price=89,
         tags=["plushie", "soft toy", "cute", "animals", "cheap gift", "for her"],
         recipients=["girlfriend", "friends"]),
    dict(category="Gifts", brand="Cath Kidston", slug="cat-mug-set",
         name="Cath Kidston Cat Print Ceramic Mug and Coaster Gift Set", price=129,
         tags=["mug", "cat", "animals", "cute", "cheap gift", "for her"],
         recipients=["girlfriend", "friends"]),
    dict(category="Gifts", brand="Everlasting", slug="preserved-rose-dome",
         name="Preserved Real Rose in Glass Dome Gift Box", price=139,
         tags=["rose", "flowers", "romantic", "anniversary", "valentine",
               "for her", "girlfriend gift"],
         recipients=["girlfriend"]),
    dict(category="Gifts", brand="Lumina", slug="photo-crystal-lamp",
         name="Personalised Photo Crystal LED Night Light", price=99,
         tags=["personalised", "photo", "romantic", "keepsake", "cheap gift"],
         recipients=["girlfriend", "friends", "parents"]),
    dict(category="Gifts", brand="Fujifilm", slug="instax-mini-12",
         name="Fujifilm Instax Mini 12 Instant Camera", price=399,
         tags=["camera", "instant photos", "fun", "travel", "memories"],
         recipients=["girlfriend", "friends"]),
    dict(category="Gifts", brand="Moleskine", slug="moleskine-notebook-set",
         name="Moleskine Classic Notebook and Pen Gift Set", price=169,
         tags=["notebook", "stationery", "writing", "office", "practical"],
         recipients=["friends", "parents"]),

    # --- Hobby ---------------------------------------------------------------
    dict(category="Hobby", brand="Catan", slug="catan-board-game",
         name="Catan Board Game Base Set", price=229,
         tags=["board game", "party", "friends", "family", "fun"],
         recipients=["friends", "parents"]),
    dict(category="Hobby", brand="Lego", slug="lego-orchid-set",
         name="Lego Icons Orchid Botanical Building Set", price=349,
         tags=["lego", "building", "flowers", "display", "relax", "hobby"],
         recipients=["girlfriend", "friends", "parents"]),
    dict(category="Hobby", brand="Faber-Castell", slug="watercolour-set",
         name="Faber-Castell Watercolour Painting Starter Set", price=119,
         tags=["painting", "art", "creative", "hobby", "cheap gift"],
         recipients=["friends", "girlfriend", "grandparents"]),

    # --- Phones / Laptops / TV / Gaming (the big-ticket end) -----------------
    dict(category="Phones", brand="Apple", slug="iphone-15-pro",
         name="Apple iPhone 15 Pro 256GB Smartphone", price=5499,
         tags=["smartphone", "iphone", "camera", "premium"],
         recipients=["girlfriend", "parents"]),
    dict(category="Phones", brand="Samsung", slug="galaxy-s24-ultra",
         name="Samsung Galaxy S24 Ultra 256GB Smartphone", price=6299,
         tags=["smartphone", "android", "camera", "premium", "stylus"],
         recipients=["parents", "friends"]),
    dict(category="Phones", brand="Xiaomi", slug="xiaomi-14",
         name="Xiaomi 14 512GB Smartphone", price=3299,
         tags=["smartphone", "android", "camera", "value"],
         recipients=["parents", "friends"]),
    dict(category="Laptops", brand="Apple", slug="macbook-air-m3",
         name="Apple MacBook Air 13-inch M3 256GB Laptop", price=4499,
         tags=["laptop", "macbook", "study", "work", "student"],
         recipients=["girlfriend", "friends"]),
    dict(category="Laptops", brand="ASUS", slug="rog-zephyrus-g14",
         name="ASUS ROG Zephyrus G14 Gaming Laptop", price=5999,
         tags=["laptop", "gaming", "graphics", "student"],
         recipients=["friends"]),
    dict(category="TV", brand="Samsung", slug="samsung-qn90c",
         name="Samsung QN90C 55-inch Neo QLED 4K TV", price=3999,
         tags=["tv", "4k", "living room", "premium", "for parents"],
         recipients=["parents", "grandparents"]),
    dict(category="TV", brand="TCL", slug="tcl-c745",
         name="TCL C745 55-inch QLED 4K Google TV", price=1899,
         tags=["tv", "4k", "living room", "value", "for parents"],
         recipients=["parents", "grandparents"]),
    dict(category="Gaming", brand="Sony", slug="ps5-slim",
         name="Sony PlayStation 5 Slim Disc Console", price=2199,
         tags=["console", "gaming", "playstation", "fun"],
         recipients=["friends"]),
    dict(category="Gaming", brand="Nintendo", slug="switch-oled",
         name="Nintendo Switch OLED Model Console", price=1599,
         tags=["console", "gaming", "nintendo", "party", "family", "fun"],
         recipients=["friends", "girlfriend"]),
    dict(category="Gaming", brand="Nintendo", slug="mario-kart-8",
         name="Mario Kart 8 Deluxe Nintendo Switch Game", price=229,
         tags=["game", "nintendo", "party", "family", "fun", "affordable"],
         recipients=["friends", "girlfriend"]),
    dict(category="Gaming", brand="Logitech", slug="logitech-g435",
         name="Logitech G435 Lightspeed Wireless Gaming Headset", price=299,
         tags=["gaming headset", "headphones", "wireless", "budget", "gamer"],
         recipients=["friends"]),
]

# Storefront archetypes. ``carries`` limits a storefront to categories it
# would plausibly stock — Zalora doesn't sell a PlayStation, and a grey
# importer doesn't sell a blood pressure monitor anyone should trust.
# ``key`` is the id suffix; None keeps the bare ``{platform}-{slug}`` form.
STOREFRONTS = [
    dict(platform="shopee", seller="{brand} Official Store", key=None,
         mult=1.00, ship=0.0, rating=(4.8, 4.9), reviews=(8000, 20000),
         years=(5, 9), official=True, carries=None,
         note="Brand-owned official storefront."),
    dict(platform="shopee", seller="Urban Republic", key="reseller",
         mult=0.94, ship=0.0, rating=(4.6, 4.8), reviews=(2000, 6000),
         years=(3, 7), official=False, carries=TECH,
         note="Authorized local reseller."),
    dict(platform="lazada", seller="{brand} Official LazMall", key=None,
         mult=1.00, ship=0.0, rating=(4.8, 4.9), reviews=(4000, 12000),
         years=(4, 8), official=True, carries=None,
         note="Brand-owned official storefront."),
    dict(platform="taobao", seller="Overseas Value Store", key=None,
         mult=0.74, ship=0.0, rating=(4.3, 4.7), reviews=(200, 1800),
         years=(1, 3), official=False,
         # Parenthesised: `-` binds tighter than `|`, so without these the
         # Health exclusion would apply to the literal, not the union.
         carries=(TECH | {"Gifts", "Hobby", "Fashion"}) - {"Health"},
         note="Overseas grey-market importer — cheaper, but no local warranty."),
    dict(platform="zalora", seller="{brand} on Zalora", key=None,
         mult=0.97, ship=0.0, rating=(4.5, 4.8), reviews=(300, 4000),
         years=(3, 8), official=True,
         carries={"Beauty", "Jewellery", "Fashion", "Wearables"},
         note="Brand concession on Zalora — authenticity guaranteed, easy returns."),
    dict(platform="lelong", seller="Lelong Home & Living", key=None,
         mult=0.91, ship=8.9, rating=(4.2, 4.6), reviews=(80, 1200),
         years=(4, 11), official=False,
         carries={"Home", "Kitchen", "Health", "Gifts", "Hobby", "Coffee"},
         note="Long-established local merchant — small shop, ships from Selangor."),
    dict(platform="tiktok", seller="TrendyFinds MY", key=None,
         mult=0.88, ship=4.9, rating=(4.0, 4.6), reviews=(50, 3000),
         years=(1, 3), official=False,
         carries={"Gifts", "Beauty", "Fashion", "Hobby", "Wearables", "Kitchen",
                  "Home", "Audio"},
         note="Trend-driven TikTok Shop seller — cheap and fast-moving, but new "
              "and lightly reviewed."),
]


def _warranty(category: str, platform: str, brand: str, official: bool) -> str:
    """A warranty line that makes sense for what's being sold."""
    if platform == "taobao":
        return "None (overseas import)"
    if category in TECH:
        if official:
            return f"1 year local ({brand} Malaysia)"
        return "1 year local (authorized reseller)"
    # Soft goods: the real question is returns, not repairs.
    return "14-day return" if official else "7-day return (seller)"


def main() -> None:
    rng = random.Random(SEED)
    products: list[dict] = []
    sellers: dict[str, dict] = {}
    price_history: dict[str, list[dict]] = {}

    for item in CATALOG:
        unknown = set(item["recipients"]) - set(RECIPIENTS)
        assert not unknown, f"{item['slug']}: unknown recipients {unknown}"
        assert item["category"] in TECH | SOFT, f"{item['slug']}: stray category"

        for shop in STOREFRONTS:
            if shop["carries"] is not None and item["category"] not in shop["carries"]:
                continue

            brand, base = item["brand"], item["price"]
            seller = shop["seller"].format(brand=brand)
            listing_id = f"{shop['platform']}-{item['slug']}"
            if shop["key"]:
                listing_id = f"{listing_id}-{shop['key']}"

            price = round(base * shop["mult"] * rng.uniform(0.97, 1.03), 2)
            # Grey imports are cheap up front but you pay to ship them in.
            shipping = (
                round(base * rng.uniform(0.03, 0.06), 2)
                if shop["platform"] == "taobao"
                else shop["ship"]
            )
            rating = round(rng.uniform(*shop["rating"]), 1)
            warranty = _warranty(item["category"], shop["platform"], brand,
                                 shop["official"])

            products.append({
                "id": listing_id,
                "platform": shop["platform"],
                "name": item["name"],
                "category": item["category"],
                "brand": brand,
                "price": price,
                "shipping": shipping,
                "total_cost": round(price + shipping, 2),
                "seller": seller,
                "seller_rating": rating,
                "reviews": rng.randint(*shop["reviews"]),
                "in_stock": rng.random() > 0.06,
                "stock_qty": rng.randint(0, 40),
                "warranty": warranty,
                # What it's for and who it's for — the fields that make
                # "something cosy for my grandparents" a answerable query.
                "tags": item["tags"],
                "recipients": item["recipients"],
                "url": f"https://demo.buywise.local/{shop['platform']}/{listing_id}",
            })

            sellers.setdefault(seller, {
                "seller": seller,
                "platform": shop["platform"],
                "verified": shop["official"] or rng.random() > 0.35,
                "official_store": shop["official"],
                "mall": shop["official"],
                "years_active": rng.randint(*shop["years"]),
                "rating": rating,
                "response_rate": f"{rng.randint(78, 99)}%",
                "followers": rng.randint(500, 400_000),
                "fulfillment": (
                    "Ships from China (7-21 days)"
                    if shop["platform"] == "taobao"
                    else "Ships from Malaysia"
                ),
                "warranty_support": warranty != "None (overseas import)",
                "notes": shop["note"],
            })

            # Official stores drift flat/down; smaller and grey sellers drift
            # up and are more volatile — so "is now a good time to buy?" has a
            # real answer rather than noise.
            official = shop["official"]
            drift = rng.uniform(-0.03, 0.005) if official else rng.uniform(0.005, 0.045)
            jitter = 0.012 if official else 0.035
            points = []
            for i, date in enumerate(HISTORY_DATES):
                steps = len(HISTORY_DATES) - 1 - i
                factor = (1 - drift) ** steps * rng.uniform(1 - jitter, 1 + jitter)
                points.append({"date": date, "price": round(price * factor, 2)})
            # Anchor the final point to the listed price so history and the
            # current price agree.
            points[-1]["price"] = price
            price_history[listing_id] = points

    payload = {
        "_meta": {
            "environment": "BuyWise Marketplace",
            "simulated": True,
            "note": (
                "Simulated marketplace data for demonstration. Prices, sellers "
                "and stock levels are synthetic and do not reflect real listings."
            ),
            "seed": SEED,
            "currency": "MYR",
            "recipients": list(RECIPIENTS),
        },
        "products": products,
        "sellers": sellers,
        "price_history": price_history,
    }

    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    platforms = sorted({p["platform"] for p in products})
    categories = sorted({p["category"] for p in products})
    print(
        f"wrote {OUT}\n"
        f"  {len(products)} listings from {len(CATALOG)} products\n"
        f"  {len(sellers)} sellers across {len(platforms)} platforms: {', '.join(platforms)}\n"
        f"  {len(categories)} categories: {', '.join(categories)}"
    )


if __name__ == "__main__":
    main()
