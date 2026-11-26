"""Wardrobe item retrieval, input validation, ownership and status codes (issue #9)."""

import datetime
import importlib

import pytest
from sqlalchemy import text

from test_api import auth_headers, client, create_item, register_user  # noqa: F401

ITEM = {"name": "Blue Tee", "category": "TOP", "primary_color": "#2F6FED"}

# The exact JSON the Android app sends (ClothingItem.java serialized by Gson): it includes id,
# status and imageUri, which the API ignores, and uses a free-text color name.
ANDROID_ITEM = {
    "id": 0,
    "name": "Blue Tee",
    "category": "TOP",
    "primary_color": "Blue",
    "pattern": "STRIPES",
    "formality": 3,
    "warmth": 4,
    "waterproof": False,
    "status": "CLEAN",
    "imageUri": "/data/user/0/com.example.fitch/cache/item_1732500000000.jpg",
}
ANDROID_CATEGORIES = ["TOP", "BOTTOM", "SHOES", "OUTERWEAR"]  # FragAddItem: labels upper-cased
ANDROID_PATTERNS = ["SOLID", "STRIPES", "PLAID", "GEOMETRIC", "FLORAL", "GRAPHIC", "DOTTED", "SUBTLE"]

INVALID_VALUES = [
    # name: required, 1-100 characters after stripping
    ("name", ""),
    ("name", "   "),
    ("name", "\t\n"),
    ("name", "x" * 101),
    ("name", None),
    ("name", 123),
    # category: TOP, BOTTOM, SHOES or OUTERWEAR (any case)
    ("category", "HAT"),
    ("category", ""),
    ("category", "   "),
    ("category", 1),
    ("category", None),
    # pattern
    ("pattern", "CHECKERED"),
    ("pattern", ""),
    ("pattern", None),
    # primary_color: free text, 1-32 characters after stripping
    ("primary_color", ""),
    ("primary_color", "   "),
    ("primary_color", "x" * 33),
    ("primary_color", None),
    # formality and warmth: strict integers from 1 to 10
    ("formality", 0),
    ("formality", 11),
    ("formality", -3),
    ("formality", 5.5),
    ("formality", 5.0),
    ("formality", "5"),
    ("formality", True),
    ("formality", None),
    ("warmth", 0),
    ("warmth", 11),
    ("warmth", 7.5),
    ("warmth", 7.0),
    ("warmth", "7"),
    ("warmth", False),
    # waterproof: strict boolean
    ("waterproof", "yes"),
    ("waterproof", "true"),
    ("waterproof", "false"),
    ("waterproof", 1),
    ("waterproof", 0),
    ("waterproof", None),
    # notes: optional, at most 500 characters
    ("notes", "x" * 501),
    ("notes", 5),
]


def _backend(name):
    return importlib.import_module(f"backend.{name}")


def _user(client, email):
    user = register_user(client, email=email)
    return user, auth_headers(client, email, "Pass1234!")


@pytest.fixture
def owner(client):
    user, headers = _user(client, "owner@example.com")
    return user, headers


@pytest.fixture
def other(client):
    user, headers = _user(client, "other@example.com")
    return user, headers


def _assert_field_error(response, field):
    assert response.status_code == 422, response.text
    locations = [tuple(error["loc"]) for error in response.json()["detail"]]
    assert ("body", field) in locations, locations


def _insert_legacy_item(user_id, **values):
    """Insert a row directly, bypassing the API, as data stored before validation existed."""
    row = {
        "user_id": user_id,
        "name": "Legacy",
        "category": "top",
        "primary_color": "navy",
        "pattern": "checked",
        "formality": 15,
        "warmth": 0,
        "waterproof": False,
        "status": "CLEAN",
        "created_at": datetime.datetime(2026, 10, 1),
        **values,
    }
    columns = ", ".join(row)
    params = ", ".join(f":{name}" for name in row)
    with _backend("db").engine.begin() as connection:
        connection.execute(text(f"INSERT INTO clothing_items ({columns}) VALUES ({params})"), row)
        return connection.execute(text("SELECT max(id) FROM clothing_items")).scalar_one()


# ---------------------------------------------------------------------------
# GET /items/{id}
# ---------------------------------------------------------------------------


def test_get_owned_item(client, owner):
    user, headers = owner
    created = create_item(client, headers, {**ITEM, "notes": "favorite"})

    response = client.get(f"/items/{created['id']}", headers=headers)

    assert response.status_code == 200
    assert response.json() == created
    assert response.json()["user_id"] == user["id"]


def test_get_item_includes_uploaded_image(client, owner):
    _, headers = owner
    item_id = create_item(client, headers, ITEM)["id"]
    from test_images import make_image  # local import: test_images configures image storage per test

    uploaded = client.post(
        f"/items/{item_id}/image", files={"file": ("a.jpg", make_image(), "image/jpeg")}, headers=headers
    )
    assert uploaded.status_code == 200, uploaded.text

    item = client.get(f"/items/{item_id}", headers=headers).json()
    assert item["image_uri"] == uploaded.json()["image_uri"]
    assert client.get(item["image_uri"], headers=headers).status_code == 200


def test_get_nonexistent_item_returns_404(client, owner):
    _, headers = owner
    response = client.get("/items/999999", headers=headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Item not found"}


def test_get_other_users_item_returns_404(client, owner, other):
    _, owner_headers = owner
    _, other_headers = other
    item_id = create_item(client, owner_headers, ITEM)["id"]

    response = client.get(f"/items/{item_id}", headers=other_headers)

    assert response.status_code == 404
    assert response.json() == {"detail": "Item not found"}


def test_get_item_requires_authentication(client, owner):
    _, headers = owner
    item_id = create_item(client, headers, ITEM)["id"]
    assert client.get(f"/items/{item_id}").status_code == 401


def test_get_item_route_does_not_capture_outfit_generation(client, owner):
    _, headers = owner
    top = create_item(client, headers, {**ITEM, "name": "Top", "category": "TOP"})
    bottom = create_item(client, headers, {**ITEM, "name": "Bottom", "category": "BOTTOM"})
    shoes = create_item(client, headers, {**ITEM, "name": "Shoes", "category": "SHOES"})

    response = client.get("/items/outfits", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()[0]["item_ids"] == [top["id"], bottom["id"], shoes["id"]]


def test_non_numeric_item_id_does_not_reach_get_item(client, owner):
    _, headers = owner
    # The single-item GET only matches digits. /items/abc still matches the (untyped) PUT and
    # DELETE routes, so the response is 405, exactly as before GET /items/{id} existed.
    assert client.get("/items/abc", headers=headers).status_code == 405


# ---------------------------------------------------------------------------
# Input validation (POST and PUT share the same rules)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("field,value", INVALID_VALUES)
def test_create_rejects_invalid_values(client, owner, field, value):
    _, headers = owner
    response = client.post("/items", json={**ITEM, field: value}, headers=headers)
    _assert_field_error(response, field)
    assert client.get("/items", headers=headers).json() == [], "nothing is stored"


@pytest.mark.parametrize("field,value", INVALID_VALUES)
def test_update_rejects_invalid_values_and_leaves_item_unchanged(client, owner, field, value):
    _, headers = owner
    created = create_item(client, headers, {**ITEM, "notes": "original"})

    # A valid change to another field must not be applied either.
    other_field = {"name": "Renamed"} if field != "name" else {"primary_color": "Red"}
    response = client.put(f"/items/{created['id']}", json={**ITEM, **other_field, field: value}, headers=headers)

    _assert_field_error(response, field)
    assert client.get(f"/items/{created['id']}", headers=headers).json() == created


@pytest.mark.parametrize("missing", ["name", "category", "primary_color"])
def test_required_fields(client, owner, missing):
    _, headers = owner
    payload = {key: value for key, value in ITEM.items() if key != missing}
    _assert_field_error(client.post("/items", json=payload, headers=headers), missing)


def test_validation_reports_every_invalid_field(client, owner):
    _, headers = owner
    response = client.post(
        "/items",
        json={"name": " ", "category": "HAT", "primary_color": "", "formality": 0, "warmth": "5", "waterproof": "no"},
        headers=headers,
    )
    assert response.status_code == 422
    fields = {error["loc"][-1] for error in response.json()["detail"]}
    assert fields == {"name", "category", "primary_color", "formality", "warmth", "waterproof"}
    for error in response.json()["detail"]:
        assert {"loc", "msg", "type"} <= error.keys()


def test_defaults_for_optional_fields(client, owner):
    _, headers = owner
    item = create_item(client, headers, ITEM)
    assert item["pattern"] == "SOLID"
    assert item["formality"] == 5
    assert item["warmth"] == 5
    assert item["waterproof"] is False
    assert item["notes"] is None
    assert item["status"] == "CLEAN"
    assert item["image_uri"] is None


def test_boundary_values_are_accepted(client, owner):
    _, headers = owner
    for formality, warmth in [(1, 10), (10, 1)]:
        item = create_item(
            client,
            headers,
            {
                "name": "n" * 100,
                "category": "SHOES",
                "primary_color": "c" * 32,
                "notes": "z" * 500,
                "formality": formality,
                "warmth": warmth,
                "waterproof": True,
            },
        )
        assert (item["formality"], item["warmth"], item["waterproof"]) == (formality, warmth, True)
        assert len(item["name"]) == 100 and len(item["primary_color"]) == 32 and len(item["notes"]) == 500


def test_input_is_normalized(client, owner):
    _, headers = owner
    item = create_item(
        client,
        headers,
        {
            "name": "  Rain Jacket  ",
            "category": " outerwear ",
            "primary_color": "  Navy Blue ",
            "pattern": "Plaid",
            "notes": "  keep dry  ",
        },
    )
    assert item["name"] == "Rain Jacket"
    assert item["category"] == "OUTERWEAR"
    assert item["pattern"] == "PLAID"
    assert item["primary_color"] == "Navy Blue", "color keeps its case: its format is decided in #11"
    assert item["notes"] == "keep dry"


@pytest.mark.parametrize("color", ["Blue", "#2f6fed", "#2F6FED", "light grey", "Off-White"])
def test_color_is_stored_as_sent(client, owner, color):
    _, headers = owner
    assert create_item(client, headers, {**ITEM, "primary_color": color})["primary_color"] == color


def test_blank_notes_are_stored_as_null(client, owner):
    _, headers = owner
    assert create_item(client, headers, {**ITEM, "notes": "   "})["notes"] is None
    assert create_item(client, headers, {**ITEM, "notes": ""})["notes"] is None


# ---------------------------------------------------------------------------
# Android compatibility
# ---------------------------------------------------------------------------


def test_android_create_and_update_payloads_are_accepted(client, owner):
    _, headers = owner
    response = client.post("/items", json=ANDROID_ITEM, headers=headers)
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["id"] != 0, "the client-sent id is ignored"
    assert item["primary_color"] == "Blue"
    assert item["image_uri"] is None, "the device-local imageUri is ignored"

    edited = {**ANDROID_ITEM, "id": item["id"], "name": "Striped Tee", "formality": 10, "warmth": 1}
    response = client.put(f"/items/{item['id']}", json=edited, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Striped Tee"
    assert (response.json()["formality"], response.json()["warmth"]) == (10, 1)


def test_every_android_category_and_pattern_is_accepted(client, owner):
    _, headers = owner
    for category in ANDROID_CATEGORIES:
        for pattern in ANDROID_PATTERNS:
            response = client.post(
                "/items", json={**ANDROID_ITEM, "category": category, "pattern": pattern}, headers=headers
            )
            assert response.status_code == 201, (category, pattern, response.text)


def test_android_sent_status_does_not_change_item_status(client, owner):
    _, headers = owner
    item_id = create_item(client, headers, ANDROID_ITEM)["id"]
    assert client.post(f"/items/{item_id}/dirty", headers=headers).status_code == 200

    # Editing from the app always sends "status": "CLEAN"; that must not reset laundry state.
    response = client.put(f"/items/{item_id}", json=ANDROID_ITEM, headers=headers)

    assert response.status_code == 200
    assert response.json()["status"] == "DIRTY"


# ---------------------------------------------------------------------------
# Records stored before validation existed
# ---------------------------------------------------------------------------


def test_legacy_rows_remain_readable(client, owner):
    user, headers = owner
    legacy_id = _insert_legacy_item(user["id"])

    single = client.get(f"/items/{legacy_id}", headers=headers)
    assert single.status_code == 200, single.text
    assert single.json()["category"] == "top"
    assert single.json()["pattern"] == "checked"
    assert single.json()["formality"] == 15

    listed = client.get("/items", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [legacy_id]
    assert client.get("/items?status=CLEAN", headers=headers).json()[0]["id"] == legacy_id


def test_legacy_rows_can_be_corrected_and_deleted(client, owner):
    user, headers = owner
    legacy_id = _insert_legacy_item(user["id"])

    fixed = client.put(f"/items/{legacy_id}", json={**ITEM, "formality": 7, "warmth": 3}, headers=headers)
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["category"], fixed.json()["formality"]) == ("TOP", 7)

    assert client.delete(f"/items/{legacy_id}", headers=headers).status_code == 204


def test_ownerless_legacy_rows_are_not_visible(client, owner):
    _, headers = owner
    legacy_id = _insert_legacy_item(None)
    assert client.get(f"/items/{legacy_id}", headers=headers).status_code == 404
    assert client.get("/items", headers=headers).json() == []


# ---------------------------------------------------------------------------
# Status filter
# ---------------------------------------------------------------------------


def test_status_filter_returns_matching_items(client, owner, other):
    _, headers = owner
    _, other_headers = other
    clean_a = create_item(client, headers, {**ITEM, "name": "A"})["id"]
    clean_b = create_item(client, headers, {**ITEM, "name": "B"})["id"]
    dirty = create_item(client, headers, {**ITEM, "name": "C"})["id"]
    assert client.post(f"/items/{dirty}/dirty", headers=headers).status_code == 200
    create_item(client, other_headers, {**ITEM, "name": "Other user's"})

    def ids(query):
        response = client.get(f"/items{query}", headers=headers)
        assert response.status_code == 200, response.text
        return sorted(item["id"] for item in response.json())

    assert ids("") == sorted([clean_a, clean_b, dirty])
    assert ids("?status=CLEAN") == sorted([clean_a, clean_b])
    assert ids("?status=DIRTY") == [dirty]

    assert client.post("/items/laundry/reset", headers=headers).status_code == 200
    assert ids("?status=DIRTY") == []
    assert ids("?status=CLEAN") == sorted([clean_a, clean_b, dirty])


@pytest.mark.parametrize("value", ["clean", "Dirty", "WASHING", "", "1"])
def test_invalid_status_filter_is_rejected(client, owner, value):
    _, headers = owner
    response = client.get("/items", params={"status": value}, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"] == ["query", "status"]


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


def test_create_ignores_client_supplied_user_id(client, owner, other):
    user, headers = owner
    other_user, other_headers = other

    response = client.post("/items", json={**ITEM, "user_id": other_user["id"]}, headers=headers)

    assert response.status_code == 201
    item = response.json()
    assert item["user_id"] == user["id"]
    assert client.get(f"/items/{item['id']}", headers=headers).status_code == 200
    assert client.get(f"/items/{item['id']}", headers=other_headers).status_code == 404
    assert client.get("/items", headers=other_headers).json() == []


def test_update_cannot_transfer_ownership(client, owner, other):
    user, headers = owner
    other_user, other_headers = other
    item_id = create_item(client, headers, ITEM)["id"]

    response = client.put(f"/items/{item_id}", json={**ITEM, "user_id": other_user["id"]}, headers=headers)

    assert response.status_code == 200
    assert response.json()["user_id"] == user["id"]
    assert client.get(f"/items/{item_id}", headers=other_headers).status_code == 404
    assert client.get(f"/items/{item_id}", headers=headers).status_code == 200


def test_user_cannot_claim_another_users_item_by_update(client, owner, other):
    _, headers = owner
    other_user, other_headers = other
    item_id = create_item(client, headers, ITEM)["id"]
    before = client.get(f"/items/{item_id}", headers=headers).json()

    response = client.put(
        f"/items/{item_id}", json={**ITEM, "name": "Mine now", "user_id": other_user["id"]}, headers=other_headers
    )

    assert response.status_code == 404
    assert client.get(f"/items/{item_id}", headers=headers).json() == before


# ---------------------------------------------------------------------------
# PUT /items/{id} and DELETE /items/{id} (carried over from #6)
# ---------------------------------------------------------------------------


def test_update_owned_item(client, owner):
    _, headers = owner
    created = create_item(client, headers, ITEM)
    payload = {
        "name": "Rain Shell",
        "category": "OUTERWEAR",
        "primary_color": "Yellow",
        "pattern": "SOLID",
        "formality": 2,
        "warmth": 6,
        "waterproof": True,
        "notes": "hood",
    }

    response = client.put(f"/items/{created['id']}", json=payload, headers=headers)

    assert response.status_code == 200, response.text
    updated = response.json()
    assert {key: updated[key] for key in payload} == payload
    assert updated["id"] == created["id"]
    assert updated["created_at"] == created["created_at"]
    assert client.get(f"/items/{created['id']}", headers=headers).json() == updated


def test_update_nonexistent_item_returns_404(client, owner):
    _, headers = owner
    response = client.put("/items/999999", json=ITEM, headers=headers)
    assert response.status_code == 404


def test_update_other_users_item_returns_404_and_changes_nothing(client, owner, other):
    _, headers = owner
    _, other_headers = other
    created = create_item(client, headers, ITEM)

    response = client.put(f"/items/{created['id']}", json={**ITEM, "name": "Hijacked"}, headers=other_headers)

    assert response.status_code == 404
    assert client.get(f"/items/{created['id']}", headers=headers).json() == created


def test_delete_owned_item_returns_204_with_empty_body(client, owner):
    _, headers = owner
    item_id = create_item(client, headers, ITEM)["id"]
    kept_id = create_item(client, headers, {**ITEM, "name": "Kept"})["id"]

    response = client.delete(f"/items/{item_id}", headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/items/{item_id}", headers=headers).status_code == 404
    assert [item["id"] for item in client.get("/items", headers=headers).json()] == [kept_id]


def test_delete_nonexistent_item_returns_404(client, owner):
    _, headers = owner
    response = client.delete("/items/999999", headers=headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Item not found"}


def test_delete_other_users_item_returns_404_and_keeps_it(client, owner, other):
    _, headers = owner
    _, other_headers = other
    created = create_item(client, headers, ITEM)

    response = client.delete(f"/items/{created['id']}", headers=other_headers)

    assert response.status_code == 404
    assert client.get(f"/items/{created['id']}", headers=headers).json() == created


def test_create_returns_201(client, owner):
    _, headers = owner
    response = client.post("/items", json=ITEM, headers=headers)
    assert response.status_code == 201
    assert client.get(f"/items/{response.json()['id']}", headers=headers).json() == response.json()


def test_item_routes_require_authentication(client, owner):
    _, headers = owner
    item_id = create_item(client, headers, ITEM)["id"]
    assert client.post("/items", json=ITEM).status_code == 401
    assert client.put(f"/items/{item_id}", json=ITEM).status_code == 401
    assert client.delete(f"/items/{item_id}").status_code == 401
    assert client.get("/items?status=CLEAN").status_code == 401
