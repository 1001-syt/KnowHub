"""Identify review chains without changing record IDs, timestamps or references."""

from collections import Counter
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

revision = "p241"
down_revision = "p220"


def migrate(connection):
    entries = sa.table(
        "knowledge_entries",
        sa.column("id"),
        sa.column("project_id"),
        sa.column("subject"),
        sa.column("action"),
        sa.column("data", sa.JSON),
    )
    rows = connection.execute(
        sa.select(entries).where(entries.c.action == "experience").order_by(entries.c.id)
    ).all()
    counts = Counter((r.project_id, r.subject) for r in rows if not r.data.get("previous"))
    chains = {}
    changed = 0
    for r in rows:
        d = r.data
        key = (r.project_id, r.subject)
        parent = chains.get((*key, d.get("previous")))
        event = (
            d.get("event_id")
            or parent
            or uuid5(NAMESPACE_URL, f"knowhub/{r.project_id}/experience/{r.id}").hex
        )
        chains[(*key, r.id)] = event
        if "event_id" in d:
            continue
        data = dict(d, event_id=event)
        if counts[key] != 1 or (d.get("previous") and not parent):
            data["identity_review"] = True
        connection.execute(entries.update().where(entries.c.id == r.id).values(data=data))
        changed += 1
    return changed


def upgrade():
    migrate(op.get_bind())


def downgrade():
    # p220 ignores additional JSON fields. Preserve immutable review metadata.
    pass
