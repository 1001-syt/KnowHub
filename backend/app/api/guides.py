from uuid import uuid4

from app.api.auth import Ready, Session
from app.db.models import Guide, Job, Project, RevisionEntry
from app.domain.access import authorize, require_owner
from app.jobs.failures import message
from app.jobs.lifecycle import submit
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

router = APIRouter(prefix="/api/projects/{pid}/guide")


async def latest(s, p):
    return await s.scalar(
        select(Job)
        .filter_by(project_id=p.id, revision=p.revision, kind="overview")
        .order_by(Job.state.in_(("running", "queued")).desc(), Job.created_at.desc(), Job.id.desc())
        .limit(1)
    )


async def populated(s, p):
    return await s.scalar(
        select(RevisionEntry).filter_by(project_id=p.id, number=p.revision).limit(1)
    )


def view(g):
    return {
        "revision": g.revision,
        "content": g.content,
        "generated_at": g.generated_at.isoformat() + "Z",
        "uploaded_at": g.uploaded_at.isoformat() + "Z",
        "published_at": g.published_at.isoformat() + "Z",
        "model_id": g.model_id,
        "prompt": g.prompt,
    }


@router.get("")
async def overview(pid: int, user: Ready, s: Session):
    p = await s.get(Project, pid, with_for_update={"read": True})
    await authorize(s, pid, user.id, "content")
    from app.knowledge.source_query import availability

    state = await availability(s, pid, user.id, p.revision)
    if state == "sources":
        return {"state": "pending", "revision": p.revision, "guide": None}
    if state == "empty":
        return {"state": "empty", "revision": p.revision, "guide": None}
    g = await s.scalar(
        select(Guide)
        .where(
            Guide.project_id == pid,
            Guide.revision >= p.last_deletion_revision,
            Guide.revision <= p.revision,
        )
        .order_by(Guide.revision.desc())
        .limit(1)
    )
    stale = bool(g and g.revision != p.revision)
    job = await latest(s, p)
    failed = job and job.state in ("failed", "cancelled")
    return {
        "stale": stale,
        "state": "ready" if g and not stale else "failed" if failed else "generating",
        "revision": p.revision,
        "guide": view(g) if g else None,
        "message": message(job.reason) if failed else None,
    }


@router.post("/retry", status_code=202)
async def retry(pid: int, user: Ready, s: Session):
    p = await s.get(Project, pid, with_for_update=True)
    await require_owner(s, pid, user.id)
    j = await latest(s, p)
    if (
        not j
        or j.state not in ("failed", "cancelled")
        or not await populated(s, p)
        or await s.scalar(select(Guide).filter_by(project_id=pid, revision=p.revision))
    ):
        raise HTTPException(409)
    jid = await s.run_sync(submit, pid, user.id, "overview", uuid4().hex)
    await s.commit()
    return {"id": jid}
