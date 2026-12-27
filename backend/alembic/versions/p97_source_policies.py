"""Append-only external-model permissions per source; no row means deny everything."""

import sqlalchemy as sa
from alembic import op

revision = "p97"
down_revision = "p96"


def upgrade():
    op.create_table(
        "source_policies",
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("paths_symbols", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("documents", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("code", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("development", sa.Boolean(), server_default="0", nullable=False),
    )


def downgrade():
    op.drop_table("source_policies")
