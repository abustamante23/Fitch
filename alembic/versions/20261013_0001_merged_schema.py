"""merged_schema

Revision ID: 20261013_0001
Revises:
Create Date: 2026-10-13 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20261013_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("email", sa.String(), nullable=False),
            sa.Column("display_name", sa.String(), nullable=False),
            sa.Column("password_hash", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
        op.create_index(op.f("ix_users_id"), "users", ["id"], unique=False)

    if "clothing_items" not in tables:
        op.create_table(
            "clothing_items",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("category", sa.String(), nullable=False),
            sa.Column("primary_color", sa.String(), nullable=False),
            sa.Column("pattern", sa.String(), nullable=True),
            sa.Column("image_uri", sa.String(), nullable=True),
            sa.Column("notes", sa.String(), nullable=True),
            sa.Column("formality", sa.Integer(), nullable=True),
            sa.Column("warmth", sa.Integer(), nullable=True),
            sa.Column("waterproof", sa.Boolean(), nullable=True),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("last_worn_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_clothing_items_id"), "clothing_items", ["id"], unique=False)
        op.create_index(op.f("ix_clothing_items_user_id"), "clothing_items", ["user_id"], unique=False)

    if "outfits" not in tables:
        op.create_table(
            "outfits",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("outfit_name", sa.String(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_outfits_id"), "outfits", ["id"], unique=False)
        op.create_index(op.f("ix_outfits_user_id"), "outfits", ["user_id"], unique=False)

    if "outfit_items" not in tables:
        op.create_table(
            "outfit_items",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("outfit_id", sa.Integer(), nullable=False),
            sa.Column("item_id", sa.Integer(), nullable=False),
            sa.Column("display_order", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["item_id"], ["clothing_items.id"]),
            sa.ForeignKeyConstraint(["outfit_id"], ["outfits.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("outfit_id", "item_id", name="uq_outfit_item"),
        )
        op.create_index(op.f("ix_outfit_items_id"), "outfit_items", ["id"], unique=False)
        op.create_index(op.f("ix_outfit_items_item_id"), "outfit_items", ["item_id"], unique=False)
        op.create_index(op.f("ix_outfit_items_outfit_id"), "outfit_items", ["outfit_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "outfit_items" in tables:
        op.drop_index(op.f("ix_outfit_items_outfit_id"), table_name="outfit_items")
        op.drop_index(op.f("ix_outfit_items_item_id"), table_name="outfit_items")
        op.drop_index(op.f("ix_outfit_items_id"), table_name="outfit_items")
        op.drop_table("outfit_items")

    if "outfits" in tables:
        op.drop_index(op.f("ix_outfits_user_id"), table_name="outfits")
        op.drop_index(op.f("ix_outfits_id"), table_name="outfits")
        op.drop_table("outfits")

    if "clothing_items" in tables:
        op.drop_index(op.f("ix_clothing_items_user_id"), table_name="clothing_items")
        op.drop_index(op.f("ix_clothing_items_id"), table_name="clothing_items")
        op.drop_table("clothing_items")

    if "users" in tables:
        op.drop_index(op.f("ix_users_id"), table_name="users")
        op.drop_index(op.f("ix_users_email"), table_name="users")
        op.drop_table("users")
