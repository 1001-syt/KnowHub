"""Search material is private until its snapshot is published."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGTEXT

revision = "p126"
down_revision = "p125"


def upgrade():
    op.add_column("snapshot_files", sa.Column("indexed_rows", sa.Integer))
    op.create_table(
        "source_hits",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "snapshot_id", sa.String(32), sa.ForeignKey("source_requests.id"), nullable=False
        ),
        sa.Column("version_id", sa.Integer, sa.ForeignKey("file_versions.id"), nullable=False),
        sa.Column("path", sa.String(640, collation="utf8mb4_0900_bin"), nullable=False),
        sa.Column("name", LONGTEXT(collation="utf8mb4_0900_bin"), nullable=False),
        *(
            sa.Column(n, LONGTEXT(collation="utf8mb4_0900_bin"), nullable=False)
            for n in ("owner", "terms", "notes", "body")
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("first", sa.Integer, nullable=False),
        sa.Column("last", sa.Integer, nullable=False),
    )
    op.create_index(
        "ix_hit_name", "source_hits", ["snapshot_id", "name"], mysql_length={"name": 160}
    )
    op.create_index("ix_hit_version", "source_hits", ["snapshot_id", "version_id"])
    op.create_index(
        "ft_source",
        "source_hits",
        ["path", "name", "terms", "notes", "body"],
        mysql_prefix="FULLTEXT",
        mysql_with_parser="ngram",
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM source_hits LIMIT 1")):
        raise RuntimeError("Restore pre-index backup")
    op.drop_table("source_hits")
    op.drop_column("snapshot_files", "indexed_rows")
