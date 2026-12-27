"""A confirmation is one durable request. Not wired to the Markdown queue."""

import sqlalchemy as sa
from alembic import op

revision = "p107"
down_revision = "p106"


def upgrade():
    op.create_table(
        "source_requests",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "stage_id",
            sa.String(32),
            sa.ForeignKey("source_stages.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("decisions", sa.JSON(), nullable=False),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("source_requests")
