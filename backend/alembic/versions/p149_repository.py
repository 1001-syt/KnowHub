"""Owner-managed repository credentials, independent of model configurations."""

import sqlalchemy as sa
from alembic import op

revision = "p149"
down_revision = "p147"


def upgrade():
    op.create_table(
        "repositories",
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), primary_key=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("address", sa.String(128), nullable=False),
        sa.Column("repository", sa.String(512), nullable=False),
        sa.Column("remote_id", sa.String(64), nullable=False),
        sa.Column("branch", sa.String(255), nullable=False),
        sa.Column("scope", sa.String(640), nullable=False),
        sa.Column("encrypted", sa.Text, nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM repositories LIMIT 1")):
        raise RuntimeError("Restore pre-repository backup")
    op.drop_table("repositories")
