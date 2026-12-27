"""Pin source snapshots and defer their guides."""

import sqlalchemy as sa
from alembic import op

revision = "p127"
down_revision = "p126"


def upgrade():
    op.add_column("source_requests", sa.Column("seal", sa.JSON))
    op.add_column("knowledge_revisions", sa.Column("snapshots", sa.JSON))
    op.add_column(
        "knowledge_revisions",
        sa.Column("source_pending", sa.Boolean, server_default="0", nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM knowledge_revisions WHERE source_pending LIMIT 1")
    ):
        raise RuntimeError("Restore pre-release backup")
    op.drop_column("knowledge_revisions", "source_pending")
    op.drop_column("knowledge_revisions", "snapshots")
    op.drop_column("source_requests", "seal")
