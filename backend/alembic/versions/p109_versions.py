"""Private originals belong to one source, batch and path."""

import sqlalchemy as sa
from alembic import op

revision = "p109"
down_revision = "p107"


def upgrade():
    for table, name in (
        ("source_paths", "uq_path_source_id"),
        ("source_stages", "uq_stage_source_id"),
    ):
        op.create_unique_constraint(name, table, ["source_id", "id"])
    op.create_table(
        "file_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("stage_id", sa.String(32), nullable=False),
        sa.Column("path_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("commit_sha", sa.String(64)),
        sa.UniqueConstraint("stage_id", "path_id"),
        sa.ForeignKeyConstraint(
            ["source_id", "stage_id"], ["source_stages.source_id", "source_stages.id"]
        ),
        sa.ForeignKeyConstraint(
            ["source_id", "path_id"], ["source_paths.source_id", "source_paths.id"]
        ),
    )
    op.create_index("ix_file_version_path", "file_versions", ["source_id", "path_id"])


def downgrade():
    op.drop_table("file_versions")
    op.drop_constraint("uq_stage_source_id", "source_stages", type_="unique")
    op.drop_constraint("uq_path_source_id", "source_paths", type_="unique")
