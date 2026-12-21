"""Temporary progress, never a published result."""

from app.db.models import Job, JobEvent
from app.jobs.lifecycle import current
from sqlalchemy import delete, func, select, text


def append(s, jid, aid, kind, value):
    if kind not in ("status", "delta") or not value or len(value) > 8192:
        raise ValueError("invalid event")
    job = current(s, jid, aid)
    job.last_event += 1
    s.add(JobEvent(job_id=jid, seq=job.last_event, attempt_id=aid, kind=kind, text=value))
    return job.last_event


def purge(s):
    terminal = select(Job.id).where(Job.state.in_(("succeeded", "failed", "cancelled")))
    return s.execute(
        delete(JobEvent)
        .where(
            JobEvent.job_id.in_(terminal), JobEvent.created_at < func.now() - text("INTERVAL 1 DAY")
        )
        .execution_options(synchronize_session=False)
    ).rowcount
