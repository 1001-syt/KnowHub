"""Create guide_points."""

import sqlalchemy as sa
from alembic import op

revision = "p67"
down_revision = "p66"


def upgrade():
    op.create_table(
        "guide_points",
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id", "position"],
            ["document_chunks.version_id", "document_chunks.position"],
        ),
        sa.PrimaryKeyConstraint("version_id", "position"),
    )


def downgrade():
    op.drop_table("guide_points")
