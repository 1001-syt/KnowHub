import sqlalchemy as sa
from alembic import op

revision = "p220"
down_revision = "p160"


def upgrade():
    op.create_table(
        "knowledge_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index(
        "ix_knowledge_subject", "knowledge_entries", ["project_id", "action", "subject"]
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM knowledge_entries LIMIT 1")):
        raise RuntimeError("Restore pre-knowledge backup")
    op.drop_table("knowledge_entries")
