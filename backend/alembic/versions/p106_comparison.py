"""Read-only source comparison input and the review made at upload time."""

import sqlalchemy as sa
from alembic import op

revision = "p106"
down_revision = "p103"


def upgrade():
    op.add_column("sources", sa.Column("comparison", sa.JSON(), nullable=True))
    op.add_column("source_stages", sa.Column("review", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("source_stages", "review")
    op.drop_column("sources", "comparison")
