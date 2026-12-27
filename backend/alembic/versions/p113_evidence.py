"""Keep static manifest observations with the exact immutable original."""

import sqlalchemy as sa
from alembic import op

revision = "p113"
down_revision = "p111"


def upgrade():
    op.add_column("file_versions", sa.Column("facts", sa.JSON(), nullable=True))


def downgrade():
    # MySQL commits DDL immediately. Refuse before dropping evidence, not at p111.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM jobs WHERE kind='source' LIMIT 1")):
        raise RuntimeError("Restore the pre-upgrade backup to retain source evidence")
    op.drop_column("file_versions", "facts")
