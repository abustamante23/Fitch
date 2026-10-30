"""add_updated_at_to_users

Revision ID: 20261029_0002
Revises: 20261013_0001
Create Date: 2026-10-29 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20261029_0002"
down_revision: Union[str, Sequence[str], None] = "20261013_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _assert_supported_updated_at_type(column_type: sa.types.TypeEngine) -> None:
    type_name = column_type.__class__.__name__.lower()
    if "datetime" in type_name or "timestamp" in type_name:
        return
    raise RuntimeError(
        f"users.updated_at exists with unsupported type {column_type!r}. "
        "Manual intervention is required before running this migration."
    )


def _set_not_null(bind: sa.engine.Connection, existing_type: sa.types.TypeEngine) -> None:
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("users") as batch_op:
            batch_op.alter_column("updated_at", existing_type=existing_type, nullable=False)
    else:
        op.alter_column("users", "updated_at", existing_type=existing_type, nullable=False)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"]: col for col in inspector.get_columns("users")}

    if "updated_at" not in columns:
        op.add_column("users", sa.Column("updated_at", sa.DateTime(), nullable=True))
        existing_type = sa.DateTime()
    else:
        existing_type = columns["updated_at"]["type"]
        _assert_supported_updated_at_type(existing_type)

    op.execute(
        sa.text(
            "UPDATE users "
            "SET updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP) "
            "WHERE updated_at IS NULL"
        )
    )

    _set_not_null(bind, existing_type)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("users")}
    if "updated_at" in columns:
        op.drop_column("users", "updated_at")
