"""Source range offered to one attempt."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGTEXT

revision = "p133"
down_revision = "p127"


def upgrade():
    op.create_table(
        "source_evidence",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("attempt_id", sa.String(32), sa.ForeignKey("job_attempts.id"), nullable=False),
        sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column(
            "snapshot_id", sa.String(32), sa.ForeignKey("source_requests.id"), nullable=False
        ),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("file_versions.id"), nullable=False),
        sa.Column("path", sa.String(640, collation="utf8mb4_0900_bin"), nullable=False),
        sa.Column("commit_sha", sa.String(64)),
        sa.Column("symbol", LONGTEXT),
        *(sa.Column(n, sa.Integer, nullable=False) for n in ("first", "last", "start", "end")),
        sa.Column("digest", sa.String(64), nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM source_evidence LIMIT 1")):
        raise RuntimeError("Restore pre-citation backup")
    op.drop_table("source_evidence")
