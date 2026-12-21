"""Create questions."""

import sqlalchemy as sa
from alembic import op

revision = "p56"
down_revision = "p48"


def upgrade():
    op.create_table(
        "questions",
        sa.Column("job_id", sa.String(length=32), nullable=False),
        sa.Column("model_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(length=2000), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_configurations.id"],
        ),
        sa.PrimaryKeyConstraint("job_id"),
    )


def downgrade():
    op.drop_table("questions")
