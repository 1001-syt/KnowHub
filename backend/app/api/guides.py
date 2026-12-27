from uuid import uuid4

from app.api.auth import Ready, Session
from app.db.models import Guide, Job, ModelConfiguration, Project, RevisionEntry
from app.domain.access import authorize, require_owner
from app.jobs.failures import message
from app.jobs.lifecycle import Conflict, submit
from app.knowledge import guide, guide_cache
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

router = APIRouter(prefix="/api/projects/{pid}/guide")


async def latest(s, p):
    return await s.scalar(
        select(Job)
        .filter_by(project_id=p.id, revision=p.revision, kind="overview")
        .where(~Job.request_key.startswith("sg:"))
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
    p = await s.get(Project, pid, with_for_update=True)
    await authorize(s, pid, user.id, "content")
    from app.knowledge.source_query import availability

    state = await availability(s, pid, user.id, p.revision)
    mid = await s.scalar(select(ModelConfiguration.id).filter_by(active=True, verified=True))
    job = None
    if state == "documents":
        job = await latest(s, p)
        if (
            mid
            and (not job or job.state == "succeeded")
            and not await s.scalar(
                select(Guide.job_id).filter_by(
                    project_id=pid, revision=p.revision, model_id=mid, prompt=guide.VERSION
                )
            )
        ):
            await s.run_sync(submit, pid, user.id, "overview", uuid4().hex)
            job = await latest(s, p)
    scoped = await s.run_sync(guide_cache.request, p, user.id)
    if scoped:
        await s.commit()
        return scoped
    if state == "empty":
        return {"state": "empty", "revision": p.revision, "guide": None}
    g = await s.scalar(
        select(Guide)
        .where(
            Guide.project_id == pid,
            Guide.prompt == guide.VERSION,
            Guide.model_id == mid,
            Guide.revision >= p.last_deletion_revision,
            Guide.revision <= p.revision,
        )
        .order_by(Guide.revision.desc())
        .limit(1)
    )
    stale = bool(g and g.revision != p.revision)
    failed = job and job.state in ("failed", "cancelled")
    result = {
        "stale": stale,
        "state": "ready" if g and not stale else "failed" if failed else "generating",
        "revision": p.revision,
        "guide": view(g) if g else None,
        "message": message(job.reason) if failed else None,
    }
    await s.commit()
    return result


@router.post("/retry", status_code=202)
async def retry(pid: int, user: Ready, s: Session):
    p = await s.get(Project, pid, with_for_update=True)
    await require_owner(s, pid, user.id)
    try:
        scoped = await s.run_sync(guide_cache.request, p, user.id, True)
    except Conflict:
        raise HTTPException(409) from None
    if scoped:
        await s.commit()
        return {"id": scoped["task"]}
    j = await latest(s, p)
    if (
        not j
        or j.state not in ("failed", "cancelled")
        or not await populated(s, p)
        or await s.scalar(
            select(Guide)
            .filter_by(project_id=pid, revision=p.revision, prompt=guide.VERSION)
            .join(ModelConfiguration)
            .where(ModelConfiguration.active, ModelConfiguration.verified)
        )
    ):
        raise HTTPException(409)
    jid = await s.run_sync(submit, pid, user.id, "overview", uuid4().hex)
    await s.commit()
    return {"id": jid}
