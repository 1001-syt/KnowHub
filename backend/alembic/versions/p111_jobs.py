"""Queue confirmed imports, including existing requests that were waiting at p107."""

import sqlalchemy as sa
from alembic import op

revision = "p111"
down_revision = "p110"
before = sa.Enum("answer", "import", "overview")
after = sa.Enum("answer", "import", "overview", "source")


def upgrade():
    op.alter_column("jobs", "kind", existing_type=before, type_=after, existing_nullable=False)
    op.execute("""INSERT INTO jobs (id, project_id, user_id, kind, request_key, state, attempts)
        SELECT r.id, s.project_id, s.user_id, 'source', s.id, 'queued', 0
        FROM source_requests r JOIN source_stages s ON s.id=r.stage_id
        WHERE r.state='pending' AND s.state='confirmed'""")
    op.execute("""INSERT INTO job_outbox (job_id) SELECT id FROM jobs WHERE kind='source'""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM jobs WHERE kind='source' LIMIT 1")):
        raise RuntimeError("Restore the pre-upgrade backup to retain source job history")
    op.alter_column("jobs", "kind", existing_type=after, type_=before, existing_nullable=False)
