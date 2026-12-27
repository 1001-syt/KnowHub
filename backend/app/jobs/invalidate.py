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


def source_changed(s, pid, sid, uid=None):
    """Invalidate affected answers and scoped overviews while holding the project lock."""
    from app.db.models import Membership, Project, Revision, Source, SourceReader

    project = s.get(Project, pid)
    if not project.revision:
        return
    pins = s.get(Revision, (pid, project.revision)).snapshots or {}
    if str(sid) not in pins or not s.get(Source, sid).enabled:
        return
    readers = select(Membership.user_id).where(
        Membership.project_id == pid,
        (Membership.role == "owner")
        | Membership.user_id.in_(select(SourceReader.user_id).where(SourceReader.source_id == sid)),
    )
    if uid is not None:
        readers = readers.where(Membership.user_id == uid)
    invalidate(
        s,
        "access_changed",
        Job.project_id == pid,
        (Job.kind == "answer") | Job.request_key.startswith("sg:"),
        Job.user_id.in_(readers),
    )
