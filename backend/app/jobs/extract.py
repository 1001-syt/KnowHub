"""Durable extraction requests and receipts. No model or prompt is involved."""

from datetime import timedelta

from app.db.models import KnowledgeEntry as Entry
from app.db.models import Membership, Project
from app.domain.access import memberships
from app.knowledge import catalog as kb
from app.knowledge import extraction
from app.knowledge.document_facts import lines
from sqlalchemy import exists, func, select
from sqlalchemy.orm import aliased


def enqueue(s, pid, uid, key):
    subject = f"{extraction.RULE}:{key}"
    if not s.scalar(select(Entry.id).filter_by(project_id=pid, action="extract", subject=subject)):
        kb.record(s, pid, uid, "extract", subject, key=key, rule=extraction.RULE)


def dispatch(s, app, delay=60):
    receipt = aliased(Entry)
    cutoff = s.scalar(select(func.utc_timestamp())) - timedelta(seconds=delay)
    busy = exists().where(
        receipt.project_id == Entry.project_id,
        receipt.subject == Entry.subject,
        (receipt.action == "extracted")
        | ((receipt.action == "extract_sent") & (receipt.created_at > cutoff)),
    )
    requests = list(
        s.scalars(
            select(Entry)
            .where(Entry.action == "extract", ~busy)
            .order_by(Entry.id)
            .limit(32)
            .with_for_update(skip_locked=True)
        )
    )
    for req in requests:
        app.send_task("knowhub.extract", args=[req.id], queue="documents", retry=False)
        kb.record(s, req.project_id, req.actor_id, "extract_sent", req.subject)
    return len(requests)


def run(factory, eid):
    with factory.begin() as s:
        req = s.get(Entry, eid)
        if not req or req.action != "extract":
            return
        pid, uid, key = req.project_id, req.actor_id, req.data["key"]
        s.get(Project, pid, with_for_update=True)
        if s.scalar(
            select(Entry.id).filter_by(project_id=pid, action="extracted", subject=req.subject)
        ):
            return
        eligible = s.scalar(
            memberships(uid).where(Membership.project_id == pid, Membership.role == "owner")
        )
        item = kb.catalog(s, pid, uid).get(key) if eligible else None
        count = 0
        if (
            item
            and item["current"]
            and item["category"] == "document"
            and item["status"] not in ("retired", "replaced")
            and req.data["rule"] == extraction.RULE
        ):
            text = "\n".join(line for _, line in lines(s, pid, item))
            for row in extraction.extract(key, text):
                subject = f"{req.subject}:{row['ref']['first']}"
                kb.record(s, pid, uid, "candidate", subject, **row)
                count += 1
        kb.record(s, pid, uid, "extracted", req.subject, count=count)
