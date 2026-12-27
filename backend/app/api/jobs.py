from app.api.auth import Ready, Session
from app.db.models import Conversation, Job, JobEvent
from app.domain.access import authorize
from app.jobs.failures import message
from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

router = APIRouter(prefix="/api/jobs")


async def visible(s, jid, uid):
    job = await s.get(Job, jid)
    if not job:
        raise HTTPException(404)
    if job.kind == "source" and job.user_id != uid:
        raise HTTPException(404)
    action = {
        "answer": "private",
        "import": "manage",
        "source": "manage",
        "overview": "content",
    }.get(job.kind)
    owner = None
    if action == "private":
        conversation = await s.get(Conversation, job.conversation_id)
        if (
            not conversation
            or conversation.project_id != job.project_id
            or conversation.user_id != job.user_id
        ):
            raise HTTPException(404)
        owner = conversation.user_id
        if job.state == "succeeded":
            from app.domain.sources import hidden_answers

            if job.id in await hidden_answers(s, job.project_id, uid):
                raise HTTPException(404)
    try:
        await authorize(s, job.project_id, uid, action, owner)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        raise HTTPException(404) from None
    return job


@router.get("/{jid}")
async def status(jid: str, user: Ready, s: Session):
    job = await visible(s, jid, user.id)
    if job.reason and job.state in ("failed", "cancelled"):
        return {"id": job.id, "kind": job.kind, "state": job.state, "message": message(job.reason)}
    return {"id": job.id, "kind": job.kind, "state": job.state}


@router.get("/{jid}/events")
async def events(jid: str, user: Ready, s: Session, after: int = Query(0, ge=0, le=2147483647)):
    job = await visible(s, jid, user.id)
    if job.state == "cancelled":
        return []
    rows = await s.scalars(
        select(JobEvent)
        .where(JobEvent.job_id == job.id, JobEvent.seq > after)
        .order_by(JobEvent.seq)
        .limit(100)
    )
    return [
        {"seq": r.seq, "attempt_id": r.attempt_id, "kind": r.kind, "text": r.text} for r in rows
    ]


@router.get("/references/{key}")
async def reference(key: str, user: Ready, s: Session):
    from app.db.models import (
        Attempt,
        DevelopmentEvidence,
        Document,
        DocumentVersion,
        Evidence,
        SourceBlock,
        SourceEvidence,
    )

    if key.startswith("sg."):
        from app.knowledge.guide_cache import reference

        try:
            return await s.run_sync(reference, key, user.id)
        except (ValueError, LookupError, OSError, OverflowError):
            raise HTTPException(404) from None
    code = await s.get(SourceEvidence, key)
    record = await s.get(DevelopmentEvidence, key)
    ref = code or record or await s.get(Evidence, key)
    if not ref:
        raise HTTPException(404)
    attempt = await s.get(Attempt, ref.attempt_id)
    job = await visible(s, attempt.job_id, user.id)
    if (
        job.state != "succeeded"
        or job.attempt_id != attempt.id
        or job.kind not in ("answer", "overview")
    ):
        raise HTTPException(404)
    if record:
        from app.knowledge.record_read import history as record_history

        try:
            return await s.run_sync(record_history, job, record)
        except (LookupError, ValueError):
            raise HTTPException(404) from None
    if code:
        from app.knowledge.source_read import history

        if job.kind != "answer":
            raise HTTPException(404)
        try:
            return await s.run_sync(history, job, code)
        except (LookupError, ValueError, OSError):
            raise HTTPException(404) from None
    if job.kind == "overview":
        from app.db.models import Guide, ModelConfiguration, Project
        from app.knowledge.guide import VERSION

        saved = await s.get(Guide, job.id)
        project = await s.get(Project, job.project_id)
        active = await s.scalar(select(ModelConfiguration.id).filter_by(active=True, verified=True))
        if (
            not saved
            or saved.prompt != VERSION
            or saved.model_id != active
            or saved.revision < project.last_deletion_revision
        ):
            raise HTTPException(404)
    version = await s.get(DocumentVersion, ref.version_id)
    doc = await s.get(Document, version.document_id)
    if doc.project_id != job.project_id:
        raise HTTPException(404)
    blocks = await s.scalars(
        select(SourceBlock)
        .where(SourceBlock.version_id == version.id, SourceBlock.position.in_(ref.blocks))
        .order_by(SourceBlock.position)
    )
    return {
        "path": doc.path,
        "document_id": doc.id,
        "version": version.number,
        "status": "deleted"
        if not doc.current_id
        else "updated"
        if doc.current_id != version.id
        else "current",
        "blocks": [
            {"position": b.position, "section": b.title, "line": b.line, "text": b.body}
            for b in blocks
        ],
    }


@router.get("/{jid}/stream")
async def stream(jid: str, request: Request, user: Ready, s: Session, after: int = Query(0, ge=0)):
    import asyncio
    import json

    from app.api.auth import current
    from app.db.models import Answer
    from fastapi.responses import StreamingResponse

    uid = user.id
    await visible(s, jid, uid)
    await s.commit()
    cursor = request.headers.get("last-event-id", "")
    if cursor.isdecimal() and len(cursor) < 10:
        after = max(after, int(cursor))

    async def watch():
        seq = after
        while True:
            s.expire_all()
            try:
                account = await current(request, s)
                if account.id != uid or account.must_change:
                    raise HTTPException(403)
                job = await visible(s, jid, uid)
            except HTTPException:
                yield 'data: {"state":"revoked"}\n\n'
                return
            terminal = job.state in ("failed", "succeeded", "cancelled")
            batch = []
            if job.state not in ("cancelled", "failed"):
                rows = await s.scalars(
                    select(JobEvent)
                    .where(
                        JobEvent.job_id == jid,
                        JobEvent.attempt_id == job.attempt_id,
                        JobEvent.seq > seq,
                        JobEvent.seq <= job.last_event,
                    )
                    .order_by(JobEvent.seq)
                    .limit(32)
                )
                for r in rows:
                    seq = r.seq
                    payload = {
                        "seq": seq,
                        "attempt": r.attempt_id,
                        "kind": r.kind,
                        "text": r.text,
                        "pending": True,
                    }
                    batch.append(f"id: {seq}\ndata: {json.dumps(payload)}\n\n")
            if terminal and len(batch) < 32:
                answer = await s.get(Answer, jid) if job.state == "succeeded" else None
                payload = {
                    "state": job.state,
                    "reason": job.reason,
                    "message": message(job.reason) if job.reason else None,
                    "content": answer.content if answer else None,
                }
                batch.append("data: " + json.dumps(payload) + "\n\n")
                await s.commit()
                yield "".join(batch)
                return
            await s.commit()
            yield "".join(batch) or ": waiting\n\n"
            await asyncio.sleep(0.3)

    return StreamingResponse(
        watch(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@router.post("/{jid}/stop")
async def stop(jid: str, user: Ready, s: Session):
    from app.jobs import bridge, lifecycle, tools
    from starlette.concurrency import run_in_threadpool

    job = await visible(s, jid, user.id)
    if job.kind != "answer":
        raise HTTPException(404)
    try:
        await s.run_sync(lifecycle.cancel, jid, "requested")
    except lifecycle.Conflict:
        raise HTTPException(409) from None
    ctx = tools.scope(job)
    await s.commit()
    aborted = bool(ctx["attempt_id"]) and await run_in_threadpool(bridge.abort, ctx)
    return {"state": "cancelled", "aborted": aborted}
