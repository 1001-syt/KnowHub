import sqlalchemy as sa
from alembic import op

revision = "p153"
down_revision = "p149"


def upgrade():
    op.add_column(
        "repositories", sa.Column("generation", sa.Integer, nullable=False, server_default="1")
    )
    op.add_column("repositories", sa.Column("stage", sa.String(32)))
    op.add_column("source_stages", sa.Column("remote", sa.JSON))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM repositories LIMIT 1")):
        raise RuntimeError("Restore pre-sync backup")
    op.drop_column("source_stages", "remote")
    op.drop_column("repositories", "stage")
    op.drop_column("repositories", "generation")
