"""Outfit generation: color resolution, ranking, response contract (issue #11).

Three groups:
- Color resolution and scoring unit tests (no database).
- Engine tests on plain objects, including equivalence with an exhaustive reference.
- API tests for GET /items/outfits on SQLite and PostgreSQL (the `api` fixture; the PostgreSQL
  variant runs when TEST_POSTGRES_URL is set, as in CI).

Intentional behavior changes are tested separately from the optimization, which must not change
any score: color names, #RGB and surrounding whitespace now resolve to hex (they used to score as
gray), and categories/status are matched ignoring case (legacy lowercase rows are now included).
"""

import datetime
import importlib
import itertools
import json
import random
import types

import pytest
import sqlalchemy as sa

from test_api import client  # noqa: F401  (used by the `api` fixture)
from test_images import make_image
from test_outfit_integrity import api, login, pg_url  # noqa: F401

PIECE_FIELDS = {"id", "name", "category", "primary_color", "color_hex", "pattern", "image_uri"}
OUTFIT_FIELDS = {"score", "item_ids", "items", "top", "bottom", "shoes", "top_id", "bottom_id", "shoes_id"}


def backend(name):
    return importlib.import_module(f"backend.{name}")


# --------------------------------------------------------------------------- #
# Color resolution
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "value,expected",
    [
        ("black", "#000000"),
        ("Black", "#000000"),
        ("  WHITE  ", "#FFFFFF"),
        ("Navy", "#000080"),
        ("navy blue", "#000080"),
        ("Navy  Blue", "#000080"),
        ("navy-blue", "#000080"),
        ("NAVY_BLUE", "#000080"),
        ("grey", "#808080"),
        ("Gray", "#808080"),
        ("Light Grey", "#D3D3D3"),
        ("light-gray", "#D3D3D3"),
        ("dark grey", "#404040"),
        ("Off-White", "#FAF9F6"),
        ("offwhite", "#FAF9F6"),
        ("off white", "#FAF9F6"),
        ("wine", "#800020"),
        ("Burgundy", "#800020"),
        ("baby blue", "#ADD8E6"),
        ("fuchsia", "#FF69B4"),
        ("#fff", "#FFFFFF"),
        ("#FfF", "#FFFFFF"),
        (" #abc ", "#AABBCC"),
        ("#2f6fed", "#2F6FED"),
        ("#2F6FED", "#2F6FED"),
        ("2f6fed", "#2F6FED"),  # six digits without "#" were already accepted by scoring
    ],
)
def test_color_names_aliases_and_hex_resolve(value, expected):
    assert backend("colors").resolve_color_hex(value) == expected


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", "mauve", "bluish", "navyblue", "light", "blue!", "#12", "#12345", "#1234567",
     "#GGGGGG", "##FFFFFF", "abc", "#ab c", "rgb(0,0,255)", 255],
)
def test_unknown_and_malformed_colors_do_not_resolve(value):
    assert backend("colors").resolve_color_hex(value) is None


def test_color_table_is_consistent():
    colors = backend("colors")
    for name, value in colors.NAMED_COLORS.items():
        assert name == colors.normalize_color_name(name), name
        assert colors.resolve_color_hex(name) == value
        assert value.startswith("#") and len(value) == 7 and value == value.upper()
    for alias, target in colors.ALIASES.items():
        assert target in colors.NAMED_COLORS, alias
        assert alias not in colors.NAMED_COLORS, alias


def test_unknown_color_uses_the_existing_gray_fallback():
    hex_to_hsl = backend("scoring").hex_to_hsl
    gray = (0, 0, 0.5)
    assert hex_to_hsl(None) == gray
    assert hex_to_hsl("") == gray
    assert hex_to_hsl("Blue") == gray  # raw names are still gray; resolution happens before scoring


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


def piece(color, pattern="SOLID", formality=5, **extra):
    return types.SimpleNamespace(color_hex=color, pattern=pattern, formality=formality, last_worn_at=None, **extra)


# Totals computed with the scoring module on main (before this change), for valid #RRGGBB inputs.
ORIGINAL_HEX_SCORES = [
    ((("#2F6FED", "SOLID", 5), ("#2E2E2E", "SOLID", 5), ("#FFFFFF", "SOLID", 5)), 60.0),
    ((("#FF0000", "PLAID", 8), ("#00FF00", "STRIPES", 2), ("#0000FF", "FLORAL", 9)), 2.0),
    ((("#0A2342", "DOTTED", 7), ("#C3B091", "SOLID", 6), ("#8B4513", "SOLID", 7)), 55.0),
    ((("#FFA500", "GRAPHIC", 3), ("#000080", "SOLID", 4), ("#FFFFFF", "SUBTLE", 1)), 40.0),
    ((("#800080", "SOLID", 5), ("#808000", "SOLID", 5), ("#F5F5DC", "SOLID", 10)), 36.0),
]


@pytest.mark.parametrize("outfit,expected", ORIGINAL_HEX_SCORES)
def test_hex_scoring_is_unchanged(outfit, expected):
    score_outfit = backend("scoring").score_outfit
    resolve = backend("colors").resolve_color_hex
    assert score_outfit(*(piece(*spec) for spec in outfit)) == expected
    # The same values resolved through the color table (any case) score identically.
    lowered = [piece(resolve(color.lower()), pattern, formality) for color, pattern, formality in outfit]
    assert score_outfit(*lowered) == expected


@pytest.mark.parametrize("name", [
    "black", "white", "navy", "blue", "light blue", "red", "burgundy", "olive", "khaki", "beige",
    "brown", "gray", "charcoal", "mustard", "orange", "pink", "purple", "teal", "lavender",
])
def test_named_colors_score_like_their_hex(name):
    colors, score_outfit = backend("colors"), backend("scoring").score_outfit
    hex_value = colors.NAMED_COLORS[name]
    for other in ("#2E2E2E", "#FFA500", "#FFFFFF"):
        by_name = score_outfit(piece(colors.resolve_color_hex(name.title())), piece(other), piece("#8B4513"))
        by_hex = score_outfit(piece(hex_value), piece(other), piece("#8B4513"))
        assert by_name == by_hex


def test_named_colors_no_longer_score_as_gray():
    """Intentional change: before #11, "Blue" scored exactly like gray."""
    colors, score_color = backend("colors"), backend("scoring").score_color_harmony
    blue = colors.resolve_color_hex("Blue")
    orange = colors.resolve_color_hex("orange")
    assert score_color(blue, orange, "#FFFFFF") != score_color(None, orange, "#FFFFFF")
    assert score_color(blue, orange, "#FFFFFF") == score_color("#0000FF", "#FFA500", "#FFFFFF")


def test_short_hex_is_now_resolved():
    """Intentional change: "#ABC" used to fall back to gray; it now means #AABBCC."""
    score_color = backend("scoring").score_color_harmony
    resolved = backend("colors").resolve_color_hex("#ABC")
    assert resolved == "#AABBCC"
    assert score_color(resolved, "#FF0000", "#FFFFFF") == score_color("#AABBCC", "#FF0000", "#FFFFFF")


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #


def wardrobe(seed, n_tops, n_bottoms, n_shoes, palette=None, patterns=("SOLID", "STRIPES", "PLAID", "DOTTED")):
    """Plain objects with the attributes the engine reads. A small palette forces many ties."""
    rng = random.Random(seed)
    items, next_id = [], 1
    for category, count in (("TOP", n_tops), ("BOTTOM", n_bottoms), ("SHOES", n_shoes)):
        for _ in range(count):
            color = rng.choice(palette) if palette else "#%06X" % rng.randrange(1 << 24)
            items.append(
                types.SimpleNamespace(
                    id=next_id, name=f"{category}-{next_id}", category=category, status="CLEAN",
                    primary_color=color, color_hex=backend("colors").resolve_color_hex(color),
                    pattern=rng.choice(patterns), formality=rng.randint(1, 10), last_worn_at=None,
                )
            )
            next_id += 1
    rng.shuffle(items)  # the database doesn't return items in id order
    return items


def reference_ranking(items, top_n=10):
    """Exhaustive reference: score every combination, sort, take the first top_n."""
    score_outfit = backend("scoring").score_outfit
    by_category = {c: [i for i in items if i.category.strip().upper() == c and i.status.strip().upper() == "CLEAN"]
                   for c in ("TOP", "BOTTOM", "SHOES")}
    combos = [
        (score_outfit(t, b, s), t.id, b.id, s.id)
        for t, b, s in itertools.product(by_category["TOP"], by_category["BOTTOM"], by_category["SHOES"])
    ]
    combos.sort(key=lambda c: (-c[0], c[1], c[2], c[3]))
    return combos[:top_n]


def engine_ranking(items, top_n=10):
    return [(o["score"], *o["item_ids"]) for o in backend("outfit_engine").generate_outfits(items, top_n)]


@pytest.mark.parametrize(
    "seed,sizes,palette",
    [
        (1, (6, 5, 4), None),
        (2, (12, 9, 7), None),
        (3, (15, 15, 10), None),
        (4, (8, 8, 6), ["Black", "white", "navy", "#2F6FED"]),  # heavy ties
        (5, (10, 10, 10), ["black"]),  # almost everything ties
        (6, (2, 2, 2), None),  # fewer than 10 combinations
    ],
)
def test_engine_matches_exhaustive_reference(seed, sizes, palette):
    items = wardrobe(seed, *sizes, palette=palette)
    assert engine_ranking(items) == reference_ranking(items)
    assert engine_ranking(items, top_n=3) == reference_ranking(items, top_n=3)


def test_engine_result_does_not_depend_on_input_order():
    items = wardrobe(7, 9, 9, 6, palette=["black", "white", "navy"])
    expected = engine_ranking(items)
    for seed in range(5):
        shuffled = items[:]
        random.Random(seed).shuffle(shuffled)
        assert engine_ranking(shuffled) == expected


def test_engine_tie_break_is_ascending_ids():
    items = wardrobe(8, 4, 4, 4, palette=["black"], patterns=("SOLID",))
    for item in items:
        item.formality = 5
    ranking = engine_ranking(items)
    assert len({score for score, *_ in ranking}) == 1, "all combinations tie"
    assert [ids for _, *ids in ranking] == sorted(ids for _, *ids in ranking)
    assert ranking[0][1:] == (1, 5, 9)  # lowest top, bottom and shoes ids


def test_engine_filters_and_normalizes_categories_and_status():
    items = wardrobe(9, 3, 3, 3)
    items[0].category = " top "
    items[1].status = "clean"
    extra = [
        types.SimpleNamespace(id=100, name="Coat", category="OUTERWEAR", status="CLEAN", color_hex=None,
                              pattern="SOLID", formality=5, last_worn_at=None),
        types.SimpleNamespace(id=101, name="Dirty top", category="TOP", status="DIRTY", color_hex=None,
                              pattern="SOLID", formality=5, last_worn_at=None),
    ]
    result = engine_ranking(items + extra, top_n=100)
    used = {item_id for _, *ids in result for item_id in ids}
    assert len(result) == 27  # 3 x 3 x 3: outerwear and the dirty top are excluded
    assert 100 not in used and 101 not in used
    assert {items[0].id, items[1].id} <= used, "case and whitespace don't exclude items"


def test_engine_returns_empty_list_when_a_category_is_missing():
    items = [i for i in wardrobe(10, 3, 3, 3) if i.category != "SHOES"]
    assert backend("outfit_engine").generate_outfits(items) == []
    assert backend("outfit_engine").generate_outfits([]) == []


# --------------------------------------------------------------------------- #
# API: GET /items/outfits (SQLite and PostgreSQL)
# --------------------------------------------------------------------------- #


def add_item(api, headers, name, category, color="#2F6FED", **fields):
    response = api.post(
        "/items", json={"name": name, "category": category, "primary_color": color, **fields}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def full_wardrobe(api, headers):
    """2 tops x 2 bottoms x 2 shoes, plus outerwear; returns ids by category."""
    return {
        "TOP": [add_item(api, headers, "White Tee", "TOP", "White"),
                add_item(api, headers, "Navy Polo", "TOP", "Navy Blue", formality=6)],
        "BOTTOM": [add_item(api, headers, "Black Jeans", "BOTTOM", "black"),
                   add_item(api, headers, "Khaki Chinos", "BOTTOM", "#C3B091", formality=6)],
        "SHOES": [add_item(api, headers, "White Sneakers", "SHOES", "#fff"),
                  add_item(api, headers, "Brown Boots", "SHOES", "brown", formality=7)],
        "OUTERWEAR": [add_item(api, headers, "Rain Jacket", "OUTERWEAR", "olive")],
    }


def generate(api, headers):
    response = api.get("/items/outfits", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_complete_wardrobe_response_contract(api):
    headers = login(api, "owner@example.com")
    ids = full_wardrobe(api, headers)

    outfits = generate(api, headers)

    assert len(outfits) == 8  # 2 x 2 x 2
    for outfit in outfits:
        assert set(outfit) == OUTFIT_FIELDS
        assert isinstance(outfit["score"], float)
        top, bottom, shoes = outfit["items"]
        assert [top["category"], bottom["category"], shoes["category"]] == ["TOP", "BOTTOM", "SHOES"]
        assert outfit["item_ids"] == [top["id"], bottom["id"], shoes["id"]]
        assert (outfit["top_id"], outfit["bottom_id"], outfit["shoes_id"]) == tuple(outfit["item_ids"])
        assert (outfit["top"], outfit["bottom"], outfit["shoes"]) == (top["name"], bottom["name"], shoes["name"])
        for item in outfit["items"]:
            assert set(item) == PIECE_FIELDS
            assert item["id"] not in ids["OUTERWEAR"]


def test_colors_are_returned_as_stored_with_resolved_hex(api):
    headers = login(api, "owner@example.com")
    add_item(api, headers, "Tee", "TOP", "  Navy  Blue ")  # trimmed by item validation
    add_item(api, headers, "Jeans", "BOTTOM", "#2f6fed")
    add_item(api, headers, "Boots", "SHOES", "mauve")

    (outfit,) = generate(api, headers)

    colors = [(item["primary_color"], item["color_hex"]) for item in outfit["items"]]
    assert colors == [("Navy  Blue", "#000080"), ("#2f6fed", "#2F6FED"), ("mauve", None)]


@pytest.mark.parametrize("missing", ["TOP", "BOTTOM", "SHOES"])
def test_missing_category_returns_empty_list(api, missing):
    headers = login(api, "owner@example.com")
    for category in ("TOP", "BOTTOM", "SHOES", "OUTERWEAR"):
        if category != missing:
            add_item(api, headers, category.title(), category)
    assert generate(api, headers) == []


def test_empty_wardrobe_and_no_clean_items_return_empty_list(api):
    headers = login(api, "owner@example.com")
    assert generate(api, headers) == []

    ids = [add_item(api, headers, c.title(), c) for c in ("TOP", "BOTTOM", "SHOES")]
    for item_id in ids:
        assert api.post(f"/items/{item_id}/dirty", headers=headers).status_code == 200
    assert generate(api, headers) == []

    assert api.post("/items/laundry/reset", headers=headers).status_code == 200
    assert [o["item_ids"] for o in generate(api, headers)] == [ids]


def test_dirty_items_are_excluded(api):
    headers = login(api, "owner@example.com")
    ids = full_wardrobe(api, headers)
    dirty = ids["TOP"][0]
    assert api.post(f"/items/{dirty}/dirty", headers=headers).status_code == 200

    outfits = generate(api, headers)

    assert len(outfits) == 4
    assert all(outfit["top_id"] != dirty for outfit in outfits)


def test_only_the_users_own_items_and_images_are_used(api):
    owner = login(api, "owner@example.com")
    other = login(api, "other@example.com")
    owner_ids = full_wardrobe(api, owner)
    other_ids = full_wardrobe(api, other)
    other_top = other_ids["TOP"][0]
    upload = api.post(f"/items/{other_top}/image", files={"file": ("a.jpg", make_image(), "image/jpeg")}, headers=other)
    assert upload.status_code == 200

    owner_outfits = generate(api, owner)
    other_outfits = generate(api, other)

    mine = {i for ids in owner_ids.values() for i in ids}
    theirs = {i for ids in other_ids.values() for i in ids}
    assert {i for o in owner_outfits for i in o["item_ids"]} <= mine
    assert {i for o in other_outfits for i in o["item_ids"]} <= theirs
    assert upload.json()["image_uri"] not in json.dumps(owner_outfits)
    assert api.get("/items/outfits").status_code == 401


def test_ordering_is_deterministic_and_limited_to_ten(api):
    headers = login(api, "owner@example.com")
    for index in range(3):
        add_item(api, headers, f"Top {index}", "TOP", "black")
        add_item(api, headers, f"Bottom {index}", "BOTTOM", "black")
        add_item(api, headers, f"Shoes {index}", "SHOES", "white")
    add_item(api, headers, "Bold top", "TOP", "red", pattern="PLAID", formality=9)

    first = generate(api, headers)

    assert len(first) == 10  # 4 x 3 x 3 = 36 combinations
    keys = [(-o["score"], o["top_id"], o["bottom_id"], o["shoes_id"]) for o in first]
    assert keys == sorted(keys), "score descending, then top, bottom, shoes id ascending"
    assert len({o["score"] for o in first}) < len(first), "the wardrobe produces ties"
    for _ in range(3):
        assert generate(api, headers) == first


def test_recommendations_can_be_saved(api):
    headers = login(api, "owner@example.com")
    full_wardrobe(api, headers)

    for outfit in generate(api, headers):
        response = api.post("/outfits", json={"outfit_name": "Saved", "item_ids": outfit["item_ids"]}, headers=headers)
        assert response.status_code == 201, response.text
        assert response.json()["item_ids"] == outfit["item_ids"]


def test_image_uri_is_included_and_still_requires_authentication(api):
    headers = login(api, "owner@example.com")
    ids = full_wardrobe(api, headers)
    top = ids["TOP"][0]
    upload = api.post(f"/items/{top}/image", files={"file": ("a.jpg", make_image(), "image/jpeg")}, headers=headers)
    assert upload.status_code == 200

    outfits = generate(api, headers)

    uris = {item["id"]: item["image_uri"] for o in outfits for item in o["items"]}
    assert uris[top] == upload.json()["image_uri"] == api.get(f"/items/{top}", headers=headers).json()["image_uri"]
    assert all(uri is None for item_id, uri in uris.items() if item_id != top)
    assert api.get(uris[top], headers=headers).status_code == 200
    assert api.get(uris[top]).status_code == 401
    body = json.dumps(outfits)
    with backend("db").SessionLocal() as session:
        key = session.execute(sa.text("SELECT image_key FROM clothing_items WHERE id = :i"), {"i": top}).scalar_one()
    assert key not in body and "image_key" not in body
    assert str(backend("images").settings.storage_dir) not in body


def test_legacy_lowercase_category_and_status_are_included(api):
    """Intentional change: rows stored before #9's normalization are now matched."""
    headers = login(api, "owner@example.com")
    top = add_item(api, headers, "Tee", "TOP")
    bottom = add_item(api, headers, "Jeans", "BOTTOM")
    with backend("db").engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO clothing_items (user_id, name, category, primary_color, pattern, formality, warmth, "
                "waterproof, status, created_at) VALUES (1, 'Old shoes', 'shoes', 'white', 'SOLID', 5, 5, "
                ":wp, 'clean', :created)"
            ),
            {"wp": False, "created": datetime.datetime(2026, 10, 1)},
        )
        legacy = connection.execute(sa.text("SELECT max(id) FROM clothing_items")).scalar_one()

    (outfit,) = generate(api, headers)

    assert outfit["item_ids"] == [top, bottom, legacy]
    assert outfit["items"][2]["category"] == "shoes", "stored values are returned unchanged"


# --------------------------------------------------------------------------- #
# Legacy rows: status filter consistency (review F01) and null formality (F02)
# --------------------------------------------------------------------------- #


def insert_legacy_item(user_id, name, category, status, formality=5):
    """Insert a row directly, as data stored before request validation existed."""
    with backend("db").engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO clothing_items (user_id, name, category, primary_color, pattern, formality, warmth, "
                "waterproof, status, created_at) VALUES (:user_id, :name, :category, 'black', 'SOLID', :formality, "
                "5, :wp, :status, :created)"
            ),
            {"user_id": user_id, "name": name, "category": category, "formality": formality, "wp": False,
             "status": status, "created": datetime.datetime(2026, 10, 1)},
        )
        return connection.execute(sa.text("SELECT max(id) FROM clothing_items")).scalar_one()


def user_id(api, headers):
    return api.get("/auth/me", headers=headers).json()["id"]


def listed_ids(api, headers, query=""):
    response = api.get(f"/items{query}", headers=headers)
    assert response.status_code == 200, response.text
    return sorted(item["id"] for item in response.json())


def test_status_filter_matches_legacy_status_values(api):
    headers = login(api, "owner@example.com")
    other = login(api, "other@example.com")
    owner_id, other_id = user_id(api, headers), user_id(api, other)
    clean = [
        add_item(api, headers, "New top", "TOP"),
        insert_legacy_item(owner_id, "lower", "TOP", "clean"),
        insert_legacy_item(owner_id, "mixed", "BOTTOM", "Clean"),
        insert_legacy_item(owner_id, "padded", "SHOES", "  CLEAN  "),
    ]
    dirty = [
        insert_legacy_item(owner_id, "dirty lower", "TOP", "dirty"),
        insert_legacy_item(owner_id, "dirty padded", "BOTTOM", " Dirty "),
    ]
    insert_legacy_item(other_id, "other clean", "TOP", "clean")
    insert_legacy_item(other_id, "other dirty", "TOP", "DIRTY")

    assert listed_ids(api, headers, "?status=CLEAN") == sorted(clean)
    assert listed_ids(api, headers, "?status=DIRTY") == sorted(dirty)
    assert listed_ids(api, headers) == sorted(clean + dirty)
    for invalid in ("clean", "Dirty", " CLEAN", "WASHING"):
        response = api.get("/items", params={"status": invalid}, headers=headers)
        assert response.status_code == 422, (invalid, response.text)


def test_status_filter_and_generation_agree_on_clean_items(api):
    headers = login(api, "owner@example.com")
    owner_id = user_id(api, headers)
    add_item(api, headers, "Top", "TOP")
    insert_legacy_item(owner_id, "Legacy top", "top", " Clean")
    insert_legacy_item(owner_id, "Legacy bottom", "Bottom", "clean")
    insert_legacy_item(owner_id, "Dirty bottom", "BOTTOM", "dirty ")
    insert_legacy_item(owner_id, "Legacy shoes", "SHOES", "CLEAN ")
    insert_legacy_item(owner_id, "Null status shoes", "SHOES", None)

    clean_ids = set(listed_ids(api, headers, "?status=CLEAN"))
    generated_ids = {item_id for outfit in generate(api, headers) for item_id in outfit["item_ids"]}

    assert generated_ids == clean_ids
    assert len(generate(api, headers)) == 2  # 2 clean tops x 1 clean bottom x 1 clean shoes


def test_legacy_null_formality_scores_as_default(api):
    """A stored NULL formality is scored as the default 5 (it used to raise a TypeError: 500)."""
    headers = login(api, "owner@example.com")
    owner_id = user_id(api, headers)
    top = add_item(api, headers, "Top", "TOP", "black", formality=5)
    bottom = add_item(api, headers, "Bottom", "BOTTOM", "black", formality=5)
    legacy = insert_legacy_item(owner_id, "Old shoes", "SHOES", "CLEAN", formality=None)
    explicit = add_item(api, headers, "Shoes at 5", "SHOES", "black", formality=5)

    response = api.get("/items/outfits", headers=headers)

    assert response.status_code == 200, response.text
    scores = {tuple(o["item_ids"]): o["score"] for o in response.json()}
    assert scores[(top, bottom, legacy)] == scores[(top, bottom, explicit)]
    with backend("db").SessionLocal() as session:
        stored = session.execute(sa.text("SELECT formality FROM clothing_items WHERE id = :i"), {"i": legacy})
        assert stored.scalar_one() is None, "the stored value is not rewritten"
