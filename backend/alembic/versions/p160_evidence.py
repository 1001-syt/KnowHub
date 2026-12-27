import sqlalchemy as sa
from alembic import op

revision = "p160"
down_revision = "p157"


def upgrade():
    op.create_table(
        "development_evidence",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("attempt_id", sa.String(32), sa.ForeignKey("job_attempts.id"), nullable=False),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column(
            "snapshot_id", sa.String(32), sa.ForeignKey("source_requests.id"), nullable=False
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM development_evidence LIMIT 1")):
        raise RuntimeError("Restore pre-evidence backup")
    op.drop_table("development_evidence")
