import importlib
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

# Generated per test run so no usable signing key is committed to the repository.
TEST_JWT_SECRET = secrets.token_urlsafe(48)


@pytest.fixture
def client(monkeypatch, tmp_path):
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    # Each test gets its own image storage directory; nothing is written into the repository.
    monkeypatch.setenv("IMAGE_STORAGE_DIR", str(tmp_path / "images"))
    monkeypatch.delenv("IMAGE_STORAGE_REQUIRE_MOUNT", raising=False)
    monkeypatch.delenv("MAX_IMAGE_UPLOAD_BYTES", raising=False)

    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],  # this interpreter, not whichever "python" is found first
        check=True,
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
        capture_output=True,
        text=True,
    )

    return build_test_client()


def build_test_client():
    """(Re)load the backend from the current environment and return a fresh client.

    Calling it again within a test simulates an API restart against the same database and
    image directory.
    """
    import backend.auth as auth_module
    import backend.db as db_module
    import backend.image_cleanup as image_cleanup_module
    import backend.images as images_module
    import backend.main as main_module
    import backend.models as models_module
    import backend.routes_auth as routes_auth_module
    import backend.routes_items as routes_items_module
    import backend.routes_outfits as routes_outfits_module

    for module in [
        db_module,
        models_module,
        auth_module,
        images_module,
        image_cleanup_module,
        routes_auth_module,
        routes_items_module,
        routes_outfits_module,
        main_module,
    ]:
        importlib.reload(module)

    return TestClient(main_module.app)


def register_user(client, email="user@example.com", password="Pass1234!", display_name="Test User"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def login_user(client, email, password):
    response = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth_headers(client, email, password):
    token = login_user(client, email, password)
    return {"Authorization": f"Bearer {token}"}


def create_item(client, headers, payload):
    response = client.post("/items", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def create_outfit(client, headers, name, item_ids):
    response = client.post("/outfits", json={"outfit_name": name, "item_ids": item_ids}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_register_new_user_and_login(client):
    user = register_user(client, email="user@example.com")
    assert user["email"] == "user@example.com"
    assert user["display_name"] == "Test User"
    assert "updated_at" in user
    assert "password_hash" not in user

    token = login_user(client, "user@example.com", "Pass1234!")
    assert token


def test_duplicate_email_rejected(client):
    register_user(client, email="dup@example.com")
    response = client.post(
        "/auth/register",
        json={"email": "dup@example.com", "password": "Pass1234!", "display_name": "Again"},
    )
    assert response.status_code == 409


def test_password_stored_hashed(client):
    register_user(client, email="hash@example.com")
    from backend.db import SessionLocal
    from backend.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == "hash@example.com").first()
        assert user is not None
        assert user.password_hash.startswith("$argon2")
        assert user.password_hash != "Pass1234!"
    finally:
        db.close()


def test_invalid_login_and_auth_me(client):
    register_user(client, email="me@example.com")

    response = client.post("/auth/login", json={"email": "me@example.com", "password": "WrongPass!"})
    assert response.status_code == 401

    token = login_user(client, "me@example.com", "Pass1234!")
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["email"] == "me@example.com"
    assert "updated_at" in response.json()


def test_expired_and_tampered_jwt_rejected(client):
    register_user(client, email="jwt@example.com")
    token = login_user(client, "jwt@example.com", "Pass1234!")

    expired = jwt.encode(
        {"sub": "1", "token_type": "access", "exp": datetime.now(timezone.utc) - timedelta(minutes=5)},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401


def test_change_password_authenticated_flow(client):
    register_user(client, email="pwchange@example.com")
    headers = auth_headers(client, "pwchange@example.com", "Pass1234!")

    fail_same = client.patch(
        "/auth/password",
        json={"current_password": "Pass1234!", "new_password": "Pass1234!"},
        headers=headers,
    )
    assert fail_same.status_code == 400

    fail_current = client.patch(
        "/auth/password",
        json={"current_password": "WrongPass123!", "new_password": "NewPass123!"},
        headers=headers,
    )
    assert fail_current.status_code == 401

    ok = client.patch(
        "/auth/password",
        json={"current_password": "Pass1234!", "new_password": "NewPass123!"},
        headers=headers,
    )
    assert ok.status_code == 204

    old_login = client.post("/auth/login", json={"email": "pwchange@example.com", "password": "Pass1234!"})
    assert old_login.status_code == 401

    new_login = client.post("/auth/login", json={"email": "pwchange@example.com", "password": "NewPass123!"})
    assert new_login.status_code == 200


def test_user_cannot_access_other_users_wardrobe_or_generation(client):
    register_user(client, email="usera@example.com", display_name="User A")
    register_user(client, email="userb@example.com", display_name="User B")

    headers_a = auth_headers(client, "usera@example.com", "Pass1234!")
    headers_b = auth_headers(client, "userb@example.com", "Pass1234!")

    create_item(client, headers_b, {"name": "B Top", "category": "TOP", "primary_color": "#111111"})
    create_item(client, headers_b, {"name": "B Bottom", "category": "BOTTOM", "primary_color": "#222222"})
    create_item(client, headers_b, {"name": "B Shoes", "category": "SHOES", "primary_color": "#333333"})

    assert client.get("/items", headers=headers_a).json() == []
    generated = client.get("/items/outfits", headers=headers_a)
    assert generated.status_code == 200
    assert generated.json() == []


def test_saved_outfit_workflow_and_order(client):
    register_user(client, email="owner@example.com")
    headers = auth_headers(client, "owner@example.com", "Pass1234!")

    item1 = create_item(client, headers, {"name": "Blue Tee", "category": "TOP", "primary_color": "#2F6FED"})
    item2 = create_item(client, headers, {"name": "Dark Jeans", "category": "BOTTOM", "primary_color": "#2E2E2E"})
    item3 = create_item(client, headers, {"name": "White Sneakers", "category": "SHOES", "primary_color": "#FFFFFF"})

    outfit = create_outfit(client, headers, "Casual Friday", [item1["id"], item3["id"], item2["id"]])
    assert outfit["item_ids"] == [item1["id"], item3["id"], item2["id"]]

    list_response = client.get("/outfits", headers=headers)
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1

    detail_response = client.get(f"/outfits/{outfit['id']}", headers=headers)
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["item_ids"] == [item1["id"], item3["id"], item2["id"]]
    assert [entry["id"] for entry in detail["items"]] == [item1["id"], item3["id"], item2["id"]]


def test_outfit_validation_and_partial_record_guards(client):
    register_user(client, email="guard@example.com")
    headers = auth_headers(client, "guard@example.com", "Pass1234!")

    item1 = create_item(client, headers, {"name": "Top", "category": "TOP", "primary_color": "#111111"})
    create_item(client, headers, {"name": "Bottom", "category": "BOTTOM", "primary_color": "#222222"})

    empty_response = client.post("/outfits", json={"outfit_name": "", "item_ids": []}, headers=headers)
    assert empty_response.status_code == 422

    dup_response = client.post("/outfits", json={"outfit_name": "Bad", "item_ids": [item1["id"], item1["id"]]}, headers=headers)
    assert dup_response.status_code == 400

    response = client.get("/outfits", headers=headers)
    assert response.json() == []

    register_user(client, email="other@example.com")
    other_headers = auth_headers(client, "other@example.com", "Pass1234!")
    other_item = create_item(client, other_headers, {"name": "Other Top", "category": "TOP", "primary_color": "#444444"})

    blocked = client.post("/outfits", json={"outfit_name": "Nope", "item_ids": [item1["id"], other_item["id"]]}, headers=headers)
    assert blocked.status_code == 404
    assert client.get("/outfits", headers=headers).json() == []


def test_user_cannot_modify_or_delete_other_users_outfit(client):
    register_user(client, email="u1@example.com")
    register_user(client, email="u2@example.com")
    headers_1 = auth_headers(client, "u1@example.com", "Pass1234!")
    headers_2 = auth_headers(client, "u2@example.com", "Pass1234!")

    item1 = create_item(client, headers_1, {"name": "U1 Top", "category": "TOP", "primary_color": "#111111"})
    create_item(client, headers_2, {"name": "U2 Top", "category": "TOP", "primary_color": "#222222"})

    outfit = create_outfit(client, headers_1, "Mine", [item1["id"]])
    other_response = client.get(f"/outfits/{outfit['id']}", headers=headers_2)
    assert other_response.status_code == 404

    rename = client.patch(f"/outfits/{outfit['id']}", json={"outfit_name": "Hacked"}, headers=headers_2)
    assert rename.status_code == 404

    delete = client.delete(f"/outfits/{outfit['id']}", headers=headers_2)
    assert delete.status_code == 404

    assert client.get(f"/outfits/{outfit['id']}", headers=headers_1).status_code == 200


def test_rename_and_delete_outfit_only_changes_targeted_record(client):
    register_user(client, email="owner2@example.com")
    headers = auth_headers(client, "owner2@example.com", "Pass1234!")

    item1 = create_item(client, headers, {"name": "Top A", "category": "TOP", "primary_color": "#111111"})
    item2 = create_item(client, headers, {"name": "Bottom A", "category": "BOTTOM", "primary_color": "#222222"})
    item3 = create_item(client, headers, {"name": "Shoes A", "category": "SHOES", "primary_color": "#333333"})

    outfit1 = create_outfit(client, headers, "Outfit One", [item1["id"], item2["id"], item3["id"]])
    outfit2 = create_outfit(client, headers, "Outfit Two", [item3["id"], item1["id"]])

    renamed = client.patch(f"/outfits/{outfit1['id']}", json={"outfit_name": "Renamed Outfit"}, headers=headers)
    assert renamed.status_code == 200
    assert renamed.json()["outfit_name"] == "Renamed Outfit"
    assert client.get(f"/outfits/{outfit2['id']}", headers=headers).json()["outfit_name"] == "Outfit Two"

    delete_response = client.delete(f"/outfits/{outfit1['id']}", headers=headers)
    assert delete_response.status_code == 204
    assert client.get("/outfits", headers=headers).json()[0]["outfit_name"] == "Outfit Two"

    assert client.get(f"/outfits/{outfit1['id']}", headers=headers).status_code == 404


def test_without_auth_requests_are_rejected(client):
    assert client.get("/items").status_code == 401
    assert client.get("/items/outfits").status_code == 401
    assert client.get("/outfits").status_code == 401
