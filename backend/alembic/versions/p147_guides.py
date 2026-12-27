"""Partition shared source overviews by material revision and access scope."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import JSON

revision = "p147"
down_revision = "p133"


def upgrade():
    prior = next(
        item["name"]
        for item in sa.inspect(op.get_bind()).get_unique_constraints("guides")
        if item["column_names"] == ["project_id", "revision"]
    )
    op.create_unique_constraint(
        "uq_guide_configuration", "guides", ["project_id", "revision", "model_id", "prompt"]
    )
    op.drop_index(prior, table_name="guides")
    op.create_table(
        "source_guides",
        sa.Column("project_id", sa.Integer, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("scope", sa.String(64), primary_key=True),
        sa.Column("job_id", sa.String(32), sa.ForeignKey("jobs.id"), nullable=False, unique=True),
        sa.Column("generated_at", sa.DateTime),
        sa.Column("content", JSON),
        sa.ForeignKeyConstraint(
            ["project_id", "revision"],
            ["knowledge_revisions.project_id", "knowledge_revisions.number"],
        ),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM source_guides LIMIT 1")):
        raise RuntimeError("Restore pre-guide backup")
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM guides GROUP BY project_id, revision HAVING COUNT(*)>1 LIMIT 1")
    ):
        raise RuntimeError("Restore pre-guide backup")
    op.create_unique_constraint("project_id", "guides", ["project_id", "revision"])
    op.drop_index("uq_guide_configuration", table_name="guides")
    op.drop_table("source_guides")
