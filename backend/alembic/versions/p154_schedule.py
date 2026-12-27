import sqlalchemy as sa
from alembic import op

revision = "p154"
down_revision = "p153"


def upgrade():
    op.add_column(
        "repositories", sa.Column("status", sa.String(24), nullable=False, server_default="ready")
    )
    for name in ("attempts", "minutes"):
        op.add_column(
            "repositories", sa.Column(name, sa.Integer, nullable=False, server_default="0")
        )
    for name in ("next_at", "success_at"):
        op.add_column("repositories", sa.Column(name, sa.DateTime))


def downgrade():
    for name in ("status", "attempts", "minutes", "next_at", "success_at"):
        op.drop_column("repositories", name)
