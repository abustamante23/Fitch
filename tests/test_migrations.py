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
        assert (tee["pattern"], tee["image_uri"], tee["notes"]) == ("SOLID", "/img/tee.jpg", "favorite")
        assert (tee["formality"], tee["warmth"], tee["waterproof"], tee["status"]) == (4, 3, False, "CLEAN")
        assert tee["last_worn_at"] == worn
        assert item_rows[1]["user_id"] is None, "legacy ownerless items must be preserved as-is"

        outfit = connection.execute(sa.select(outfits)).mappings().one()
        assert (outfit["id"], outfit["user_id"], outfit["outfit_name"]) == (20, 1, "Casual")

        link = connection.execute(sa.select(outfit_items)).mappings().one()
        assert (link["outfit_id"], link["item_id"], link["display_order"]) == (20, 10, 0)

    updated_at_column = {c["name"]: c for c in sa.inspect(engine).get_columns("users")}["updated_at"]
    assert updated_at_column["nullable"] is False
