"""Create answers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "p58"
down_revision = "p57"


def upgrade():
    op.create_table(
        "answers",
        sa.Column("job_id", sa.String(length=32), nullable=False),
        sa.Column("content", mysql.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
        ),
        sa.PrimaryKeyConstraint("job_id"),
    )


def downgrade():
    op.drop_table("answers")
