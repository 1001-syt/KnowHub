import sqlalchemy as sa
from alembic import op

revision = "p155"
down_revision = "p154"


def upgrade():
    op.create_table(
        "repository_grants",
        sa.Column(
            "source_id", sa.Integer, sa.ForeignKey("repositories.source_id"), primary_key=True
        ),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("encrypted", sa.Text, nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM repositories LIMIT 1")):
        raise RuntimeError("Restore pre-repository backup")
    op.drop_table("repository_grants")
