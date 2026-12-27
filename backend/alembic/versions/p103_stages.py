"""Private owner-bound, short-lived project uploads."""

import sqlalchemy as sa
from alembic import op

revision = "p103"
down_revision = "p97"


def upgrade():
    op.create_table(
        "source_stages",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False, index=True),
        sa.ForeignKeyConstraint(["project_id", "source_id"], ["sources.project_id", "sources.id"]),
    )


def downgrade():
    op.drop_table("source_stages")
