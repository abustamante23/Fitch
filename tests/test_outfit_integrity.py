"""Saved-outfit integrity when wardrobe items are deleted (issue #12).

Policy: deleting an item removes it from every saved outfit, the remaining items keep their
order, and outfits left with no items are deleted, all in one transaction.

Tests marked ``[sqlite]`` / ``[pg]`` run on both databases. Tests whose names end in ``_pg``
need PostgreSQL row locks and run only when TEST_POSTGRES_URL points at an empty database
(as in CI). Concurrency tests pause a request at a precise point with events and wait until
PostgreSQL reports the other request as blocked on a lock; every wait has a time limit, so a
deadlock fails the test instead of hanging the run.
"""

import importlib
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from test_api import TEST_JWT_SECRET, build_test_client, client  # noqa: F401
from test_images import make_image

REPO_ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Pass1234!"
WAIT_SECONDS = 30  # upper bound for every synchronization point
# Server-side bound on every lock wait of the app's PostgreSQL sessions in these tests (shorter
# than WAIT_SECONDS): a stuck lock fails the request instead of leaving a blocked session behind.
LOCK_TIMEOUT_MS = 20000


def backend(name):
    return importlib.import_module(f"backend.{name}")


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


def _run_alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url}
    subprocess.run([sys.executable, "-m", "alembic", *args], check=True, cwd=str(REPO_ROOT), env=env, capture_output=True)


@pytest.fixture
def pg_url(monkeypatch, tmp_path):
    """Migrated, empty PostgreSQL database for the app; emptied again afterwards."""
    url = os.getenv("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is not set")
    engine = sa.create_engine(url)
    try:
        existing_tables = sa.inspect(engine).get_table_names()
    finally:
        engine.dispose()
    if existing_tables:
        pytest.fail(
            "TEST_POSTGRES_URL must point to an empty database; found tables "
            f"{sorted(existing_tables)}. Refusing to run so existing data is never modified."
        )

    # Only the app's connections get the lock timeout. Alembic keeps the plain URL: its config
    # parser rejects the "%" that the encoded option contains.
    app_url = sa.make_url(url).update_query_dict({"options": f"-c lock_timeout={LOCK_TIMEOUT_MS}"})
    monkeypatch.setenv("DATABASE_URL", app_url.render_as_string(hide_password=False))
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    monkeypatch.setenv("IMAGE_STORAGE_DIR", str(tmp_path / "images"))
    monkeypatch.delenv("IMAGE_STORAGE_REQUIRE_MOUNT", raising=False)
    monkeypatch.delenv("MAX_IMAGE_UPLOAD_BYTES", raising=False)
    _run_alembic(url, "upgrade", "head")
    try:
        yield url
    finally:
        try:
            backend("db").engine.dispose()
        finally:
            _run_alembic(url, "downgrade", "base")
            engine = sa.create_engine(url)
            try:
                with engine.begin() as connection:
                    connection.execute(sa.text("DROP TABLE IF EXISTS alembic_version"))
            finally:
                engine.dispose()


@pytest.fixture(params=["sqlite", "pg"])
def api(request):
    """A client on SQLite or PostgreSQL that returns 500 responses instead of raising."""
    if request.param == "sqlite":
        request.getfixturevalue("client")  # migrates a fresh SQLite database and loads the app
    else:
        request.getfixturevalue("pg_url")
        build_test_client()
    return TestClient(backend("main").app, raise_server_exceptions=False)


@pytest.fixture
def pg_api(pg_url):
    build_test_client()
    with backend("db").engine.connect() as connection:
        assert connection.execute(sa.text("SHOW lock_timeout")).scalar_one() == f"{LOCK_TIMEOUT_MS // 1000}s"
    return TestClient(backend("main").app, raise_server_exceptions=False)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def login(api, email):
    response = api.post("/auth/register", json={"email": email, "password": PASSWORD, "display_name": "User"})
    assert response.status_code == 201, response.text
    token = api.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def new_item(api, headers, name, category="TOP"):
    response = api.post(
        "/items", json={"name": name, "category": category, "primary_color": "#2F6FED"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def new_outfit(api, headers, name, item_ids):
    response = api.post("/outfits", json={"outfit_name": name, "item_ids": item_ids}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def outfit_item_ids(api, headers, outfit_id):
    """item_ids from GET /outfits/{id}; also checks the detail's items match them. None if 404."""
    response = api.get(f"/outfits/{outfit_id}", headers=headers)
    if response.status_code == 404:
        return None
    assert response.status_code == 200, response.text
    detail = response.json()
    assert [item["id"] for item in detail["items"]] == detail["item_ids"]
    return detail["item_ids"]


def listed_outfits(api, headers):
    response = api.get("/outfits", headers=headers)
    assert response.status_code == 200, response.text
    return {outfit["id"]: outfit["item_ids"] for outfit in response.json()}


def delete_item(api, headers, item_id):
    response = api.delete(f"/items/{item_id}", headers=headers)
    assert response.status_code == 204, response.text
    assert response.content == b""


def db_state():
    """Snapshot of the relevant tables, read through a fresh database session."""
    with backend("db").SessionLocal() as session:
        items = {
            row.id: row.image_key
            for row in session.execute(sa.text("SELECT id, image_key FROM clothing_items")).all()
        }
        outfits = {
            row.id: (row.user_id, row.outfit_name)
            for row in session.execute(sa.text("SELECT id, user_id, outfit_name FROM outfits")).all()
        }
        links = sorted(
            tuple(row)
            for row in session.execute(
                sa.text("SELECT outfit_id, item_id, display_order FROM outfit_items")
            ).all()
        )
    return {"items": items, "outfits": outfits, "links": links}


def run_in_thread(target):
    """Start target() in a thread and return (thread, result dict)."""
    result = {}

    def runner():
        try:
            result["value"] = target()
        except BaseException as exc:  # surfaced by finish()
            result["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    return thread, result


def finish(thread, result):
    thread.join(timeout=WAIT_SECONDS)
    assert not thread.is_alive(), f"request still running after {WAIT_SECONDS}s (deadlock?)"
    if "error" in result:
        raise result["error"]
    return result["value"]


def wait_until_blocked_on_lock(min_waiting=1):
    """Return once PostgreSQL shows a session of this database waiting for a row lock."""
    engine = sa.create_engine(os.environ["TEST_POSTGRES_URL"])
    deadline = time.monotonic() + WAIT_SECONDS
    try:
        while True:
            # A new transaction per check: pg_stat_activity is a snapshot for the whole transaction.
            with engine.begin() as connection:
                waiting = connection.execute(
                    sa.text(
                        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                        "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                    )
                ).scalar_one()
            if waiting >= min_waiting:
                return
            assert time.monotonic() < deadline, "the second request never waited for a lock"
            time.sleep(0.02)  # polling interval for the condition above, not a timing assumption
    finally:
        engine.dispose()


class Gate:
    """Pauses the first request that reaches a point until the test releases it."""

    def __init__(self):
        self.reached = threading.Event()
        self.release = threading.Event()
        self._claimed = False
        self._lock = threading.Lock()
        self.thread_id = None  # the request thread that was paused

    def pause_first(self):
        with self._lock:
            if self._claimed:
                return
            self._claimed = True
            self.thread_id = threading.get_ident()
        self.reached.set()
        assert self.release.wait(WAIT_SECONDS), "gate was never released"

    def wait_reached(self):
        assert self.reached.wait(WAIT_SECONDS), "the first request never reached the gate"


def gate_after_outfit_cleanup(monkeypatch):
    """Pause the first DELETE /items/{id} after it removed empty outfits, before it commits."""
    gate = Gate()
    routes_items = backend("routes_items")
    original = routes_items._delete_empty_outfits

    def paused(*args, **kwargs):
        original(*args, **kwargs)
        gate.pause_first()

    monkeypatch.setattr(routes_items, "_delete_empty_outfits", paused)
    return gate


def gate_after_statement(fragment):
    """Pause the first SQL statement containing `fragment` right after it executed."""
    gate = Gate()
    engine = backend("db").engine

    def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if fragment in statement:
            gate.pause_first()

    sa.event.listen(engine, "after_cursor_execute", after_cursor_execute)
    gate.remove = lambda: sa.event.remove(engine, "after_cursor_execute", after_cursor_execute)
    return gate


def hold_after_commit(gate):
    """Hold the request paused by `gate` right after its transaction commits, until the returned
    event is set. Returns (event, remove)."""
    resume = threading.Event()
    session_factory = backend("db").SessionLocal

    def after_commit(session):
        if gate.thread_id == threading.get_ident():
            assert resume.wait(WAIT_SECONDS), "the request was never resumed after its commit"

    sa.event.listen(session_factory, "after_commit", after_commit)
    return resume, lambda: sa.event.remove(session_factory, "after_commit", after_commit)


# --------------------------------------------------------------------------- #
# Deletion policy (SQLite and PostgreSQL)
# --------------------------------------------------------------------------- #


def test_deleting_item_in_no_outfit_leaves_outfits_unchanged(api):
    headers = login(api, "owner@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    outfit = new_outfit(api, headers, "Look", [a, b])
    before = db_state()

    delete_item(api, headers, c)

    assert outfit_item_ids(api, headers, outfit) == [a, b]
    after = db_state()
    assert after["outfits"] == before["outfits"]
    assert after["links"] == before["links"]


def test_deleting_item_keeps_outfit_with_remaining_items_in_order(api):
    headers = login(api, "owner@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    outfit = new_outfit(api, headers, "Look", [c, b, a])

    delete_item(api, headers, b)

    assert outfit_item_ids(api, headers, outfit) == [c, a]
    assert listed_outfits(api, headers) == {outfit: [c, a]}
    assert all(item_id != b for _, item_id, _ in db_state()["links"])
    assert api.get(f"/items/{a}", headers=headers).status_code == 200
    assert api.get(f"/items/{c}", headers=headers).status_code == 200


def test_deleting_item_updates_every_outfit_containing_it(api):
    headers = login(api, "owner@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    first = new_outfit(api, headers, "First", [a, b])
    second = new_outfit(api, headers, "Second", [b, c])
    only_b = new_outfit(api, headers, "Only B", [b])
    unrelated = new_outfit(api, headers, "Unrelated", [c, a])

    delete_item(api, headers, b)

    assert outfit_item_ids(api, headers, first) == [a]
    assert outfit_item_ids(api, headers, second) == [c]
    assert outfit_item_ids(api, headers, only_b) is None
    assert outfit_item_ids(api, headers, unrelated) == [c, a]
    assert listed_outfits(api, headers) == {first: [a], second: [c], unrelated: [c, a]}


def test_outfit_is_deleted_with_its_last_item(api):
    headers = login(api, "owner@example.com")
    other_headers = login(api, "other@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    outfit = new_outfit(api, headers, "Look", [a, b])
    kept = new_outfit(api, headers, "Kept", [c])
    other_item = new_item(api, other_headers, "Theirs")
    other_outfit = new_outfit(api, other_headers, "Theirs", [other_item])

    delete_item(api, headers, a)
    assert outfit_item_ids(api, headers, outfit) == [b]

    delete_item(api, headers, b)

    assert outfit_item_ids(api, headers, outfit) is None
    assert api.delete(f"/outfits/{outfit}", headers=headers).status_code == 404
    assert listed_outfits(api, headers) == {kept: [c]}
    assert outfit_item_ids(api, other_headers, other_outfit) == [other_item]
    assert outfit not in db_state()["outfits"]


def test_another_users_outfit_is_never_deleted(api):
    """An outfit can only reference its owner's items through the API. Even if a cross-user link
    existed in the database, deleting the item must not delete the other user's outfit."""
    headers = login(api, "owner@example.com")
    other_headers = login(api, "other@example.com")
    item = new_item(api, headers, "Mine")
    other_item = new_item(api, other_headers, "Theirs")
    other_outfit = new_outfit(api, other_headers, "Theirs", [other_item])
    with backend("db").engine.begin() as connection:
        connection.execute(
            sa.text("INSERT INTO outfit_items (outfit_id, item_id, display_order) VALUES (:o, :i, 1)"),
            {"o": other_outfit, "i": item},
        )
        connection.execute(sa.text("DELETE FROM outfit_items WHERE item_id = :i"), {"i": other_item})

    delete_item(api, headers, item)

    assert other_outfit in db_state()["outfits"]
    assert outfit_item_ids(api, other_headers, other_outfit) == []


def test_outfit_crud_still_works_after_item_deletions(api):
    headers = login(api, "owner@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    outfit = new_outfit(api, headers, "Look", [a, b])
    delete_item(api, headers, a)

    renamed = api.patch(f"/outfits/{outfit}", json={"outfit_name": "Renamed"}, headers=headers)
    assert renamed.status_code == 200
    assert renamed.json()["item_ids"] == [b]

    created = api.post("/outfits", json={"outfit_name": "New", "item_ids": [b, c]}, headers=headers)
    assert created.status_code == 201
    stale = api.post("/outfits", json={"outfit_name": "Stale", "item_ids": [a, c]}, headers=headers)
    assert stale.status_code == 404

    assert api.delete(f"/outfits/{outfit}", headers=headers).status_code == 204
    assert listed_outfits(api, headers) == {created.json()["id"]: [b, c]}


def test_created_outfit_response_matches_what_was_saved(api):
    """POST /outfits builds its response before committing; it must equal the stored outfit."""
    headers = login(api, "owner@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")

    response = api.post("/outfits", json={"outfit_name": "  Layered  ", "item_ids": [c, a, b]}, headers=headers)

    assert response.status_code == 201, response.text
    created = response.json()
    assert set(created) == {"id", "outfit_name", "item_ids", "created_at"}
    assert created["outfit_name"] == "Layered"
    assert created["item_ids"] == [c, a, b]
    assert api.get("/outfits", headers=headers).json() == [created]
    detail = api.get(f"/outfits/{created['id']}", headers=headers).json()
    assert {key: detail[key] for key in created} == created
    assert [item["id"] for item in detail["items"]] == [c, a, b]


def test_failed_deletion_rolls_everything_back(api, monkeypatch):
    headers = login(api, "owner@example.com")
    a, b = new_item(api, headers, "A"), new_item(api, headers, "B")
    upload = api.post(f"/items/{a}/image", files={"file": ("a.jpg", make_image(), "image/jpeg")}, headers=headers)
    assert upload.status_code == 200, upload.text
    only_a = new_outfit(api, headers, "Only A", [a])
    shared = new_outfit(api, headers, "Shared", [b, a])
    before = db_state()
    image_path = backend("images").path_for(before["items"][a])
    assert image_path.is_file()

    routes_items = backend("routes_items")
    original = routes_items._delete_empty_outfits

    def fail_after_cleanup(*args, **kwargs):
        original(*args, **kwargs)  # the item, its links and the empty outfit are deleted (not committed)
        raise RuntimeError("injected failure before commit")

    monkeypatch.setattr(routes_items, "_delete_empty_outfits", fail_after_cleanup)
    response = api.delete(f"/items/{a}", headers=headers)
    assert response.status_code == 500

    # A fresh session sees exactly the state before the request, and the file is untouched.
    assert db_state() == before
    assert image_path.is_file()

    # The API keeps working after the failed transaction.
    monkeypatch.setattr(routes_items, "_delete_empty_outfits", original)
    assert api.get(f"/items/{a}", headers=headers).status_code == 200
    assert api.get(upload.json()["image_uri"], headers=headers).status_code == 200
    assert listed_outfits(api, headers) == {only_a: [a], shared: [b, a]}

    delete_item(api, headers, a)

    assert listed_outfits(api, headers) == {shared: [b]}
    assert not image_path.exists(), "the image file is removed once the deletion commits"
    assert db_state()["items"] == {b: None}


# --------------------------------------------------------------------------- #
# Concurrency (PostgreSQL only)
# --------------------------------------------------------------------------- #


def test_concurrent_deletes_of_last_items_delete_the_outfit_pg(pg_api, monkeypatch):
    """Without the outfit row locks, each deletion would still see the other's item and both
    would commit, leaving an empty outfit."""
    headers = login(pg_api, "owner@example.com")
    a, b, c = (new_item(pg_api, headers, name) for name in "ABC")
    first = new_outfit(pg_api, headers, "First", [a, b])
    second = new_outfit(pg_api, headers, "Second", [b, a, c])
    gate = gate_after_outfit_cleanup(monkeypatch)

    t1, r1 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
    gate.wait_reached()  # A's deletion holds the outfit locks and has not committed
    t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{b}", headers=headers))
    wait_until_blocked_on_lock()  # B's deletion waits for those locks
    gate.release.set()

    assert finish(t1, r1).status_code == 204
    assert finish(t2, r2).status_code == 204
    assert outfit_item_ids(pg_api, headers, first) is None
    assert listed_outfits(pg_api, headers) == {second: [c]}
    assert db_state()["links"] == [(second, c, 2)]


def test_outfit_delete_waits_for_item_delete_and_returns_404_pg(pg_api, monkeypatch):
    headers = login(pg_api, "owner@example.com")
    a = new_item(pg_api, headers, "A")
    outfit = new_outfit(pg_api, headers, "Only A", [a])
    gate = gate_after_outfit_cleanup(monkeypatch)

    t1, r1 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
    gate.wait_reached()  # the outfit is locked and deleted, not yet committed
    t2, r2 = run_in_thread(lambda: pg_api.delete(f"/outfits/{outfit}", headers=headers))
    wait_until_blocked_on_lock()
    gate.release.set()

    assert finish(t1, r1).status_code == 204
    assert finish(t2, r2).status_code == 404
    assert db_state()["outfits"] == {}


def test_item_delete_waits_for_outfit_delete_without_deadlock_pg(pg_api):
    """DELETE /outfits/{id} locks the outfit before removing its links. Without that lock, the
    item deletion could lock the outfit while the outfit deletion holds the link rows: deadlock."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    outfit = new_outfit(pg_api, headers, "Look", [a, b])
    gate = gate_after_statement("outfit_items.outfit_id =")  # the outfit deletion's link removal
    try:
        t1, r1 = run_in_thread(lambda: pg_api.delete(f"/outfits/{outfit}", headers=headers))
        gate.wait_reached()  # links removed, outfit locked, not committed
        t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
        wait_until_blocked_on_lock()
        gate.release.set()

        assert finish(t1, r1).status_code == 204
        assert finish(t2, r2).status_code == 204
    finally:
        gate.release.set()
        gate.remove()
    state = db_state()
    assert state["outfits"] == {} and state["links"] == []
    assert set(state["items"]) == {b}


def test_rename_waits_for_item_delete_and_returns_404_pg(pg_api, monkeypatch):
    """The item deletion removes the outfit first. PATCH waits for the outfit lock, then finds
    no outfit: 404. (Without the lock, its UPDATE would match no row and fail with 500.)"""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    outfit = new_outfit(pg_api, headers, "Only A", [a])
    unrelated = new_outfit(pg_api, headers, "Only B", [b])
    gate = gate_after_outfit_cleanup(monkeypatch)

    t1, r1 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
    gate.wait_reached()  # the outfit is locked and deleted, not yet committed
    t2, r2 = run_in_thread(
        lambda: pg_api.patch(f"/outfits/{outfit}", json={"outfit_name": "Renamed"}, headers=headers)
    )
    wait_until_blocked_on_lock()
    gate.release.set()

    assert finish(t1, r1).status_code == 204
    renamed = finish(t2, r2)
    assert renamed.status_code == 404, renamed.text
    assert renamed.json() == {"detail": "Outfit not found"}

    state = db_state()
    assert set(state["outfits"]) == {unrelated}
    assert state["outfits"][unrelated][1] == "Only B"
    assert state["links"] == [(unrelated, b, 0)]
    assert set(state["items"]) == {b}
    # The API keeps working.
    again = pg_api.patch(f"/outfits/{unrelated}", json={"outfit_name": "Still here"}, headers=headers)
    assert again.status_code == 200 and again.json()["item_ids"] == [b]
    assert listed_outfits(pg_api, headers) == {unrelated: [b]}


def test_item_delete_waits_for_rename_then_removes_empty_outfit_pg(pg_api):
    """PATCH locks the outfit first. The item deletion waits, then removes the item and the now
    empty outfit. PATCH is held after its commit until the deletion has finished, so its response
    must not depend on reloading the outfit after the commit."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    outfit = new_outfit(pg_api, headers, "Only A", [a])
    unrelated = new_outfit(pg_api, headers, "Only B", [b])

    gate = gate_after_statement("UPDATE outfits SET")  # PATCH has the lock and has renamed
    deletion_done, remove_hold = hold_after_commit(gate)
    try:
        t1, r1 = run_in_thread(
            lambda: pg_api.patch(f"/outfits/{outfit}", json={"outfit_name": "Renamed"}, headers=headers)
        )
        gate.wait_reached()
        t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
        wait_until_blocked_on_lock()  # the deletion waits for the outfit lock
        gate.release.set()

        assert finish(t2, r2).status_code == 204  # PATCH committed; the deletion then ran fully
        deletion_done.set()
        renamed = finish(t1, r1)
    finally:
        gate.release.set()
        deletion_done.set()
        gate.remove()
        remove_hold()

    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["outfit_name"] == "Renamed"
    assert renamed.json()["item_ids"] == [a], "the response shows the outfit as PATCH committed it"

    assert outfit_item_ids(pg_api, headers, outfit) is None
    state = db_state()
    assert set(state["outfits"]) == {unrelated}
    assert state["links"] == [(unrelated, b, 0)]
    assert set(state["items"]) == {b}
    # The API keeps working.
    assert pg_api.patch(f"/outfits/{outfit}", json={"outfit_name": "Gone"}, headers=headers).status_code == 404
    assert listed_outfits(pg_api, headers) == {unrelated: [b]}
    assert new_outfit(pg_api, headers, "New", [b]) > unrelated


def test_outfit_created_while_item_is_deleted_is_cleaned_up_pg(pg_api):
    """POST /outfits commits first: the waiting item deletion then sees the new outfit, removes
    the item from it and deletes it if it became empty."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    gate = gate_after_statement("INSERT INTO outfit_items")
    try:
        t1, r1 = run_in_thread(
            lambda: pg_api.post("/outfits", json={"outfit_name": "Only A", "item_ids": [a]}, headers=headers)
        )
        gate.wait_reached()  # the outfit and its link are inserted, not committed
        t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
        wait_until_blocked_on_lock()  # the deletion waits on the item row the new link references
        gate.release.set()

        created = finish(t1, r1)
        assert created.status_code == 201, created.text
        assert finish(t2, r2).status_code == 204
    finally:
        gate.release.set()
        gate.remove()

    assert outfit_item_ids(pg_api, headers, created.json()["id"]) is None
    state = db_state()
    assert state["outfits"] == {} and state["links"] == []
    assert set(state["items"]) == {b}


def test_outfit_created_then_removed_before_response_returns_201_pg(pg_api):
    """POST /outfits commits; before it returns, the waiting item deletion removes the new
    (now empty) outfit. The creation succeeded, so the response must be 201 with the outfit as
    committed, not a 500 from reloading a row that no longer exists."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    unrelated = new_outfit(pg_api, headers, "Only B", [b])

    gate = gate_after_statement("INSERT INTO outfit_items")  # outfit and link inserted, not committed
    deletion_done, remove_hold = hold_after_commit(gate)
    try:
        t1, r1 = run_in_thread(
            lambda: pg_api.post("/outfits", json={"outfit_name": "Only A", "item_ids": [a]}, headers=headers)
        )
        gate.wait_reached()
        t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
        wait_until_blocked_on_lock()  # the deletion waits on the item row the new link references
        gate.release.set()  # POST commits, then is held right after its commit

        assert finish(t2, r2).status_code == 204  # the deletion ran fully and removed the new outfit
        deletion_done.set()
        created = finish(t1, r1)
    finally:
        gate.release.set()
        deletion_done.set()
        gate.remove()
        remove_hold()

    assert created.status_code == 201, created.text
    body = created.json()
    assert body["outfit_name"] == "Only A"
    assert body["item_ids"] == [a]
    assert set(body) == {"id", "outfit_name", "item_ids", "created_at"}

    assert outfit_item_ids(pg_api, headers, body["id"]) is None
    state = db_state()
    assert set(state["outfits"]) == {unrelated}
    assert state["links"] == [(unrelated, b, 0)]
    assert set(state["items"]) == {b}
    # The API keeps working.
    assert listed_outfits(pg_api, headers) == {unrelated: [b]}
    assert new_outfit(pg_api, headers, "New", [b]) > body["id"]


def test_outfit_creation_waits_for_item_deletion_and_returns_404_pg(pg_api, monkeypatch):
    """The item deletion holds its item (FOR UPDATE) and commits first. POST /outfits locks the
    requested items (FOR KEY SHARE), so it waits, then no longer finds the deleted item: 404,
    never the foreign-key 500 of #15, no deadlock and no partial outfit."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    gate = gate_after_outfit_cleanup(monkeypatch)

    t1, r1 = run_in_thread(lambda: pg_api.delete(f"/items/{a}", headers=headers))
    gate.wait_reached()  # the item row is locked and deleted, not committed
    t2, r2 = run_in_thread(
        lambda: pg_api.post("/outfits", json={"outfit_name": "A and B", "item_ids": [b, a]}, headers=headers)
    )
    wait_until_blocked_on_lock()  # the outfit creation waits for the deleted item's row lock
    gate.release.set()

    assert finish(t1, r1).status_code == 204
    created = finish(t2, r2)
    assert created.status_code == 404, created.text
    assert created.json() == {"detail": "One or more items were not found"}
    state = db_state()
    assert state["outfits"] == {} and state["links"] == []
    assert set(state["items"]) == {b}
    # The API is unaffected afterwards.
    assert pg_api.post("/outfits", json={"outfit_name": "B", "item_ids": [b]}, headers=headers).status_code == 201


# --------------------------------------------------------------------------- #
# #15 phase 1: outfit creation locking and consistent saved-outfit reads
# --------------------------------------------------------------------------- #


def test_outfit_creation_ownership_order_and_no_partial_records(api):
    headers = login(api, "owner@example.com")
    other = login(api, "other@example.com")
    a, b, c = (new_item(api, headers, name) for name in "ABC")
    theirs = new_item(api, other, "Theirs")
    before = db_state()

    for item_ids in ([a, theirs], [theirs], [a, 999999]):
        response = api.post("/outfits", json={"outfit_name": "Mixed", "item_ids": item_ids}, headers=headers)
        assert response.status_code == 404, (item_ids, response.text)
        assert response.json() == {"detail": "One or more items were not found"}
    assert db_state() == before, "a rejected creation must not leave an outfit or links behind"

    created = api.post("/outfits", json={"outfit_name": "Ordered", "item_ids": [c, a, b]}, headers=headers)
    assert created.status_code == 201, created.text
    outfit = created.json()["id"]
    assert created.json()["item_ids"] == [c, a, b]
    assert outfit_item_ids(api, headers, outfit) == [c, a, b]
    assert [link for link in db_state()["links"] if link[0] == outfit] == sorted([(outfit, c, 0), (outfit, a, 1), (outfit, b, 2)])


def test_concurrent_outfit_creations_sharing_items_both_succeed_pg(pg_api):
    """FOR KEY SHARE locks don't conflict with each other: while one creation holds its item
    locks (paused before commit), a second creation using some of the same items completes."""
    headers = login(pg_api, "owner@example.com")
    a, b, c = (new_item(pg_api, headers, name) for name in "ABC")
    gate = gate_after_statement("INSERT INTO outfit_items")
    try:
        t1, r1 = run_in_thread(
            lambda: pg_api.post("/outfits", json={"outfit_name": "First", "item_ids": [b, a]}, headers=headers)
        )
        gate.wait_reached()  # the first creation holds KEY SHARE on a and b, not yet committed
        second = pg_api.post("/outfits", json={"outfit_name": "Second", "item_ids": [c, b]}, headers=headers)
        assert second.status_code == 201, second.text  # completed while the first is still open
        gate.release.set()
        first = finish(t1, r1)
    finally:
        gate.release.set()
        gate.remove()
    assert first.status_code == 201, first.text
    assert first.json()["item_ids"] == [b, a] and second.json()["item_ids"] == [c, b]
    assert listed_outfits(pg_api, headers) == {first.json()["id"]: [b, a], second.json()["id"]: [c, b]}


def test_overlapping_creations_and_deletion_finish_without_deadlock_pg(pg_api):
    """A creation holding a and b, a deletion of b waiting for it, and a second creation of
    [c, b] in reverse id order: everything finishes (bounded waits) with a consistent result."""
    headers = login(pg_api, "owner@example.com")
    a, b, c = (new_item(pg_api, headers, name) for name in "ABC")
    gate = gate_after_statement("INSERT INTO outfit_items")
    try:
        t1, r1 = run_in_thread(
            lambda: pg_api.post("/outfits", json={"outfit_name": "First", "item_ids": [a, b]}, headers=headers)
        )
        gate.wait_reached()
        t2, r2 = run_in_thread(lambda: pg_api.delete(f"/items/{b}", headers=headers))
        wait_until_blocked_on_lock()  # the deletion waits for the first creation's KEY SHARE on b
        t3, r3 = run_in_thread(
            lambda: pg_api.post("/outfits", json={"outfit_name": "Second", "item_ids": [c, b]}, headers=headers)
        )
        gate.release.set()
        first, deleted, second = finish(t1, r1), finish(t2, r2), finish(t3, r3)
    finally:
        gate.release.set()
        gate.remove()

    assert first.status_code == 201 and deleted.status_code == 204, (first.text, deleted.text)
    assert second.status_code in (201, 404), second.text  # either before or after the deletion; never 500
    outfits = listed_outfits(pg_api, headers)
    assert outfits[first.json()["id"]] == [a], "b was removed from the first outfit by the deletion"
    if second.status_code == 201:
        assert outfits[second.json()["id"]] == [c]
    state = db_state()
    assert all(item_id != b for _, item_id, _ in state["links"])
    assert set(state["items"]) == {a, c}


@pytest.mark.parametrize("delete_last_item", [False, True], ids=["one-of-two-items", "last-item"])
def test_outfit_detail_is_one_snapshot_during_item_deletion_pg(pg_api, delete_last_item):
    """The read is paused right after the statement that reads the outfit's links (in the old
    code, the second of three queries), and an item deletion commits before it resumes. The
    response must describe one state: before or after the deletion, never a mix."""
    headers = login(pg_api, "owner@example.com")
    a, b = new_item(pg_api, headers, "A"), new_item(pg_api, headers, "B")
    outfit = new_outfit(pg_api, headers, "Look", [a] if delete_last_item else [a, b])
    before = pg_api.get(f"/outfits/{outfit}", headers=headers).json()
    gate = gate_after_statement("outfit_items.outfit_id")
    try:
        t1, r1 = run_in_thread(lambda: pg_api.get(f"/outfits/{outfit}", headers=headers))
        gate.wait_reached()
        deleted = pg_api.delete(f"/items/{a}", headers=headers)  # not blocked by the paused read
        assert deleted.status_code == 204
        gate.release.set()
        read = finish(t1, r1)
    finally:
        gate.release.set()
        gate.remove()

    after = pg_api.get(f"/outfits/{outfit}", headers=headers)
    valid = [before, after.json() if after.status_code == 200 else None]
    assert read.status_code in (200, 404), read.text
    body = read.json() if read.status_code == 200 else None
    if body is not None:
        assert body["item_ids"] == [item["id"] for item in body["items"]], f"mixed snapshot: {body}"
    assert body in valid, f"neither the state before nor after the deletion: {body}"


@pytest.mark.parametrize("delete_last_item", [False, True], ids=["one-of-two-items", "last-item"])
def test_outfit_list_is_one_snapshot_during_item_deletion_pg(pg_api, delete_last_item):
    """The list read is paused right after its first outfits statement (in the old code, before
    one links query per outfit) while an item deletion commits. The list must match the state
    before or after the deletion, never e.g. an outfit listed with no items."""
    headers = login(pg_api, "owner@example.com")
    a, b, c = (new_item(pg_api, headers, name) for name in "ABC")
    target = new_outfit(pg_api, headers, "Target", [a] if delete_last_item else [a, b])
    new_outfit(pg_api, headers, "Unrelated", [c])
    before = pg_api.get("/outfits", headers=headers).json()
    gate = gate_after_statement("FROM outfits")
    try:
        t1, r1 = run_in_thread(lambda: pg_api.get("/outfits", headers=headers))
        gate.wait_reached()
        assert pg_api.delete(f"/items/{a}", headers=headers).status_code == 204
        gate.release.set()
        read = finish(t1, r1)
    finally:
        gate.release.set()
        gate.remove()

    after = pg_api.get("/outfits", headers=headers).json()
    assert read.status_code == 200, read.text
    assert read.json() in (before, after), f"mixed snapshot: {read.json()}"
    assert all(outfit["item_ids"] for outfit in read.json() if outfit["id"] == target), "outfit listed without items"
