import sqlalchemy as sa
from alembic import op

revision = "p157"
down_revision = "p155"


def upgrade():
    for name in ("since", "until"):
        op.add_column("repositories", sa.Column(name, sa.String(10)))
    op.add_column("source_stages", sa.Column("records", sa.JSON()))


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM source_stages WHERE records IS NOT NULL LIMIT 1")
    ) or op.get_bind().scalar(
        sa.text("SELECT 1 FROM repositories WHERE since IS NOT NULL LIMIT 1")
    ):
        raise RuntimeError("Restore pre-records backup")
    op.drop_column("source_stages", "records")
    for name in ("since", "until"):
        op.drop_column("repositories", name)
