"""Alembic migration and schema verification tests (issue #8).

Every test runs against a fresh SQLite file. If TEST_POSTGRES_URL is set, each test
also runs against that PostgreSQL database, which must be empty: the tests refuse to
run against a database that already has tables, and they downgrade it back to empty
afterwards.
"""
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

REPO_ROOT = Path(__file__).resolve().parents[1]
INITIAL_REVISION = "20261013_0001"
PRE_IMAGE_KEY_REVISION = "20261029_0002"
IMAGE_KEY_REVISION = "20261124_0003"


def run_alembic(database_url, *args):
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"


def head_revision():
    script = ScriptDirectory.from_config(Config(str(REPO_ROOT / "alembic.ini")))
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected a single Alembic head, found {heads}"
    return heads[0]


def timestamp_sql(statement, *timestamp_params):
    """Raw SQL whose datetime parameters are converted by SQLAlchemy, not the DB driver."""
    return sa.text(statement).bindparams(*(sa.bindparam(name, type_=sa.DateTime()) for name in timestamp_params))


def current_revision(engine):
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


@pytest.fixture(params=["sqlite", "postgresql"])
def database_url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path / 'migrations.db'}"
        return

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

    yield url

    # The database was verified empty above, so returning it to empty is safe.
    run_alembic(url, "downgrade", "base")
    engine = sa.create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(sa.text("DROP TABLE IF EXISTS alembic_version"))
    finally:
        engine.dispose()


@pytest.fixture
def engine(database_url):
    engine = sa.create_engine(database_url)
    yield engine
    engine.dispose()


def test_upgrade_head_reaches_latest_revision(database_url, engine):
    run_alembic(database_url, "upgrade", "head")

    assert current_revision(engine) == head_revision()
    tables = set(sa.inspect(engine).get_table_names())
    assert {"users", "clothing_items", "outfits", "outfit_items"} <= tables


def test_models_match_migrated_schema(database_url, engine):
    run_alembic(database_url, "upgrade", "head")

    from backend.models import Base

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)

    assert differences == [], (
        "SQLAlchemy models and the migrated schema differ. Add an Alembic migration for: "
        f"{differences}"
    )


def test_upgrade_from_initial_revision_preserves_data(database_url, engine):
    run_alembic(database_url, "upgrade", INITIAL_REVISION)

    created = datetime(2026, 10, 20, 12, 30, 0)
    worn = datetime(2026, 10, 25, 8, 0, 0)
    with engine.begin() as connection:
        connection.execute(
            timestamp_sql(
                "INSERT INTO users (id, email, display_name, password_hash, created_at) "
                "VALUES (1, 'legacy@example.com', 'Legacy User', 'hash', :created)",
                "created",
            ),
            {"created": created},
        )
        connection.execute(
            timestamp_sql(
                "INSERT INTO clothing_items (id, user_id, name, category, primary_color, pattern, "
                "image_uri, notes, formality, warmth, waterproof, status, last_worn_at, created_at) "
                "VALUES (10, 1, 'Blue Tee', 'TOP', '#2F6FED', 'SOLID', '/img/tee.jpg', 'favorite', "
                "4, 3, :waterproof, 'CLEAN', :worn, :created)",
                "worn",
                "created",
            ),
            {"waterproof": False, "worn": worn, "created": created},
        )
        connection.execute(
            timestamp_sql(
                "INSERT INTO clothing_items (id, user_id, name, category, primary_color, created_at) "
                "VALUES (11, NULL, 'Ownerless Legacy Item', 'SHOES', '#FFFFFF', :created)",
                "created",
            ),
            {"created": created},
        )
        connection.execute(
            timestamp_sql(
                "INSERT INTO outfits (id, user_id, outfit_name, created_at) "
                "VALUES (20, 1, 'Casual', :created)",
                "created",
            ),
            {"created": created},
        )
        connection.execute(
            sa.text(
                "INSERT INTO outfit_items (id, outfit_id, item_id, display_order) "
                "VALUES (30, 20, 10, 0)"
            )
        )

    run_alembic(database_url, "upgrade", "head")
    assert current_revision(engine) == head_revision()

    metadata = sa.MetaData()
    with engine.connect() as connection:
        users = sa.Table("users", metadata, autoload_with=connection)
        items = sa.Table("clothing_items", metadata, autoload_with=connection)
        outfits = sa.Table("outfits", metadata, autoload_with=connection)
        outfit_items = sa.Table("outfit_items", metadata, autoload_with=connection)

        user = connection.execute(sa.select(users)).mappings().one()
        assert (user["id"], user["email"], user["display_name"], user["password_hash"]) == (
            1,
            "legacy@example.com",
            "Legacy User",
            "hash",
        )
        assert user["created_at"] == created
        assert user["updated_at"] == created, "updated_at should be backfilled from created_at"

        item_rows = connection.execute(sa.select(items).order_by(items.c.id)).mappings().all()
        assert [row["id"] for row in item_rows] == [10, 11]
        tee = item_rows[0]
        assert (tee["user_id"], tee["name"], tee["category"], tee["primary_color"]) == (1, "Blue Tee", "TOP", "#2F6FED")
        assert (tee["pattern"], tee["notes"]) == ("SOLID", "favorite")
        # Revision 20261124_0003 deliberately drops the client-supplied image_uri column (issue #10).
        assert "image_uri" not in tee
        assert tee["image_key"] is None
        assert (tee["formality"], tee["warmth"], tee["waterproof"], tee["status"]) == (4, 3, False, "CLEAN")
        assert tee["last_worn_at"] == worn
        assert item_rows[1]["user_id"] is None, "legacy ownerless items must be preserved as-is"

        outfit = connection.execute(sa.select(outfits)).mappings().one()
        assert (outfit["id"], outfit["user_id"], outfit["outfit_name"]) == (20, 1, "Casual")

        link = connection.execute(sa.select(outfit_items)).mappings().one()
        assert (link["outfit_id"], link["item_id"], link["display_order"]) == (20, 10, 0)

    updated_at_column = {c["name"]: c for c in sa.inspect(engine).get_columns("users")}["updated_at"]
    assert updated_at_column["nullable"] is False


def _item_columns(engine):
    return {column["name"] for column in sa.inspect(engine).get_columns("clothing_items")}


def _insert_items(connection, rows):
    created = datetime(2026, 11, 1, 9, 0, 0)
    connection.execute(
        timestamp_sql(
            "INSERT INTO users (id, email, display_name, password_hash, created_at, updated_at) "
            "VALUES (1, 'owner@example.com', 'Owner', 'hash', :created, :created)",
            "created",
        ),
        {"created": created},
    )
    for item_id, column, value in rows:
        connection.execute(
            sa.text(
                f"INSERT INTO clothing_items (id, user_id, name, category, primary_color, {column}) "
                f"VALUES (:id, 1, 'Item', 'TOP', '#000000', :value)"
            ),
            {"id": item_id, "value": value},
        )


def test_image_key_migration_drops_client_image_uri_values(database_url, engine):
    run_alembic(database_url, "upgrade", PRE_IMAGE_KEY_REVISION)
    with engine.begin() as connection:
        _insert_items(
            connection,
            [
                (1, "image_uri", "/storage/emulated/0/Android/data/com.example.fitch/cache/tee.jpg"),
                (2, "image_uri", "../../etc/passwd"),
                (3, "image_uri", None),
            ],
        )

    run_alembic(database_url, "upgrade", "head")

    columns = _item_columns(engine)
    assert "image_uri" not in columns
    assert "image_key" in columns
    with engine.connect() as connection:
        keys = connection.execute(sa.text("SELECT id, image_key FROM clothing_items ORDER BY id")).all()
    assert keys == [(1, None), (2, None), (3, None)], "client-supplied paths are never turned into keys"


def test_image_key_downgrade_cannot_restore_original_values_but_keeps_server_images(database_url, engine):
    key = "0123456789abcdef0123456789abcdef.jpg"
    run_alembic(database_url, "upgrade", PRE_IMAGE_KEY_REVISION)
    with engine.begin() as connection:
        _insert_items(connection, [(1, "image_uri", "/device/local/path.jpg"), (2, "image_uri", None)])

    run_alembic(database_url, "upgrade", IMAGE_KEY_REVISION)
    with engine.begin() as connection:
        connection.execute(sa.text("UPDATE clothing_items SET image_key = :key WHERE id = 2"), {"key": key})

    run_alembic(database_url, "downgrade", PRE_IMAGE_KEY_REVISION)
    columns = _item_columns(engine)
    assert "image_key" not in columns
    with engine.connect() as connection:
        uris = connection.execute(sa.text("SELECT id, image_uri FROM clothing_items ORDER BY id")).all()
    # Item 1's original value was discarded by the upgrade and cannot come back.
    assert uris == [(1, None), (2, f"/items/2/image?key={key}")]

    # Upgrading again restores the server image key from the downgraded value.
    run_alembic(database_url, "upgrade", "head")
    with engine.connect() as connection:
        keys = connection.execute(sa.text("SELECT id, image_key FROM clothing_items ORDER BY id")).all()
    assert keys == [(1, None), (2, key)]


def test_downgraded_uri_for_a_different_item_is_not_restored(database_url, engine):
    key = "0123456789abcdef0123456789abcdef.png"
    run_alembic(database_url, "upgrade", PRE_IMAGE_KEY_REVISION)
    with engine.begin() as connection:
        _insert_items(
            connection,
            [
                (1, "image_uri", f"/items/2/image?key={key}"),  # Points at another item.
                (2, "image_uri", f"/items/2/image?key=../{key}"),  # Not a valid key.
            ],
        )

    run_alembic(database_url, "upgrade", "head")
    with engine.connect() as connection:
        keys = connection.execute(sa.text("SELECT id, image_key FROM clothing_items ORDER BY id")).all()
    assert keys == [(1, None), (2, None)]


def test_full_downgrade_to_base_and_back(database_url, engine):
    run_alembic(database_url, "upgrade", "head")
    run_alembic(database_url, "downgrade", "base")
    assert "clothing_items" not in sa.inspect(engine).get_table_names()
    run_alembic(database_url, "upgrade", "head")
    assert current_revision(engine) == head_revision()
