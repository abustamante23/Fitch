"""Clothing image upload, retrieval, replacement and deletion (issue #10)."""

import asyncio
import importlib
import io
import os
import re
import threading

import pytest
from fastapi import HTTPException
from PIL import Image

from test_api import auth_headers, build_test_client, client, create_item, register_user  # noqa: F401


def backend(name):
    """Look up a backend module lazily.

    Importing backend modules at collection time would validate the developer's environment
    (JWT secret, storage directory). The `client` fixture reloads them in place, so this always
    returns the module configured for the current test.
    """
    return importlib.import_module(f"backend.{name}")


@pytest.fixture(autouse=True)
def _isolated_image_storage(monkeypatch, tmp_path):
    monkeypatch.setenv("IMAGE_STORAGE_DIR", str(tmp_path / "images"))
    monkeypatch.delenv("IMAGE_STORAGE_REQUIRE_MOUNT", raising=False)

KEY_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")
ITEM = {"name": "Blue Tee", "category": "TOP", "primary_color": "#2F6FED"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def make_image(fmt="JPEG", size=(64, 48), color=(200, 30, 30), mode="RGB", **save_options):
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format=fmt, **save_options)
    return buffer.getvalue()


def user_headers(client, email="owner@example.com"):
    register_user(client, email=email)
    return auth_headers(client, email, "Pass1234!")


def upload(client, headers, item_id, data, filename="photo.jpg", content_type="image/jpeg"):
    return client.post(f"/items/{item_id}/image", files={"file": (filename, data, content_type)}, headers=headers)


def stored_files():
    return sorted(p.name for p in backend("images").STORAGE_DIR.iterdir())


def db_image_key(item_id):
    with backend("db").SessionLocal() as session:
        return session.get(backend("models").ClothingItem, item_id).image_key


def set_db_image_key(item_id, key):
    with backend("db").SessionLocal() as session:
        session.get(backend("models").ClothingItem, item_id).image_key = key
        session.commit()


@pytest.fixture
def owner(client):
    headers = user_headers(client)
    item = create_item(client, headers, ITEM)
    return headers, item["id"]


# --------------------------------------------------------------------------- #
# Upload and retrieval
# --------------------------------------------------------------------------- #


def test_jpeg_upload_returns_relative_uri_and_image_is_served(client, owner):
    headers, item_id = owner
    response = upload(client, headers, item_id, make_image("JPEG"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["item_id"] == item_id
    assert re.fullmatch(rf"/items/{item_id}/image\?v=[0-9a-f]{{8}}", body["image_uri"])

    image = client.get(body["image_uri"], headers=headers)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/jpeg"
    assert image.headers["cache-control"].startswith("private")
    assert image.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(image.content)).format == "JPEG"

    listed = client.get("/items", headers=headers).json()
    assert listed[0]["image_uri"] == body["image_uri"]
    assert "image_key" not in listed[0], "the storage key is internal and must not be exposed"


@pytest.mark.parametrize(
    "fmt,content_type,mode,color",
    [("PNG", "image/png", "RGBA", (10, 200, 10, 128)), ("WEBP", "image/webp", "RGB", (10, 10, 200))],
)
def test_png_and_webp_uploads(client, owner, fmt, content_type, mode, color):
    headers, item_id = owner
    response = upload(client, headers, item_id, make_image(fmt, mode=mode, color=color), "x.img", content_type)
    assert response.status_code == 200, response.text

    image = client.get(response.json()["image_uri"], headers=headers)
    assert image.status_code == 200
    assert image.headers["content-type"] == content_type
    decoded = Image.open(io.BytesIO(image.content))
    assert decoded.format == fmt
    if mode == "RGBA":
        assert decoded.mode == "RGBA", "transparency must survive normalization"


def test_format_is_detected_from_content_not_filename_or_header(client, owner):
    headers, item_id = owner
    response = upload(client, headers, item_id, make_image("PNG"), filename="photo.jpg", content_type="image/jpeg")
    assert response.status_code == 200
    (stored,) = stored_files()
    assert stored.endswith(".png")
    assert client.get(response.json()["image_uri"], headers=headers).headers["content-type"] == "image/png"


def test_filenames_are_server_generated_uuids(client, owner):
    headers, item_id = owner
    response = upload(client, headers, item_id, make_image(), filename="../../../etc/evil name.jpg")
    assert response.status_code == 200
    (stored,) = stored_files()
    assert KEY_RE.fullmatch(stored)
    assert db_image_key(item_id) == stored, "the database stores only the storage key"
    assert "evil" not in response.text
    assert not any(backend("images").STORAGE_DIR.parent.rglob("evil*"))


@pytest.mark.parametrize(
    "data,filename,content_type",
    [
        (make_image("GIF", mode="P", color=1), "anim.gif", "image/gif"),
        (make_image("BMP"), "photo.bmp", "image/bmp"),
        (b"just some text, not an image", "photo.jpg", "image/jpeg"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "photo.svg", "image/svg+xml"),
        (b"", "empty.jpg", "image/jpeg"),
    ],
)
def test_unsupported_files_are_rejected(client, owner, data, filename, content_type):
    headers, item_id = owner
    response = upload(client, headers, item_id, data, filename, content_type)
    assert response.status_code == 415, response.text
    assert stored_files() == []
    assert db_image_key(item_id) is None


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_corrupted_images_are_rejected(client, owner, fmt):
    headers, item_id = owner
    valid = make_image(fmt, size=(400, 300), color=(1, 2, 3))
    truncated = valid[: len(valid) // 2]
    response = upload(client, headers, item_id, truncated)
    assert response.status_code == 415, response.text
    assert stored_files() == []


def test_garbage_after_valid_signature_is_rejected(client, owner):
    headers, item_id = owner
    response = upload(client, headers, item_id, b"\x89PNG\r\n\x1a\n" + b"\x00" * 200, "x.png", "image/png")
    assert response.status_code == 415
    assert stored_files() == []


def test_oversized_upload_is_rejected_by_the_endpoint(client, owner, monkeypatch):
    headers, item_id = owner
    monkeypatch.setattr(backend("images"), "MAX_UPLOAD_BYTES", 1000)
    data = make_noise_png(100)  # random pixels do not compress, so this is ~30 KB
    assert 1000 < len(data) < 1000 + backend("images").MULTIPART_OVERHEAD_BYTES  # passes the middleware
    response = upload(client, headers, item_id, data, "big.png", "image/png")
    assert response.status_code == 413, response.text
    assert stored_files() == []


def test_oversized_upload_is_rejected_before_the_body_is_read(client, owner, monkeypatch):
    headers, item_id = owner
    monkeypatch.setattr(backend("images"), "MAX_UPLOAD_BYTES", 1000)
    data = b"\xff\xd8" + b"\x00" * (backend("images").MULTIPART_OVERHEAD_BYTES + 5000)
    response = upload(client, headers, item_id, data)
    assert response.status_code == 413
    assert "maximum upload size" in response.json()["detail"]
    assert stored_files() == []


def test_size_limit_does_not_trust_content_length(monkeypatch):
    """A body larger than its declared Content-Length (or with none) is cut off while streaming."""
    monkeypatch.setattr(backend("images"), "MAX_UPLOAD_BYTES", 1000)
    chunks = [b"x" * 40_000, b"x" * 40_000, b"x" * 40_000]

    async def app(scope, receive, send):
        while (await receive()).get("more_body"):
            pass

    async def receive():
        body = chunks.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(chunks)}

    async def send(message):
        raise AssertionError("no response expected")

    scope = {"type": "http", "method": "POST", "path": "/items/1/image", "headers": [(b"content-length", b"10")]}
    middleware = backend("images").UploadSizeLimitMiddleware(app)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(middleware(scope, receive, send))
    assert exc_info.value.status_code == 413


def test_decompression_bomb_is_rejected(client, owner):
    headers, item_id = owner
    bomb = make_image("PNG", size=(10_000, 6_000), mode="1", color=0)  # 60 MP, only a few KB on disk
    assert len(bomb) < 100_000
    response = upload(client, headers, item_id, bomb, "bomb.png", "image/png")
    assert response.status_code == 413
    assert stored_files() == []


def test_exif_and_gps_metadata_are_removed_and_orientation_applied(client, owner):
    headers, item_id = owner
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise
    exif[0x010F] = "PhoneMaker"
    exif[0x8825] = {1: "N", 2: (28.0, 36.0, 0.0), 3: "W", 4: (81.0, 12.0, 0.0)}  # GPS info
    data = make_image("JPEG", size=(80, 40), exif=exif.tobytes())
    assert Image.open(io.BytesIO(data)).getexif().get(0x0112) == 6

    response = upload(client, headers, item_id, data)
    assert response.status_code == 200
    stored = Image.open(io.BytesIO(client.get(response.json()["image_uri"], headers=headers).content))
    assert stored.size == (40, 80), "EXIF orientation must be applied to the pixels"
    assert len(stored.getexif()) == 0
    assert "exif" not in stored.info
    assert b"PhoneMaker" not in (backend("images").STORAGE_DIR / stored_files()[0]).read_bytes()


def test_large_images_are_downscaled(client, owner):
    headers, item_id = owner
    response = upload(client, headers, item_id, make_image("JPEG", size=(3000, 1500)))
    assert response.status_code == 200
    stored = Image.open(io.BytesIO(client.get(response.json()["image_uri"], headers=headers).content))
    assert stored.size == (2048, 1024)


def test_etag_allows_conditional_requests(client, owner):
    headers, item_id = owner
    uri = upload(client, headers, item_id, make_image()).json()["image_uri"]
    first = client.get(uri, headers=headers)
    etag = first.headers["etag"]
    second = client.get(uri, headers={**headers, "If-None-Match": etag})
    assert second.status_code == 304
    assert second.content == b""


# --------------------------------------------------------------------------- #
# Authentication and ownership
# --------------------------------------------------------------------------- #


def test_image_endpoints_require_authentication(client, owner):
    headers, item_id = owner
    upload(client, headers, item_id, make_image())
    assert upload(client, {}, item_id, make_image()).status_code == 401
    assert client.get(f"/items/{item_id}/image").status_code == 401
    assert client.delete(f"/items/{item_id}/image").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.get(f"/items/{item_id}/image", headers=bad).status_code == 401
    assert len(stored_files()) == 1


def test_users_cannot_access_other_users_images(client, owner):
    headers, item_id = owner
    original = upload(client, headers, item_id, make_image(color=(1, 1, 1))).json()["image_uri"]
    original_bytes = client.get(original, headers=headers).content

    other = user_headers(client, email="other@example.com")
    assert client.get(original, headers=other).status_code == 404
    assert upload(client, other, item_id, make_image(color=(9, 9, 9))).status_code == 404
    assert client.delete(f"/items/{item_id}/image", headers=other).status_code == 404

    assert client.get(original, headers=headers).content == original_bytes
    assert len(stored_files()) == 1


def test_upload_to_missing_item_writes_no_file(client):
    headers = user_headers(client)
    assert upload(client, headers, 9999, make_image()).status_code == 404
    assert stored_files() == []


def test_client_supplied_image_uri_is_ignored(client):
    headers = user_headers(client)
    created = client.post("/items", json={**ITEM, "image_uri": "../../etc/passwd"}, headers=headers)
    assert created.status_code == 200
    assert created.json()["image_uri"] is None
    item_id = created.json()["id"]

    uri = upload(client, headers, item_id, make_image()).json()["image_uri"]
    updated = client.put(f"/items/{item_id}", json={**ITEM, "image_uri": "/somewhere/else.jpg"}, headers=headers)
    assert updated.status_code == 200
    assert updated.json()["image_uri"] == uri, "editing an item keeps its image"


def test_image_uri_is_included_in_outfit_details(client, owner):
    headers, item_id = owner
    uri = upload(client, headers, item_id, make_image()).json()["image_uri"]
    outfit = client.post("/outfits", json={"outfit_name": "Look", "item_ids": [item_id]}, headers=headers).json()
    detail = client.get(f"/outfits/{outfit['id']}", headers=headers).json()
    assert detail["items"][0]["image_uri"] == uri


# --------------------------------------------------------------------------- #
# Replacement, deletion, cleanup and persistence
# --------------------------------------------------------------------------- #


def test_replacing_an_image_removes_the_old_file(client, owner):
    headers, item_id = owner
    first = upload(client, headers, item_id, make_image(color=(255, 0, 0))).json()["image_uri"]
    first_key = db_image_key(item_id)
    second = upload(client, headers, item_id, make_image("PNG", color=(0, 255, 0))).json()["image_uri"]

    assert second != first, "a replaced image gets a new URL so cached copies are not reused"
    assert stored_files() == [db_image_key(item_id)]
    assert first_key not in stored_files()
    served = Image.open(io.BytesIO(client.get(second, headers=headers).content))
    assert served.format == "PNG"


def test_deleting_an_image_keeps_the_item(client, owner):
    headers, item_id = owner
    upload(client, headers, item_id, make_image())
    response = client.delete(f"/items/{item_id}/image", headers=headers)
    assert response.status_code == 204
    assert stored_files() == []
    assert db_image_key(item_id) is None
    assert client.get(f"/items/{item_id}/image", headers=headers).status_code == 404

    (item,) = client.get("/items", headers=headers).json()
    assert item["id"] == item_id and item["image_uri"] is None
    assert client.delete(f"/items/{item_id}/image", headers=headers).status_code == 404


def test_deleting_an_item_deletes_its_image(client, owner):
    headers, item_id = owner
    other_item = create_item(client, headers, {**ITEM, "name": "Other"})["id"]
    upload(client, headers, item_id, make_image())
    upload(client, headers, other_item, make_image())
    kept = db_image_key(other_item)

    assert client.delete(f"/items/{item_id}", headers=headers).status_code == 200
    assert stored_files() == [kept]


def test_missing_file_returns_404(client, owner):
    headers, item_id = owner
    uri = upload(client, headers, item_id, make_image()).json()["image_uri"]
    (backend("images").STORAGE_DIR / db_image_key(item_id)).unlink()
    assert client.get(uri, headers=headers).status_code == 404


@pytest.mark.parametrize(
    "bad_key", ["../secret.jpg", "..\\secret.jpg", "/etc/passwd", "abc.jpg", "0" * 32 + ".gif", "0" * 32 + ".jpg/.."]
)
def test_invalid_storage_keys_never_reach_the_filesystem(client, owner, bad_key):
    headers, item_id = owner
    secret = backend("images").STORAGE_DIR.parent / "secret.jpg"
    secret.write_bytes(make_image())
    set_db_image_key(item_id, bad_key)

    assert client.get(f"/items/{item_id}/image", headers=headers).status_code == 404
    with pytest.raises(ValueError):
        backend("images").path_for(bad_key)
    assert backend("images").delete_image(bad_key) is False
    assert secret.exists()


def test_failed_commit_removes_the_new_file_and_keeps_the_current_image(client, owner, monkeypatch):
    headers, item_id = owner
    uri = upload(client, headers, item_id, make_image(color=(5, 5, 5))).json()["image_uri"]
    current_key = db_image_key(item_id)
    current_bytes = client.get(uri, headers=headers).content

    def failing_commit(self):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(backend("routes_items").Session, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        upload(client, headers, item_id, make_image(color=(250, 250, 250)))
    monkeypatch.undo()

    assert stored_files() == [current_key]
    assert db_image_key(item_id) == current_key
    assert client.get(uri, headers=headers).content == current_bytes


def test_item_deleted_during_upload_leaves_no_file(client, owner, monkeypatch):
    headers, item_id = owner
    original_save = backend("images").save_image

    def save_then_delete_item(data, extension):
        key = original_save(data, extension)
        with backend("db").SessionLocal() as session:
            session.delete(session.get(backend("models").ClothingItem, item_id))
            session.commit()
        return key

    monkeypatch.setattr(backend("images"), "save_image", save_then_delete_item)
    assert upload(client, headers, item_id, make_image()).status_code == 404
    assert stored_files() == []


def test_concurrent_uploads_keep_one_valid_reference_and_no_orphans(client, owner):
    headers, item_id = owner
    upload(client, headers, item_id, make_image(color=(0, 0, 0)))
    results = []
    barrier = threading.Barrier(6)

    def worker(index):
        barrier.wait()
        response = upload(client, headers, item_id, make_image(size=(300, 200), color=(index * 40, 10, 10)))
        results.append(response.status_code)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert set(results) <= {200, 409}, results
    assert 200 in results
    key = db_image_key(item_id)
    assert stored_files() == [key], "exactly the referenced file remains: no orphans, current file intact"
    assert client.get(f"/items/{item_id}/image", headers=headers).status_code == 200


def test_images_persist_across_an_api_restart(client, owner):
    headers, item_id = owner
    uri = upload(client, headers, item_id, make_image(color=(12, 34, 56))).json()["image_uri"]
    before = client.get(uri, headers=headers).content

    restarted = build_test_client()  # Reloads every backend module from the same environment.
    fresh_headers = auth_headers(restarted, "owner@example.com", "Pass1234!")
    after = restarted.get(uri, headers=fresh_headers)
    assert after.status_code == 200
    assert after.content == before


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #


def test_storage_must_be_a_mounted_volume_when_required(tmp_path):
    settings = backend("images").ImageSettings(storage_dir=tmp_path / "images", max_upload_bytes=1000, require_mount=True)
    with pytest.raises(backend("images").ImageConfigError, match="not a mounted volume"):
        backend("images").prepare_storage_dir(settings)


def test_storage_directory_is_created_when_mount_not_required(tmp_path):
    settings = backend("images").ImageSettings(storage_dir=tmp_path / "a" / "b", max_upload_bytes=1000, require_mount=False)
    assert backend("images").prepare_storage_dir(settings).is_dir()


@pytest.mark.parametrize(
    "env,message",
    [
        ({"MAX_IMAGE_UPLOAD_BYTES": "lots"}, "whole number"),
        ({"MAX_IMAGE_UPLOAD_BYTES": "0"}, "between"),
        ({"MAX_IMAGE_UPLOAD_BYTES": str(100 * 1024 * 1024)}, "between"),
        ({"IMAGE_STORAGE_REQUIRE_MOUNT": "maybe"}, "true or false"),
    ],
)
def test_invalid_image_settings_are_rejected(env, message):
    with pytest.raises(backend("images").ImageConfigError, match=message):
        backend("images").load_image_settings(env)


def test_default_image_settings():
    settings = backend("images").load_image_settings({})
    assert settings.max_upload_bytes == 5 * 1024 * 1024
    assert settings.require_mount is False
    assert settings.storage_dir == backend("images").DEFAULT_STORAGE_DIR


def make_noise_png(side):
    buffer = io.BytesIO()
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(buffer, format="PNG")
    return buffer.getvalue()
