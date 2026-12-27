"""One candidate manifest per confirmed source request."""

import sqlalchemy as sa
from alembic import op

revision = "p110"
down_revision = "p109"


def upgrade():
    op.create_table(
        "snapshot_files",
        sa.Column(
            "request_id", sa.String(32), sa.ForeignKey("source_requests.id"), primary_key=True
        ),
        sa.Column("path", sa.String(640, collation="utf8mb4_0900_bin"), primary_key=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("file_versions.id")),
        sa.Column("moved_from", sa.String(640)),
    )


def downgrade():
    op.drop_table("snapshot_files")
