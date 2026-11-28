"""Older wardrobe rows with NULL in nullable columns (#15, phase 1).

clothing_items allows NULL in pattern, formality, warmth, waterproof, status and created_at
(initial migration), while item responses used to require values, so such rows made every
endpoint returning them fail with 500. Responses now use the existing defaults for pattern,
formality, warmth and waterproof, and return null for status and created_at. Stored rows are
never changed by reading them. Runs on SQLite and on PostgreSQL (TEST_POSTGRES_URL).
"""

import datetime
import importlib
import itertools

import pytest
import sqlalchemy as sa

from test_api import client  # noqa: F401  (used by the `api` fixture)
from test_outfit_integrity import api, login, pg_url  # noqa: F401

NULLABLE = ["pattern", "formality", "warmth", "waterproof", "status", "created_at"]
EXPECTED = {"pattern": "SOLID", "formality": 5, "warmth": 5, "waterproof": False, "status": None, "created_at": None}
STORED = {"pattern": "PLAID", "formality": 8, "warmth": 2, "waterproof": True, "status": "CLEAN",
          "created_at": datetime.datetime(2026, 10, 1, 12, 0, 0)}
CASES = [[column] for column in NULLABLE] + [
    ["pattern", "formality"], ["status", "created_at"], ["warmth", "waterproof", "status"], NULLABLE,
]


def backend(name):
    return importlib.import_module(f"backend.{name}")


def user_id(api, headers):
    return api.get("/auth/me", headers=headers).json()["id"]


def insert_legacy(owner, nulls, name="Legacy", category="TOP"):
    """Insert a row directly, as data written before validation existed, with the given NULLs."""
    values = {"user_id": owner, "name": name, "category": category, "primary_color": "black",
              **{column: (None if column in nulls else STORED[column]) for column in NULLABLE}}
    columns = ", ".join(values)
    params = ", ".join(f":{column}" for column in values)
    with backend("db").engine.begin() as connection:
        connection.execute(sa.text(f"INSERT INTO clothing_items ({columns}) VALUES ({params})"), values)
        return connection.execute(sa.text("SELECT max(id) FROM clothing_items")).scalar_one()


def stored_row(item_id):
    with backend("db").engine.connect() as connection:
        row = connection.execute(
            sa.text(f"SELECT {', '.join(NULLABLE)} FROM clothing_items WHERE id = :id"), {"id": item_id}
        ).mappings().one()
    return dict(row)


def expected_response(nulls):
    return {column: (EXPECTED[column] if column in nulls else STORED[column]) for column in NULLABLE}


def response_values(item):
    values = {column: item[column] for column in NULLABLE}
    if values["created_at"] is not None:
        values["created_at"] = datetime.datetime.fromisoformat(values["created_at"])
    return values


@pytest.mark.parametrize("nulls", CASES, ids=["+".join(case) if len(case) < 6 else "all" for case in CASES])
def test_read_endpoints_return_defaults_without_changing_the_row(api, nulls):
    headers = login(api, "owner@example.com")
    item = insert_legacy(user_id(api, headers), nulls)
    outfit = api.post("/outfits", json={"outfit_name": "With legacy item", "item_ids": [item]}, headers=headers)
    assert outfit.status_code == 201, outfit.text
    stored_before = stored_row(item)

    listed = api.get("/items", headers=headers)
    single = api.get(f"/items/{item}", headers=headers)
    detail = api.get(f"/outfits/{outfit.json()['id']}", headers=headers)

    for response in (listed, single, detail):
        assert response.status_code == 200, response.text
    for body in (listed.json()[0], single.json(), detail.json()["items"][0]):
        assert response_values(body) == expected_response(nulls)
        assert "status" in body and "created_at" in body, "null fields are sent as explicit JSON null"
    assert stored_row(item) == stored_before, "reading must not write the defaults back"


@pytest.mark.parametrize("nulls", [["status", "created_at"], NULLABLE], ids=["status+created_at", "all"])
def test_update_and_laundry_endpoints_on_legacy_rows(api, nulls):
    headers = login(api, "owner@example.com")
    item = insert_legacy(user_id(api, headers), nulls)

    updated = api.put(f"/items/{item}", json={"name": "Updated", "category": "TOP", "primary_color": "navy"}, headers=headers)
    assert updated.status_code == 200, updated.text
    # PUT writes the request's values and defaults for the editable fields; status and created_at
    # aren't editable, so they stay unknown.
    assert {k: updated.json()[k] for k in ("pattern", "formality", "warmth", "waterproof")} == \
        {"pattern": "SOLID", "formality": 5, "warmth": 5, "waterproof": False}
    expected_status = None if "status" in nulls else "CLEAN"
    assert updated.json()["status"] == expected_status and updated.json()["created_at"] is None
    assert stored_row(item)["status"] == expected_status and stored_row(item)["created_at"] is None

    dirty = api.post(f"/items/{item}/dirty", headers=headers)
    assert dirty.status_code == 200 and dirty.json()["status"] == "DIRTY", dirty.text
    clean = api.post(f"/items/{item}/clean", headers=headers)
    assert clean.status_code == 200 and clean.json()["status"] == "CLEAN", clean.text
    assert clean.json()["created_at"] is None


def test_null_status_is_not_clean_for_filters_and_generation(api):
    headers = login(api, "owner@example.com")
    owner = user_id(api, headers)
    top = insert_legacy(owner, ["status"], name="Unknown-status top", category="TOP")
    insert_legacy(owner, [], name="Bottom", category="BOTTOM")
    insert_legacy(owner, [], name="Shoes", category="SHOES")

    assert top not in [i["id"] for i in api.get("/items?status=CLEAN", headers=headers).json()]
    assert top not in [i["id"] for i in api.get("/items?status=DIRTY", headers=headers).json()]
    assert [i["status"] for i in api.get("/items", headers=headers).json() if i["id"] == top] == [None]
    assert api.get("/items/outfits", headers=headers).json() == [], "unknown status isn't clean"

    assert api.post(f"/items/{top}/clean", headers=headers).status_code == 200
    generated = api.get("/items/outfits", headers=headers).json()
    assert len(generated) == 1 and generated[0]["top_id"] == top


def test_other_users_legacy_rows_stay_hidden(api):
    owner = login(api, "owner@example.com")
    other = login(api, "other@example.com")
    item = insert_legacy(user_id(api, owner), NULLABLE)
    assert api.get(f"/items/{item}", headers=other).status_code == 404
    assert api.get("/items", headers=other).json() == []


def test_request_validation_still_rejects_nulls(api):
    headers = login(api, "owner@example.com")
    for field in ("pattern", "formality", "warmth", "waterproof"):
        response = api.post("/items", json={"name": "x", "category": "TOP", "primary_color": "b", field: None}, headers=headers)
        assert response.status_code == 422, (field, response.text)


def test_complete_rows_are_returned_unchanged(api):
    headers = login(api, "owner@example.com")
    item = insert_legacy(user_id(api, headers), [])
    assert response_values(api.get(f"/items/{item}", headers=headers).json()) == expected_response([])


def test_response_defaults_unit():
    read = backend("schemas").ClothingItemRead
    base = {"id": 1, "user_id": 1, "name": "x", "category": "TOP", "primary_color": "black"}
    for nulls in itertools.chain.from_iterable(itertools.combinations(NULLABLE, n) for n in range(len(NULLABLE) + 1)):
        values = {column: (None if column in nulls else STORED[column]) for column in NULLABLE}
        assert {k: v for k, v in read.model_validate({**base, **values}).model_dump().items() if k in NULLABLE} \
            == expected_response(nulls)
