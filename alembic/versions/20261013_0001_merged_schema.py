"""create merged digital wardrobe schema

Revision ID: 20261013_0001
Revises:
Create Date: 2026-10-13 15:20:00
"""

from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20261013_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(inspector: Any, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _column_names(inspector: Any, table_name: str) -> set[str]:
    return {col["name"] for col in inspector.get_columns(table_name)}


def _index_exists(inspector: Any, table_name: str, index_name: str) -> bool:
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def _unique_email_present(inspector: Any) -> bool:
    constraints = inspector.get_unique_constraints("users")
    for constraint in constraints:
        if constraint.get("column_names") == ["email"]:
            return True

    indexes = inspector.get_indexes("users")
    for index in indexes:
        if index.get("unique") and index.get("column_names") == ["email"]:
            return True
    return False


def _foreign_key_exists(
    inspector: Any,
    table_name: str,
    constrained_column: str,
    referred_table: str,
) -> bool:
    for fk in inspector.get_foreign_keys(table_name):
        if fk.get("referred_table") != referred_table:
            continue
        if fk.get("constrained_columns") == [constrained_column]:
            return True
    return False


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    dialect_name = bind.dialect.name

    if not _table_exists(inspector, "users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("email", sa.String(length=320), nullable=False),
            sa.Column("display_name", sa.String(), nullable=False),
            sa.Column("password_hash", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_id", "users", ["id"], unique=False)
    else:
        if not _unique_email_present(inspector):
            op.create_index("ix_users_email", "users", ["email"], unique=True)
        if not _index_exists(inspector, "users", "ix_users_id"):
            op.create_index("ix_users_id", "users", ["id"], unique=False)

    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "clothing_items"):
        op.create_table(
            "clothing_items",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("category", sa.String(), nullable=False),
            sa.Column("primary_color", sa.String(), nullable=False),
            sa.Column("pattern", sa.String(), nullable=True),
            sa.Column("formality", sa.Integer(), nullable=True),
            sa.Column("warmth", sa.Integer(), nullable=True),
            sa.Column("waterproof", sa.Boolean(), nullable=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("image_uri", sa.String(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("last_worn_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        )
        op.create_index("ix_clothing_items_id", "clothing_items", ["id"], unique=False)
        op.create_index("ix_clothing_items_user_id", "clothing_items", ["user_id"], unique=False)
    else:
        clothing_columns = _column_names(inspector, "clothing_items")
        if "user_id" not in clothing_columns:
            op.add_column("clothing_items", sa.Column("user_id", sa.Integer(), nullable=True))
        if "image_uri" not in clothing_columns:
            op.add_column("clothing_items", sa.Column("image_uri", sa.String(), nullable=True))
        if "notes" not in clothing_columns:
            op.add_column("clothing_items", sa.Column("notes", sa.Text(), nullable=True))

        inspector = sa.inspect(bind)
        if not _index_exists(inspector, "clothing_items", "ix_clothing_items_user_id"):
            op.create_index("ix_clothing_items_user_id", "clothing_items", ["user_id"], unique=False)

        if (
            dialect_name != "sqlite"
            and not _foreign_key_exists(inspector, "clothing_items", "user_id", "users")
        ):
            op.create_foreign_key(
                "fk_clothing_items_user_id_users",
                "clothing_items",
                "users",
                ["user_id"],
                ["id"],
            )

    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "outfits"):
        op.create_table(
            "outfits",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("outfit_name", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        )
        op.create_index("ix_outfits_id", "outfits", ["id"], unique=False)
        op.create_index("ix_outfits_user_id", "outfits", ["user_id"], unique=False)

    inspector = sa.inspect(bind)
    if not _table_exists(inspector, "outfit_items"):
        op.create_table(
            "outfit_items",
            sa.Column("outfit_id", sa.Integer(), nullable=False),
            sa.Column("item_id", sa.Integer(), nullable=False),
            sa.Column("display_order", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["item_id"], ["clothing_items.id"]),
            sa.ForeignKeyConstraint(["outfit_id"], ["outfits.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("outfit_id", "item_id"),
        )
    else:
        outfit_item_columns = _column_names(inspector, "outfit_items")
        if "display_order" not in outfit_item_columns:
            op.add_column("outfit_items", sa.Column("display_order", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _table_exists(inspector, "outfit_items"):
        op.drop_table("outfit_items")

    inspector = sa.inspect(bind)
    if _table_exists(inspector, "outfits"):
        op.drop_table("outfits")

    inspector = sa.inspect(bind)
    if _table_exists(inspector, "clothing_items"):
        clothing_columns = _column_names(inspector, "clothing_items")
        with op.batch_alter_table("clothing_items") as batch_op:
            if "user_id" in clothing_columns and _index_exists(
                inspector, "clothing_items", "ix_clothing_items_user_id"
            ):
                batch_op.drop_index("ix_clothing_items_user_id")
            if "notes" in clothing_columns:
                batch_op.drop_column("notes")
            if "image_uri" in clothing_columns:
                batch_op.drop_column("image_uri")
            if "user_id" in clothing_columns:
                batch_op.drop_column("user_id")

    inspector = sa.inspect(bind)
    if _table_exists(inspector, "users"):
        if _index_exists(inspector, "users", "ix_users_email"):
            op.drop_index("ix_users_email", table_name="users")
        if _index_exists(inspector, "users", "ix_users_id"):
            op.drop_index("ix_users_id", table_name="users")
        op.drop_table("users")
