"""store clothing images by server-generated storage key

Replaces the free-text ``clothing_items.image_uri`` column with ``image_key``, the
server-generated filename (``<uuid4 hex>.<ext>``) of the item's image in IMAGE_STORAGE_DIR.
The API computes ``image_uri`` from the key; it is no longer stored. (Issue #10.)

DATA LOSS WARNING
-----------------
Upgrading DROPS the ``image_uri`` column and permanently deletes every value in it. Those
values were client-supplied strings (in practice Android device-local file paths), which never
pointed to a file on the server. Back up the database before upgrading (README "Deploying an
update"); the backup is the only way to recover them.

The downgrade CANNOT restore the original values. It re-creates ``image_uri`` and fills it only
for items that have a server-stored image, with ``/items/{id}/image?key=<image_key>``; every
other row gets NULL. Upgrading again reads the key back from that value, so server-stored
images survive a downgrade followed by an upgrade. Image files on disk are never touched.

Revision ID: 20261124_0003
Revises: 20261029_0002
Create Date: 2026-11-24 00:00:00
"""

import logging
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20261124_0003"
down_revision: Union[str, Sequence[str], None] = "20261029_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

# Written by downgrade(); the only image_uri values upgrade() converts back into keys.
DOWNGRADED_URI = re.compile(r"^/items/(\d+)/image\?key=([0-9a-f]{32}\.(?:jpg|png|webp))$")

items = sa.table(
    "clothing_items",
    sa.column("id", sa.Integer),
    sa.column("image_uri", sa.String),
    sa.column("image_key", sa.String(64)),
)


def _columns(bind) -> set:
    return {column["name"] for column in sa.inspect(bind).get_columns("clothing_items")}


def _drop_column(bind, name: str) -> None:
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("clothing_items") as batch_op:
            batch_op.drop_column(name)
    else:
        op.drop_column("clothing_items", name)


def upgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)

    if "image_key" not in columns:
        op.add_column("clothing_items", sa.Column("image_key", sa.String(length=64), nullable=True))

    if "image_uri" in columns:
        rows = bind.execute(sa.select(items.c.id, items.c.image_uri).where(items.c.image_uri.isnot(None))).all()
        restored = 0
        for item_id, image_uri in rows:
            match = DOWNGRADED_URI.match(image_uri)
            if match and int(match.group(1)) == item_id:
                bind.execute(items.update().where(items.c.id == item_id).values(image_key=match.group(2)))
                restored += 1
        discarded = len(rows) - restored
        if discarded:
            logger.warning(
                "Dropping clothing_items.image_uri: discarding %d client-supplied value(s). "
                "They cannot be restored by a downgrade; only a database backup has them.",
                discarded,
            )
        if restored:
            logger.info("Restored %d image key(s) from a previous downgrade.", restored)
        _drop_column(bind, "image_uri")


def downgrade() -> None:
    bind = op.get_bind()
    columns = _columns(bind)

    if "image_uri" not in columns:
        op.add_column("clothing_items", sa.Column("image_uri", sa.String(), nullable=True))

    if "image_key" in columns:
        # The values dropped by upgrade() are gone. Only server-stored images get a value back.
        rows = bind.execute(sa.select(items.c.id, items.c.image_key).where(items.c.image_key.isnot(None))).all()
        for item_id, image_key in rows:
            bind.execute(
                items.update()
                .where(items.c.id == item_id)
                .values(image_uri=f"/items/{item_id}/image?key={image_key}")
            )
        _drop_column(bind, "image_key")
