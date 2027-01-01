"""The queue carries one identifier. Only a final, authorized transaction publishes."""

from app.db.models import KnowledgeEntry
from app.knowledge.catalog import record
from app.knowledge.research import collect, task
from fastapi import HTTPException
from sqlalchemy import select


def outcome(s, tid):
    return s.scalar(
        select(KnowledgeEntry).where(
            KnowledgeEntry.subject == str(tid),
            KnowledgeEntry.action.in_(("result", "stale", "failed")),
        )
    )


def save(factory, tid, uid, groups, model_used=False):
    with factory.begin() as s:
        row = s.get(KnowledgeEntry, tid, with_for_update=True)
        task(s, tid, uid)
        if not outcome(s, tid):
            from app.knowledge.research import compare

            suggestion = compare(s, uid, row.data["question"], groups, row.data)
            for g in groups:
                docs = {ref["document_id"] for ref in g["refs"] if ref.get("document_id")}
                docs.update(row.data.get("dependencies", {}).get(str(g["project_id"]), []))
                g["dependencies"] = sorted(docs)
            record(
                s,
                row.project_id,
                uid,
                "result",
                str(tid),
                groups=groups,
                suggestion=suggestion,
                model_used=model_used,
            )


def execute(factory, tid):
    with factory.begin() as s:
        row = s.get(KnowledgeEntry, tid, with_for_update=True)
        if not row or row.action != "research" or outcome(s, tid):
            return
        uid = row.actor_id
        if row.data.get("external"):
            if s.scalar(
                select(KnowledgeEntry.id).filter_by(action="model_claim", subject=str(tid))
            ):
                return
            record(s, row.project_id, uid, "model_claim", str(tid))
    try:
        groups = collect(factory, tid, uid)
        model_used = False
        if row.data.get("external"):
            from app.jobs.research_model import prioritize

            model_used = bool(prioritize(factory, tid, uid, groups))
        save(factory, tid, uid, groups, model_used)
        return "done"
    except HTTPException:
        state = "stale"
    except Exception:  # noqa: BLE001 - no user content or worker details in Celery results
        state = "failed"
    with factory.begin() as s:
        row = s.get(KnowledgeEntry, tid, with_for_update=True)
        if not outcome(s, tid):
            record(s, row.project_id, uid, state, str(tid))
    return state
