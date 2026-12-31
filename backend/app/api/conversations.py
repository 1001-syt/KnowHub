from app.api.auth import Ready, Session
from app.db.models import Conversation
from app.domain.access import authorize
from app.domain.members import lock_project
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

router = APIRouter(prefix="/api/projects/{pid}/conversations")


class NewConversation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(default="新会话", min_length=1, max_length=128)


def view(row):
    return {
        "id": row.id,
        "title": row.title,
        "project_id": row.project_id,
        "created_at": row.created_at.isoformat() + "Z",
        "updated_at": row.updated_at.isoformat() + "Z",
    }


def personal(pid, uid):
    return select(Conversation).where(Conversation.project_id == pid, Conversation.user_id == uid)


@router.post("", status_code=201)
async def create(pid: int, body: NewConversation, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    await lock_project(s, pid)
    await authorize(s, pid, user.id, "content")
    row = Conversation(project_id=pid, user_id=user.id, title=body.title)
    s.add(row)
    await s.commit()
    return view(row)


@router.get("")
async def listing(pid: int, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    rows = await s.scalars(
        personal(pid, user.id).order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [view(row) for row in rows]


@router.get("/{cid}")
async def read(pid: int, cid: int, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    row = await s.scalar(personal(pid, user.id).where(Conversation.id == cid))
    if not row:
        raise HTTPException(404)
    await authorize(s, pid, user.id, "private", row.user_id)
    return view(row)


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(pattern="^[a-zA-Z0-9_-]{1,80}$")
    question: str = Field(min_length=1, max_length=2000)


@router.post("/{cid}/questions", status_code=202)
async def submit_question(pid: int, cid: int, body: Ask, user: Ready, s: Session):
    from app.db.models import Job, ModelConfiguration, Project, Question
    from app.jobs import lifecycle
    from app.knowledge.source_query import availability

    await authorize(s, pid, user.id, "content")
    await s.refresh(user, with_for_update={"read": True})
    await lock_project(s, pid)
    await authorize(s, pid, user.id, "content")
    c = await s.scalar(personal(pid, user.id).where(Conversation.id == cid).with_for_update())
    if not c:
        raise HTTPException(404)
    prior = await s.scalar(
        select(Job).filter_by(
            project_id=pid, user_id=user.id, kind="answer", request_key=body.request_id
        )
    )
    if prior:
        previous = await s.get(Question, prior.id)
        if prior.conversation_id != cid or not previous or previous.text != body.question:
            raise HTTPException(409)
        return {"id": prior.id}
    rev = (await s.get(Project, pid)).revision
    if await availability(s, pid, user.id, rev) == "empty":
        raise HTTPException(409)
    model = await s.scalar(select(ModelConfiguration).filter_by(active=True, verified=True))
    if not model:
        raise HTTPException(503)
    try:
        jid = await s.run_sync(lifecycle.submit, pid, user.id, "answer", body.request_id, cid)
    except lifecycle.Conflict:
        raise HTTPException(409) from None
    s.add(Question(job_id=jid, model_id=model.id, text=body.question))
    await s.commit()
    return {"id": jid}


@router.get("/{cid}/messages")
async def messages(pid: int, cid: int, user: Ready, s: Session):
    from app.db.models import Answer, Job, Question
    from app.domain.sources import hidden_answers
    from app.jobs.failures import message

    await read(pid, cid, user, s)
    hidden = await hidden_answers(s, pid, user.id)
    rows = await s.execute(
        select(Job, Question.text, Answer.content)
        .join(Question, Question.job_id == Job.id)
        .outerjoin(Answer, Answer.job_id == Job.id)
        .where(
            Job.conversation_id == cid,
            Job.project_id == pid,
            Job.user_id == user.id,
            Job.kind == "answer",
        )
        .order_by(Job.created_at, Job.id)
    )
    return [
        {
            "id": job.id,
            "question": text,
            "state": job.state,
            "revision": job.revision,
            "message": message(job.reason)
            if job.reason and job.state in ("cancelled", "failed")
            else None,
            "content": content if job.state == "succeeded" else None,
        }
        for job, text, content in rows
        if job.id not in hidden
    ]


@router.get("/{cid}/messages/{jid}/original/{part}/{index}")
async def original(pid: int, cid: int, jid: str, part: int, index: int, user: Ready, s: Session):
    from app.db.models import Answer, Job
    from app.domain.sources import hidden_answers
    from app.knowledge import catalog

    await read(pid, cid, user, s)
    job = await s.get(Job, jid)
    if (
        not job
        or job.project_id != pid
        or job.user_id != user.id
        or job.conversation_id != cid
        or job.state != "succeeded"
        or min(part, index) < 0
        or jid in await hidden_answers(s, pid, user.id)
    ):
        raise HTTPException(404)
    answer = await s.get(Answer, jid)
    if not answer:
        raise HTTPException(404)
    try:
        row = answer.content[part]
        ref = row["originals"][index]
        date = row["evidence"][index]["date"]
    except (IndexError, KeyError):
        raise HTTPException(404) from None
    items = await s.run_sync(catalog.catalog, pid, user.id)
    current = items.get(ref["key"])
    if ref["project_id"] != pid or (ref["source_id"] and not current):
        raise HTTPException(404)
    updated = (
        not current
        or not current["current"]
        or any(current[k] != ref[k] for k in ("status", "effective"))
    )
    return dict(ref, updated=updated, date=date)
