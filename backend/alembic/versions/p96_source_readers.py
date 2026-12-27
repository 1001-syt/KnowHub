"""Tie each source grant to a live membership of the same project."""

import sqlalchemy as sa
from alembic import op

revision = "p96"
down_revision = "p95"


def upgrade():
    op.create_table(
        "source_readers",
        sa.Column("source_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["project_id", "source_id"], ["sources.project_id", "sources.id"]),
        sa.ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["memberships.project_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_source_readers_member", "source_readers", ["project_id", "user_id"])


def downgrade():
    op.drop_table("source_readers")
