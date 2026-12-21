"""Create evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "p57"
down_revision = "p56"


def upgrade():
    op.create_table(
        "evidence",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("attempt_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("blocks", mysql.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["job_attempts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade():
    op.drop_table("evidence")
