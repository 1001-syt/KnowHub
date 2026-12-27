"""Shared MySQL transitions. Caller owns the transaction (AsyncSession.run_sync in API)."""

from datetime import timedelta
from secrets import token_hex
from time import time_ns
from uuid import uuid4

from app.db.models import Attempt, Conversation, Job, Outbox, SourceRequest
from app.domain.revisions import snapshot
from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert

LEASE = timedelta(seconds=30)
TIMEOUT = timedelta(minutes=10)
MAX_ATTEMPTS = 3


def now(s):
    return s.scalar(select(func.utc_timestamp()))


class Conflict(Exception):
    """Invalid transition, stale attempt or inconsistent submission."""


def submit(s, pid, uid, kind, key, cid=None):
    if (
        kind not in {"answer", "import", "overview", "source"}
        or (kind == "answer") != (cid is not None)
        or not key.strip()
        or key != key.strip()
        or len(key) > 128
    ):
        raise Conflict
    revision = snapshot(s, pid) if kind not in ("import", "source") else None
    if cid is not None:
        conversation = s.get(Conversation, cid, with_for_update=True, populate_existing=True)
        if not conversation or (conversation.project_id, conversation.user_id) != (pid, uid):
            raise Conflict
        if conversation.active_job_id:
            previous = s.scalar(
                select(Job).filter_by(
                    project_id=pid, user_id=uid, kind=kind, request_key=key, conversation_id=cid
                )
            )
            if previous:
                return previous.id
            raise Conflict
    # MySQL created_at has second precision. Break ties in conversation lock order.
    jid = f"{time_ns() // 1_000_000:012x}{token_hex(10)}" if cid is not None else uuid4().hex
    stmt = insert(Job).values(
        id=jid,
        revision=revision,
        project_id=pid,
        user_id=uid,
        kind=kind,
        request_key=key,
        conversation_id=cid,
    )
    s.execute(stmt.on_duplicate_key_update(id=Job.id))
    job = s.scalars(
        select(Job)
        .filter_by(project_id=pid, user_id=uid, kind=kind, request_key=key)
        .with_for_update()
    ).one()
    if job.conversation_id != cid:
        raise Conflict
    if job.id == jid:
        if cid is not None:
            conversation.active_job_id = jid
        s.add(Outbox(job_id=jid))
        s.flush()
    return job.id


def locked(s, jid):
    s.flush()
    # Match the submission lock order: conversation, then job.
    cid = s.scalar(select(Job.conversation_id).where(Job.id == jid))
    if cid is not None:
        s.get(Conversation, cid, with_for_update=True, populate_existing=True)
    job = s.get(Job, jid, with_for_update=True, populate_existing=True)
    if not job:
        raise Conflict
    return job


def claim(s, jid):
    job = locked(s, jid)
    if job.state != "queued":
        raise Conflict
    job.attempt_id = uuid4().hex
    job.attempts += 1
    delivery = s.get(Outbox, jid)
    if delivery.sent_at is None:
        delivery.sent_at = func.now()
    job.state = "running"
    job.reason = None
    start = now(s)
    s.add(
        Attempt(
            id=job.attempt_id,
            job_id=jid,
            state="running",
            started_at=start,
            lease_until=start + LEASE,
            deadline=start + TIMEOUT,
        )
    )
    s.flush()
    return job.attempt_id


def current(s, jid, aid):
    job = locked(s, jid)
    if job.state != "running" or job.attempt_id != aid:
        raise Conflict
    attempt = s.get(Attempt, aid, populate_existing=True)
    if attempt.state != "running" or min(attempt.lease_until, attempt.deadline) <= now(s):
        raise Conflict
    return job


def renew(s, jid, aid):
    current(s, jid, aid)
    attempt = s.get(Attempt, aid)
    at = now(s)
    if min(attempt.lease_until, attempt.deadline) <= at:
        raise Conflict
    attempt.lease_until = min(at + LEASE, attempt.deadline)


def _end(s, job, state, reason=None, retry=False):
    if job.state == "running":
        attempt = s.get(Attempt, job.attempt_id)
        attempt.state = state
        attempt.reason = reason
        attempt.ended_at = func.utc_timestamp()
    if retry:
        # A crash between the MySQL commit and Celery retry must not strand queued work.
        s.get(Outbox, job.id).sent_at = None
    job.state = "queued" if retry else state
    job.reason = reason
    if job.kind == "source" and not retry and state in ("failed", "cancelled"):
        request = s.get(SourceRequest, job.id, with_for_update=True)
        if request:
            request.state = state
            from app.db.models import Repository, SourceStage

            stage = s.get(SourceStage, request.stage_id)
            if stage.remote:
                row = s.get(Repository, stage.source_id, with_for_update=True)
                if row and row.stage == stage.id:
                    row.status = "failed"
    if not retry and job.conversation_id is not None:
        conversation = s.get(Conversation, job.conversation_id)
        if conversation.active_job_id == job.id:
            conversation.active_job_id = None
    s.flush()


def complete(s, jid, aid, ref):
    job = current(s, jid, aid)
    if not ref:
        raise Conflict
    job.result_ref = ref
    _end(s, job, "succeeded")


def fail(s, jid, aid, reason, *, retry=False):
    job = current(s, jid, aid)
    _end(s, job, "failed", reason, retry and job.attempts < MAX_ATTEMPTS)


def cancel(s, jid, reason):
    job = locked(s, jid)
    if job.state not in ("queued", "running"):
        raise Conflict
    _end(s, job, "cancelled", reason)


def reap(s):
    """Scan candidates, then recheck under the same locks used by publishers."""
    expired = (
        select(Job.id, Attempt.id)
        .join(Attempt, Job.attempt_id == Attempt.id)
        .where(
            Job.state == "running",
            (Attempt.lease_until <= func.utc_timestamp())
            | (Attempt.deadline <= func.utc_timestamp()),
        )
        .order_by(Job.conversation_id, Job.id)
        .limit(100)
    )
    count = 0
    for jid, aid in s.execute(expired).all():
        job = locked(s, jid)
        if job.state != "running" or job.attempt_id != aid:
            continue
        attempt = s.get(Attempt, aid, populate_existing=True)
        at = now(s)
        if min(attempt.lease_until, attempt.deadline) > at:
            continue
        reason = "hard_timeout" if attempt.deadline <= at else "lease_expired"
        _end(s, job, "failed", reason, retry=job.kind == "source" and job.attempts < MAX_ATTEMPTS)
        count += 1
    return count


def retry_timeout(s, jid):
    """Explicit retry after recovery. Never supersede another question."""
    original = s.get(Job, jid)
    if not original or original.kind == "source":  # automatically requeued by reap
        raise Conflict
    if original.kind != "import" and snapshot(s, original.project_id) != original.revision:
        raise Conflict
    job = locked(s, jid)
    if (
        job.state != "failed"
        or job.reason not in ("lease_expired", "hard_timeout")
        or job.attempts >= MAX_ATTEMPTS
    ):
        raise Conflict
    if job.conversation_id is not None:
        conversation = s.get(Conversation, job.conversation_id)
        if conversation.active_job_id:
            raise Conflict
        conversation.active_job_id = jid
    job.state = "queued"
    s.get(Outbox, jid).sent_at = None
    s.flush()
