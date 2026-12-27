"""Cache static syntax privately and bind it to each candidate file."""

import sqlalchemy as sa
from alembic import op

revision = "p125"
down_revision = "p113"


def upgrade():
    op.create_table(
        "source_analyses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("parser", sa.String(120), nullable=False),
        sa.Column("rule", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.UniqueConstraint(
            "source_id", "digest", "language", "parser", "rule", name="uq_source_analysis"
        ),
    )
    op.add_column("snapshot_files", sa.Column("analysis_id", sa.Integer))
    op.add_column("snapshot_files", sa.Column("analysis", sa.JSON))
    op.add_column("snapshot_files", sa.Column("parser_error", sa.String(32)))
    op.create_foreign_key(
        "fk_snapshot_analysis", "snapshot_files", "source_analyses", ["analysis_id"], ["id"]
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM jobs WHERE kind='source' LIMIT 1")):
        raise RuntimeError("Restore the pre-upgrade backup to retain parsed snapshots")
    op.drop_constraint("fk_snapshot_analysis", "snapshot_files", type_="foreignkey")
    for column in ("analysis_id", "analysis", "parser_error"):
        op.drop_column("snapshot_files", column)
    op.drop_table("source_analyses")
