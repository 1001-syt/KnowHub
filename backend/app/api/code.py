"""Member access to published originals only."""

from typing import Literal

from app.api.auth import Ready, Session
from app.domain.access import authorize
from app.knowledge.candidate_tree import describe
from app.knowledge.source_query import visible
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/projects/{pid}/code")


@router.get("")
async def directory(pid: int, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    sources = await s.run_sync(visible, pid, user.id)
    return [
        dict(snapshot_id=rid, **source, **await s.run_sync(describe, rid))
        for rid, source in sources.items()
    ]


@router.get("/definitions")
async def definitions(
    pid: int,
    user: Ready,
    s: Session,
    name: str = Query(min_length=1, max_length=256),
    source_id: int | None = None,
    path: str | None = Query(None, max_length=640),
    owner: str | None = Query(None, max_length=256),
):
    from app.knowledge.source_query import definitions as locate

    await authorize(s, pid, user.id, "content")
    return await s.run_sync(locate, pid, user.id, name, source_id, path, owner)


@router.get("/search")
async def search(
    pid: int,
    user: Ready,
    s: Session,
    q: str = Query(min_length=1, max_length=256),
    version_id: int | None = None,
):
    from app.knowledge.source_search import search as rank

    await authorize(s, pid, user.id, "content")
    return await s.run_sync(rank, pid, user.id, q, version_id=version_id)


class Lines(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    snapshot_id: str = Field(pattern="^[a-f0-9]{32}$")
    version_id: int = Field(gt=0, le=2147483647)
    first: int = Field(gt=0, le=2147483647)
    last: int = Field(gt=0, le=2147483647)


@router.post("/read")
async def read_lines(pid: int, user: Ready, s: Session, body: Lines):
    from app.knowledge.source_read import read

    await authorize(s, pid, user.id, "content")
    try:
        return await s.run_sync(read, pid, user.id, **body.model_dump())
    except (LookupError, OSError):
        raise HTTPException(404) from None
    except ValueError:
        raise HTTPException(422) from None


@router.get("/timeline")
async def timeline(pid: int, user: Ready, s: Session):
    from app.knowledge.timeline import build

    await authorize(s, pid, user.id, "content")
    return await s.run_sync(build, pid, user.id)


@router.get("/relations")
async def relations(
    pid: int,
    user: Ready,
    s: Session,
    kind: Literal["import", "reference", "call", "route", "model", "uncertain"],
    q: str = Query("", max_length=256),
    version_id: int | None = None,
):
    from app.knowledge.relation_query import query

    await authorize(s, pid, user.id, "content")
    return await s.run_sync(query, pid, user.id, kind, q, version_id=version_id)
