"""Durable per-source scheduling. Queue messages contain only the source ID."""

from datetime import timedelta

from app.db.models import Repository, Source
from app.jobs import lifecycle
from app.repositories import RemoteError
from sqlalchemy import select

ACTIVE = ("queued", "sent", "fetching", "importing", "limited", "retry")


def dispatch(s, send):
    now = lifecycle.now(s)
    row = s.scalar(
        select(Repository)
        .join(Source)
        .where(
            Source.enabled,
            Repository.next_at <= now,
            Repository.status.in_(("ready", "queued", "sent", "fetching", "limited", "retry")),
        )
        .order_by(Repository.next_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if row:
        if row.status == "fetching":
            # Fence an expired worker before sending a replacement.
            row.generation += 1
        if row.attempts >= 3:
            row.status, row.next_at = "failed", None
            return
        row.status = "sent"
        row.next_at = now + timedelta(minutes=2)
        send(row.source_id)


def fetch(factory, sid):
    from app.jobs.repository_sync import sync

    with factory.begin() as s:
        row = s.get(Repository, sid, with_for_update=True)
        if not row or row.status != "sent":
            return
        row.status = "fetching"
        row.next_at = lifecycle.now(s) + timedelta(minutes=12)
        row.attempts += 1
        generation = row.generation
    try:
        sync(factory, sid, generation)
        return
    except RemoteError as exc:
        reason = str(exc)
        delay = getattr(exc, "delay", 0)
    except Exception:  # noqa: BLE001 - do not serialize provider exceptions in Celery
        reason, delay = "invalid", 0
    with factory.begin() as s:
        row = s.get(Repository, sid, with_for_update=True)
        if not row or row.generation != generation or row.status != "fetching":
            return
        row.next_at = None
        if reason in ("limited", "unavailable") and row.attempts < 3:
            row.next_at = lifecycle.now(s) + timedelta(
                seconds=max(delay, 15 * 2 ** (row.attempts - 1))
            )
            row.status = "limited" if reason == "limited" else "retry"
        else:
            row.status = (
                reason if reason in ("denied", "branch", "identity", "incomplete") else "failed"
            )
