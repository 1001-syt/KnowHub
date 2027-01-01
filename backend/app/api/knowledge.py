"""Project knowledge. All mutations serialize on the owning project."""

from datetime import date
from typing import Literal

from app.api.auth import Ready, Session
from app.api.sources import lock_owned_project
from app.domain.access import authorize
from app.knowledge import catalog as kb
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/projects/{pid}/knowledge")
Kind = Literal["unknown", "overview", "design", "code", "development", "decision", "experience"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Version(Input):
    key: str = Field(pattern=r"^[df][1-9][0-9]{0,9}$")


class Label(Version):
    kind: Kind


async def rows(s, pid, uid, write=False):
    if write:
        await lock_owned_project(s, pid, uid)
    else:
        await authorize(s, pid, uid, "content")
    return await s.run_sync(kb.catalog, pid, uid)


@router.get("")
async def listing(
    pid: int, user: Ready, s: Session, kind: Kind | None = None, active: bool = False
):
    items = await rows(s, pid, user.id)
    return [
        r
        for r in items.values()
        if (not kind or r["kind"] == kind) and (not active or kb.active(r))
    ]


@router.post("/backfill")
async def migrate(pid: int, user: Ready, s: Session):
    await lock_owned_project(s, pid, user.id)
    count = await s.run_sync(kb.backfill, pid, user.id)
    await s.commit()
    return {"added": count}


@router.post("/classify")
async def classify(pid: int, user: Ready, s: Session, body: Label):
    kb.require(await rows(s, pid, user.id, True), body.key)
    await s.run_sync(kb.record, pid, user.id, "classify", body.key, kind=body.kind)
    await s.commit()
    return body


class Status(Version):
    status: Literal["draft", "active", "replaced", "retired"]
    effective: date | None = None


@router.post("/status")
async def status(pid: int, user: Ready, s: Session, body: Status):
    kb.require(await rows(s, pid, user.id, True), body.key)
    if body.status == "active" and body.key in await s.run_sync(kb.latest, pid, "replace"):
        raise HTTPException(409)
    await s.run_sync(
        kb.record, pid, user.id, "status", body.key, **body.model_dump(mode="json", exclude={"key"})
    )
    await s.commit()
    return body


class Edge(Input):
    old: str
    new: str


class Span(Version):
    first: int = Field(gt=0)
    last: int = Field(gt=0)


@router.post("/read")
async def read(pid: int, user: Ready, s: Session, body: Span):
    items = await rows(s, pid, user.id)
    return await s.run_sync(kb.read, pid, items, body.model_dump())


@router.post("/replace")
async def replace(pid: int, user: Ready, s: Session, body: Edge):
    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(kb.replace, pid, user.id, items, body.old, body.new)
    await s.commit()
    return result


@router.get("/replacements")
async def replacements(pid: int, user: Ready, s: Session):
    items = await rows(s, pid, user.id)
    return await s.run_sync(kb.edges, pid, items)


class Link(Input):
    document: Span
    code: Span


@router.post("/links")
async def link(pid: int, user: Ready, s: Session, body: Link):
    items = await rows(s, pid, user.id, True)
    await s.run_sync(kb.link, pid, user.id, items, body.model_dump())
    await s.commit()
    return body


@router.get("/links")
async def links(pid: int, user: Ready, s: Session, key: str):
    items = await rows(s, pid, user.id)
    return await s.run_sync(kb.links, pid, items, key)


Stage = Literal["hypothesis", "discussion", "confirmed"]


class Decision(Input):
    ref: Span
    stage: Stage


@router.post("/decisions")
async def decide(pid: int, user: Ready, s: Session, body: Decision):
    from app.knowledge.knowledge_answers import decide

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(decide, pid, user.id, items, body.ref.model_dump(), body.stage)
    await s.commit()
    return result


@router.get("/decisions")
async def decisions(pid: int, user: Ready, s: Session, stage: Stage):
    items = await rows(s, pid, user.id)
    return await s.run_sync(
        lambda db: [
            kb.describe(e)
            for e in kb.entries(db, pid, "decision")
            if e.subject in items and e.data["stage"] == stage
        ]
    )


class Question(Input):
    topic: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=256)


@router.post("/ask")
async def ask(pid: int, user: Ready, s: Session, body: Question, snapshot: bool = False):
    from app.knowledge.inquiry import query

    items = await rows(s, pid, user.id)
    result = await s.run_sync(query, pid, user.id, items, body.topic, body.question)
    from fastapi.encoders import jsonable_encoder

    if not snapshot:
        if any(row.get("history") for row in result):
            await s.commit()
        return result
    saved = await s.run_sync(
        kb.record,
        pid,
        user.id,
        "inquiry",
        "private",
        question=body.question,
        topic=body.topic,
        rows=jsonable_encoder(result),
    )
    await s.commit()
    return [dict(row, answer_id=saved.id) for row in result]


class Proposal(Input):
    refs: list[Span] = Field(min_length=1, max_length=8)


@router.post("/experiences")
async def propose(pid: int, user: Ready, s: Session, body: Proposal):
    from app.domain.members import lock_project
    from app.knowledge.experience import propose

    await authorize(s, pid, user.id, "content")
    await lock_project(s, pid)
    items = await rows(s, pid, user.id)
    result = await s.run_sync(propose, pid, user.id, items, body.model_dump()["refs"])
    await s.commit()
    return result


@router.get("/experiences")
async def experiences(pid: int, user: Ready, s: Session, review: bool = False, q: str = ""):
    from app.knowledge.experience import listing

    items = await rows(s, pid, user.id, review)
    return await s.run_sync(listing, pid, items, review, q)


@router.post("/events/{event_id}/evidence")
async def supplement(pid: int, event_id: str, user: Ready, s: Session, body: Proposal):
    from app.knowledge.experience import supplement as add_evidence

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(
        add_evidence, pid, user.id, items, event_id, body.model_dump()["refs"]
    )
    await s.commit()
    return result


class Review(Input):
    action: Literal["approved", "returned", "edit"]
    symptom: str | None = Field(None, min_length=1, max_length=512)
    cause: str | None = Field(None, max_length=512)
    fix: str | None = Field(None, max_length=512)
    condition: str | None = Field(None, max_length=512)


@router.post("/experiences/{eid}")
async def review(pid: int, eid: int, user: Ready, s: Session, body: Review):
    from app.knowledge.experience import review

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(
        review,
        pid,
        user.id,
        items,
        eid,
        body.action,
        body.model_dump(exclude_none=True, exclude={"action"}),
    )
    await s.commit()
    return result


@router.get("/experiences/{eid}")
async def experience(pid: int, eid: int, user: Ready, s: Session):
    from app.knowledge.experience import detail

    items = await rows(s, pid, user.id)
    from app.db.models import Membership

    membership = await s.get(Membership, (pid, user.id))
    return await s.run_sync(
        detail, pid, items, eid, bool(membership and membership.role == "owner")
    )


class Fact(Input):
    ref: Span
    topic: str = Field(min_length=1, max_length=120)
    environment: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=128)
    start: date | None = None
    end: date | None = None


@router.post("/facts")
async def fact(pid: int, user: Ready, s: Session, body: Fact):
    from app.knowledge.conflicts import register

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(register, pid, user.id, items, body.model_dump(mode="json"))
    await s.commit()
    return result


@router.get("/conflicts")
async def conflicts(pid: int, user: Ready, s: Session):
    from app.knowledge.conflicts import conflicts

    items = await rows(s, pid, user.id)
    return await s.run_sync(conflicts, pid, items)


class Resolution(Input):
    key: str
    chosen: int | None
    reason: str = Field(min_length=1, max_length=512)


@router.post("/resolve")
async def resolve(pid: int, user: Ready, s: Session, body: Resolution):
    from app.knowledge.conflicts import resolve

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(resolve, pid, user.id, items, body.model_dump())
    await s.commit()
    return result


@router.get("/history/{eid}")
async def history(pid: int, eid: int, user: Ready, s: Session):
    from app.knowledge.conflicts import history

    items = await rows(s, pid, user.id)
    from app.knowledge.inquiry import describe

    return describe(pid, await s.run_sync(history, pid, user.id, items, eid))


class CandidateReview(Input):
    action: Literal["returned", "approved", "hold"]
    reason: str = Field(min_length=1, max_length=500)
    values: dict[str, str] = Field(max_length=16)
    lines: dict[str, int] = Field(max_length=16)


@router.get("/candidates")
async def candidates(pid: int, user: Ready, s: Session):
    from app.knowledge.review import listing

    items = await rows(s, pid, user.id, True)
    return await s.run_sync(listing, pid, items)


@router.post("/candidates/{eid}")
async def candidate_review(pid: int, eid: int, body: CandidateReview, user: Ready, s: Session):
    from app.knowledge.review import save

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(save, pid, user.id, items, eid, body.model_dump())
    await s.commit()
    return result


Endpoint = Literal["需求", "设计", "源码", "决策", "故障", "解决方案"]


class Connection(Input):
    left: Span
    right: Span
    left_kind: Endpoint
    right_kind: Endpoint
    relation: Literal["设计依据", "实现", "涉及", "解决", "采纳", "依赖"]


@router.post("/connections")
async def connect(pid: int, user: Ready, s: Session, body: Connection):
    from app.knowledge.connections import connect

    items = await rows(s, pid, user.id, True)
    result = await s.run_sync(connect, pid, user.id, items, body.model_dump())
    await s.commit()
    return result


@router.get("/connections")
async def connections(pid: int, user: Ready, s: Session):
    from app.knowledge.connections import available

    items = await rows(s, pid, user.id)
    return await s.run_sync(available, pid, items)
