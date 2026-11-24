"""The image cleanup command: python -m backend.image_cleanup (issue #10)."""

import importlib
import io
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from PIL import Image

from test_api import auth_headers, client, create_item, register_user  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[1]
ITEM = {"name": "Blue Tee", "category": "TOP", "primary_color": "#2F6FED"}
HOUR_AGO = time.time() - 3600 * 2


def backend(name):
    return importlib.import_module(f"backend.{name}")


def jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (1, 2, 3)).save(buffer, format="JPEG")
    return buffer.getvalue()


def storage():
    return backend("images").STORAGE_DIR


def make_file(name, age_seconds=None, data=b"data"):
    path = storage() / name
    path.write_bytes(data)
    if age_seconds is not None:
        stamp = time.time() - age_seconds
        os.utime(path, (stamp, stamp))
    return path


def new_key(ext="jpg"):
    return f"{uuid.uuid4().hex}.{ext}"


def run(delete=False, clear=False, min_age_minutes=60):
    out = io.StringIO()
    code = backend("image_cleanup").run(delete, clear, min_age_minutes, out=out)
    return code, out.getvalue()


def db_image_key(item_id):
    with backend("db").SessionLocal() as session:
        return session.get(backend("models").ClothingItem, item_id).image_key


@pytest.fixture
def wardrobe(client):
    """Two items with uploaded images, plus every kind of entry the command must handle."""
    register_user(client, email="owner@example.com")
    headers = auth_headers(client, "owner@example.com", "Pass1234!")
    kept_id = create_item(client, headers, ITEM)["id"]
    missing_id = create_item(client, headers, {**ITEM, "name": "Lost"})["id"]
    for item_id in (kept_id, missing_id):
        response = client.post(f"/items/{item_id}/image", files={"file": ("a.jpg", jpeg(), "image/jpeg")}, headers=headers)
        assert response.status_code == 200
    kept_key = db_image_key(kept_id)
    missing_key = db_image_key(missing_id)
    # Referenced files are old too: age alone must never make a referenced file deletable.
    for key in (kept_key, missing_key):
        os.utime(storage() / key, (HOUR_AGO, HOUR_AGO))
    (storage() / missing_key).unlink()

    entries = {
        "kept_id": kept_id,
        "kept_key": kept_key,
        "missing_id": missing_id,
        "missing_key": missing_key,
        "orphan": make_file(new_key(), age_seconds=7200).name,
        "orphan_png": make_file(new_key("png"), age_seconds=7200).name,
        "stale_temp": make_file(f".upload-{uuid.uuid4().hex}.tmp", age_seconds=7200).name,
        "recent_orphan": make_file(new_key()).name,
        "recent_temp": make_file(f".upload-{uuid.uuid4().hex}.tmp").name,
        "unrecognized": make_file("notes.txt", age_seconds=7200).name,
        "bad_name": make_file("ABC.jpg", age_seconds=7200).name,
    }
    (storage() / "lost+found").mkdir()
    return entries


def test_dry_run_reports_everything_and_changes_nothing(wardrobe):
    before = sorted(p.name for p in storage().iterdir())
    code, output = run()

    assert code == 1
    assert sorted(p.name for p in storage().iterdir()) == before
    assert db_image_key(wardrobe["missing_id"]) == wardrobe["missing_key"]
    for name in ("orphan", "orphan_png", "stale_temp", "recent_orphan", "unrecognized", "bad_name"):
        assert wardrobe[name] in output
    assert f"item {wardrobe['missing_id']}: {wardrobe['missing_key']}" in output
    assert "lost+found" in output
    assert wardrobe["kept_key"] not in output
    assert "Dry run" in output


def test_scan_classifies_entries(wardrobe):
    cleanup = backend("image_cleanup")
    with backend("db").SessionLocal() as session:
        report = cleanup.scan(session, min_age_seconds=3600)

    assert sorted(report.orphaned) == sorted([wardrobe["orphan"], wardrobe["orphan_png"]])
    assert report.stale_temp == [wardrobe["stale_temp"]]
    assert sorted(report.recent) == sorted([wardrobe["recent_orphan"], wardrobe["recent_temp"]])
    assert sorted(report.unrecognized) == sorted(["notes.txt", "ABC.jpg", "lost+found"])
    assert report.missing == [(wardrobe["missing_id"], wardrobe["missing_key"])]


def test_delete_removes_only_old_unreferenced_files(wardrobe):
    code, output = run(delete=True)
    remaining = {p.name for p in storage().iterdir()}

    for name in ("orphan", "orphan_png", "stale_temp"):
        assert wardrobe[name] not in remaining
    for name in ("kept_key", "recent_orphan", "recent_temp", "unrecognized", "bad_name"):
        assert wardrobe[name] in remaining
    assert "lost+found" in remaining
    # The missing file is still unresolved because --clear-missing was not given.
    assert code == 1
    assert db_image_key(wardrobe["missing_id"]) == wardrobe["missing_key"]
    assert "--clear-missing" in output


def test_clear_missing_clears_only_dangling_references(wardrobe, client):
    code, _ = run(delete=True, clear=True)
    assert code == 0
    assert db_image_key(wardrobe["missing_id"]) is None
    assert db_image_key(wardrobe["kept_id"]) == wardrobe["kept_key"]

    headers = auth_headers(client, "owner@example.com", "Pass1234!")
    items = {item["id"]: item for item in client.get("/items", headers=headers).json()}
    assert items[wardrobe["missing_id"]]["image_uri"] is None
    assert client.get(items[wardrobe["kept_id"]]["image_uri"], headers=headers).status_code == 200


def test_clean_storage_exits_zero(client):
    register_user(client, email="owner@example.com")
    headers = auth_headers(client, "owner@example.com", "Pass1234!")
    item_id = create_item(client, headers, ITEM)["id"]
    client.post(f"/items/{item_id}/image", files={"file": ("a.jpg", jpeg(), "image/jpeg")}, headers=headers)

    code, output = run(delete=True, clear=True, min_age_minutes=0)
    assert code == 0
    assert "nothing to fix" in output
    assert (storage() / db_image_key(item_id)).exists()


def test_grace_period_is_configurable(wardrobe):
    run(delete=True, min_age_minutes=0)
    remaining = {p.name for p in storage().iterdir()}
    assert wardrobe["recent_orphan"] not in remaining
    assert wardrobe["recent_temp"] not in remaining
    assert wardrobe["kept_key"] in remaining


def test_file_referenced_after_the_scan_is_not_deleted(wardrobe):
    cleanup = backend("image_cleanup")
    with backend("db").SessionLocal() as session:
        report = cleanup.scan(session, min_age_seconds=3600)
        assert wardrobe["orphan"] in report.orphaned

        # An upload commits a reference to the file between the scan and the delete.
        item = session.get(backend("models").ClothingItem, wardrobe["kept_id"])
        item.image_key = wardrobe["orphan"]
        session.commit()

        cleanup.delete_files(session, report, min_age_seconds=3600)

    assert (storage() / wardrobe["orphan"]).exists()
    assert wardrobe["orphan"] in report.skipped


def test_reference_replaced_after_the_scan_is_not_cleared(wardrobe):
    cleanup = backend("image_cleanup")
    with backend("db").SessionLocal() as session:
        report = cleanup.scan(session, min_age_seconds=3600)
        replacement = make_file(new_key(), data=jpeg()).name
        item = session.get(backend("models").ClothingItem, wardrobe["missing_id"])
        item.image_key = replacement
        session.commit()

        cleanup.clear_missing(session, report)

    assert db_image_key(wardrobe["missing_id"]) == replacement


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks needs extra privileges on Windows")
def test_symlinks_are_never_followed_or_deleted(client, tmp_path):
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"keep me")
    link = storage() / new_key()
    link.symlink_to(outside)
    stamp = time.time() - 7200
    os.utime(link, (stamp, stamp), follow_symlinks=False)

    code, output = run(delete=True, min_age_minutes=0)
    assert link.is_symlink()
    assert outside.read_bytes() == b"keep me"
    assert link.name in output


def test_cli_exit_codes(client, monkeypatch):
    cleanup = backend("image_cleanup")
    assert cleanup.main([]) == 0
    make_file(new_key(), age_seconds=7200)
    assert cleanup.main([]) == 1
    assert cleanup.main(["--delete"]) == 0

    def broken(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(cleanup, "run", broken)
    assert cleanup.main([]) == 2
    with pytest.raises(SystemExit) as exc_info:
        cleanup.main(["--min-age-minutes", "-1"])
    assert exc_info.value.code == 2


def test_runs_as_a_module_and_reports_config_errors(tmp_path, client):
    env = os.environ.copy()
    result = subprocess.run(
        [sys.executable, "-m", "backend.image_cleanup"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to fix" in result.stdout

    env["IMAGE_STORAGE_REQUIRE_MOUNT"] = "true"
    result = subprocess.run(
        [sys.executable, "-m", "backend.image_cleanup"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert "not a mounted volume" in result.stderr
