"""Keep each code source's logical paths separate from manually uploaded documents."""

import sqlalchemy as sa
from alembic import op

revision = "p95"
down_revision = "p67"


def upgrade():
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("kind", sa.Enum("directory", "zip", "github", "gitlab"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="1", nullable=False),
        sa.UniqueConstraint("project_id", "id"),
    )
    op.create_table(
        "source_paths",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("path", sa.String(640, collation="utf8mb4_0900_bin"), nullable=False),
        sa.UniqueConstraint("source_id", "path"),
    )


def downgrade():
    op.drop_table("source_paths")
    op.drop_table("sources")
