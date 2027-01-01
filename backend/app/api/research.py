"""Separate private entry point. Ordinary conversation requests remain single-project."""

from app.api.auth import Ready, Session
from app.db.models import Membership
from app.domain.access import memberships
from app.knowledge import catalog as kb
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

router = APIRouter(prefix="/api/research")


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    parent: PositiveInt | None = None
    clue: str = Field(default="", max_length=120)
    choices: dict[str, str] = Field(default_factory=dict, max_length=10)
    target: PositiveInt | None = None
    external: bool = False
    projects: list[PositiveInt] = Field(min_length=2, max_length=10)
    question: str = Field(min_length=1, max_length=256)


@router.post("")
async def start(body: Scope, user: Ready, s: Session):
    ids = sorted(set(body.projects))
    if len(ids) < 2 or (body.target is not None and body.target not in ids):
        raise HTTPException(422)
    available = await s.scalars(
        memberships(user.id)
        .where(Membership.project_id.in_(ids))
        .with_only_columns(Membership.project_id)
    )
    if set(available) != set(ids):
        raise HTTPException(404)
    from app.knowledge.research import pin

    pins = await s.run_sync(pin, user.id, ids)
    dependencies = {}
    choices = body.choices
    if choices and (
        set(choices) - {str(i) for i in ids} or any(len(v) > 512 for v in choices.values())
    ):
        raise HTTPException(422)
    if body.parent:
        from app.knowledge.research import result, task

        previous = (await s.run_sync(task, body.parent, user.id)).data
        prior = await s.run_sync(result, body.parent, user.id)
        if (
            prior["state"] != "done"
            or ids != previous["projects"]
            or body.target != previous.get("target")
            or previous["question"] != body.question
            or not (body.clue or choices)
        ):
            raise HTTPException(409)
        valid = {str(g["project_id"]): g.get("choices", []) for g in prior["groups"]}
        if any(v not in valid[k] for k, v in choices.items()):
            raise HTTPException(422)
        choices = previous.get("choices", {}) | choices
        for g in prior["groups"]:
            dependencies[str(g["project_id"])] = g.get("dependencies", [])
    elif body.clue or choices:
        raise HTTPException(422)
    e = await s.run_sync(
        kb.record,
        ids[0],
        user.id,
        "research",
        "private",
        projects=ids,
        question=body.question,
        pins=pins,
        target=body.target,
        dependencies=dependencies,
        choices=choices,
        parent=body.parent,
        clue=body.clue,
        external=body.external,
    )
    await s.commit()
    return {"id": e.id, "projects": ids}


@router.post("/{tid}/run", status_code=202)
async def run(tid: int, user: Ready, s: Session):
    from app.jobs.worker import app
    from app.knowledge.research import task
    from starlette.concurrency import run_in_threadpool

    await s.run_sync(task, tid, user.id)
    await s.commit()
    await run_in_threadpool(
        app.send_task, "knowhub.research", args=[tid], queue="answers", retry=False
    )
    return {"state": "queued"}


@router.get("")
async def history(user: Ready, s: Session):
    from app.db.models import KnowledgeEntry
    from app.knowledge.research import result
    from sqlalchemy import select

    ids = list(
        await s.scalars(
            select(KnowledgeEntry.id)
            .filter_by(actor_id=user.id, action="research")
            .order_by(KnowledgeEntry.id.desc())
            .limit(20)
        )
    )
    recent = []
    for tid in ids:
        try:
            item = await s.run_sync(result, tid, user.id)
        except HTTPException:
            continue
        if item["state"] == "done":
            recent.append({"id": tid, "question": item["question"]})
    return recent


@router.get("/{tid}")
@router.get("/{tid}/cache")
async def get(tid: int, user: Ready, s: Session):
    from app.knowledge.research import result

    return await s.run_sync(result, tid, user.id)


@router.get("/{tid}/events")
async def events(tid: int, user: Ready, s: Session):
    return [{"event": "snapshot", "data": await get(tid, user, s)}]


@router.get("/{tid}/export")
async def export(tid: int, user: Ready, s: Session):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        await get(tid, user, s),
        headers={"Content-Disposition": "attachment; filename=research.json"},
    )


@router.get("/{tid}/references/{group}/{index}")
async def reference(tid: int, group: int, index: int, user: Ready, s: Session):
    item = await get(tid, user, s)
    if group < 0 or index < 0 or item["state"] != "done":
        raise HTTPException(404)
    try:
        return item["groups"][group]["refs"][index]
    except IndexError:
        raise HTTPException(404) from None
