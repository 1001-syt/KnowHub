"""Caller holds the project or account lock. Never wait for network in this transaction."""

from app.db.models import Job
from app.jobs import lifecycle
from sqlalchemy import select


def invalidate(s, reason, *conditions):
    stmt = (
        select(Job.id)
        .where(
            Job.kind.in_(("answer", "overview")), Job.state.in_(("queued", "running")), *conditions
        )
        .order_by(Job.conversation_id, Job.id)
    )
    for jid in s.scalars(stmt).all():
        try:
            lifecycle.cancel(s, jid, reason)
        except lifecycle.Conflict:
            continue
