"""One transaction per send. Lost acknowledgements permit redelivery."""

import time

from app.db.models import Job, Outbox
from sqlalchemy import func, select


def deliver(s, send, kinds):
    row = s.execute(
        select(Outbox, Job.kind)
        .join(Job)
        .where(Outbox.sent_at.is_(None), Job.kind.in_(kinds), Job.state == "queued")
        .order_by(Job.created_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).first()
    if not row:
        return None
    record, kind = row
    send(record.job_id, kind)
    record.sent_at = func.now()
    return record.job_id


def reconcile(s):
    """Recover missing rows or unclaimed deliveries. Never take over a running attempt."""
    from datetime import timedelta

    cutoff = s.scalar(select(func.now())) - timedelta(minutes=10)
    queued = s.scalars(
        select(Job.id)
        .outerjoin(Outbox)
        .where(Job.state == "queued", (Outbox.job_id.is_(None)) | (Outbox.sent_at < cutoff))
        .order_by(Job.created_at, Job.id)
        .limit(100)
        .with_for_update(skip_locked=True)
    ).all()
    for jid in queued:
        row = s.get(Outbox, jid, populate_existing=True)
        if row is None:
            s.add(Outbox(job_id=jid))
        else:
            row.sent_at = None
    s.flush()
    return len(queued)


def main():
    import logging

    from app.jobs.events import purge
    from app.jobs.lifecycle import reap
    from app.jobs.stage_cleanup import collect
    from app.jobs.worker import HANDLERS, app, publish, sessions
    from kombu.exceptions import OperationalError
    from sqlalchemy.exc import OperationalError as DatabaseError

    next_scan = next_purge = 0
    while True:
        try:
            at = time.monotonic()
            if at >= next_scan:
                with sessions().begin() as s:
                    reap(s)
                with sessions().begin() as s:
                    reconcile(s)
                from app.jobs.repository_schedule import dispatch

                with sessions().begin() as s:
                    dispatch(
                        s,
                        lambda sid: app.send_task(
                            "knowhub.fetch", args=[sid], queue="documents", retry=False
                        ),
                    )
                from app.jobs import extract

                with sessions().begin() as s:
                    extract.dispatch(s, app)
                next_scan = at + 5
            if at >= next_purge:
                with sessions().begin() as s:
                    purge(s)
                with sessions().begin() as s:
                    collect(s)
                next_purge = at + 3600
            with sessions().begin() as s:
                sent = deliver(s, lambda jid, kind: publish(app, jid, kind), HANDLERS)
            if not sent:
                time.sleep(1)
        except (OperationalError, DatabaseError):
            logging.getLogger(__name__).warning("Dispatch unavailable, retrying")
            time.sleep(5)


if __name__ == "__main__":
    main()
