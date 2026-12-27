"""Source visibility and owner-only settings. Registration does not access any repository."""

from datetime import UTC
from typing import Literal

from app.api.auth import Ready, Session
from app.db.models import Audit, Membership, Source, SourcePolicy, SourceReader, User
from app.domain.access import require_owner
from app.domain.members import lock_project
from app.domain.sources import CATEGORIES, Category, readable_sources
from app.jobs.invalidate import source_changed
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy import select

router = APIRouter(prefix="/api/projects/{pid}/sources")


class NewSource(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["directory", "zip", "github", "gitlab"]
    name: str = Field(min_length=1, max_length=128)


class SourceState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def describe(row):
    return {"id": row.id, "name": row.name, "kind": row.kind, "enabled": row.enabled}


async def lock_owned_project(s, pid, uid):
    await require_owner(s, pid, uid)
    await lock_project(s, pid)
    await require_owner(s, pid, uid)


async def managed_source(s, pid, sid, uid):
    await lock_owned_project(s, pid, uid)
    source = await s.scalar(select(Source).filter_by(project_id=pid, id=sid).with_for_update())
    if source is None:
        raise HTTPException(404)
    return source


@router.get("")
async def sources(pid: int, user: Ready, s: Session):
    await require_owner(s, pid, user.id)
    rows = await s.scalars(select(Source).filter_by(project_id=pid).order_by(Source.id))
    return [describe(row) for row in rows]


@router.post("", status_code=201)
async def create(pid: int, fields: NewSource, user: Ready, s: Session):
    await lock_owned_project(s, pid, user.id)
    row = Source(project_id=pid, name=fields.name, kind=fields.kind)
    s.add(row)
    await s.flush()
    await s.refresh(row)
    s.add(Audit(actor_id=user.id, project_id=pid, target_id=row.id, action="source.create"))
    result = describe(row)
    await s.commit()
    return result


@router.patch("/{sid}")
async def update(pid: int, sid: int, fields: SourceState, user: Ready, s: Session):
    row = await managed_source(s, pid, sid, user.id)
    if row.enabled != fields.enabled:
        if not fields.enabled:
            await s.run_sync(source_changed, pid, sid)
            from app.db.models import Repository

            repo = await s.get(Repository, sid, with_for_update=True)
            if repo and repo.status != "disconnected":
                repo.generation += 1
                repo.status, repo.stage, repo.next_at = "paused", None, None
        row.enabled = fields.enabled
        action = "source.enable" if fields.enabled else "source.disable"
        s.add(Audit(actor_id=user.id, project_id=pid, target_id=sid, action=action))
    result = describe(row)
    await s.commit()
    return result


@router.get("/{sid}")
async def read(pid: int, sid: int, user: Ready, s: Session):
    from app.domain.repository_access import verified

    query = await s.run_sync(verified, pid, user.id)
    row = await s.scalar(query.where(Source.id == sid))
    if row is None:
        raise HTTPException(404)
    return describe(row)


@router.get("/{sid}/readers")
async def readers(pid: int, sid: int, user: Ready, s: Session):
    await managed_source(s, pid, sid, user.id)
    return list(
        await s.scalars(
            select(SourceReader.user_id)
            .filter_by(project_id=pid, source_id=sid)
            .order_by(SourceReader.user_id)
        )
    )


@router.api_route("/{sid}/readers/{uid}", methods=["PUT", "DELETE"], status_code=204)
async def edit_reader(request: Request, pid: int, sid: int, uid: int, user: Ready, s: Session):
    await managed_source(s, pid, sid, user.id)
    grant = await s.get(SourceReader, (sid, uid))
    adding = request.method == "PUT"
    if adding:
        member = await s.scalar(
            select(Membership.user_id)
            .join(User)
            .where(
                Membership.project_id == pid,
                Membership.user_id == uid,
                Membership.role == "member",
                User.is_active,
            )
        )
        if member is None:
            raise HTTPException(404)
        if grant is not None:
            return
        s.add(SourceReader(project_id=pid, source_id=sid, user_id=uid))
    else:
        if grant is None:
            return
        await s.run_sync(source_changed, pid, sid, uid)
        from app.db.models import RepositoryGrant

        personal = await s.get(RepositoryGrant, (sid, uid))
        if personal:
            await s.delete(personal)
        await s.delete(grant)
    s.add(
        Audit(
            actor_id=user.id,
            project_id=pid,
            target_id=uid,
            action=f"source.{'grant' if adding else 'revoke'}.{sid}",
        )
    )
    await s.commit()


class PolicyChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=0)
    allowed: list[Category] = Field(max_length=len(CATEGORIES))

    @field_validator("allowed")
    @classmethod
    def unique_categories(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("duplicate category")
        return value


def policies(sid):
    return select(SourcePolicy).filter_by(source_id=sid).order_by(SourcePolicy.version.desc())


def policy_view(row):
    if row is None:
        return {"version": 0, "allowed": []}
    return {"version": row.version, "allowed": [c for c in CATEGORIES if getattr(row, c)]}


@router.get("/{sid}/external-policy")
async def current_policy(pid: int, sid: int, user: Ready, s: Session):
    await managed_source(s, pid, sid, user.id)
    return policy_view(await s.scalar(policies(sid).limit(1)))


@router.get("/{sid}/external-policy/history")
async def history(pid: int, sid: int, user: Ready, s: Session):
    await managed_source(s, pid, sid, user.id)
    return [
        {
            **policy_view(row),
            "actor_id": row.actor_id,
            "created_at": row.created_at.replace(tzinfo=UTC),
        }
        for row in await s.scalars(policies(sid))
    ]


@router.put("/{sid}/external-policy")
async def change_policy(pid: int, sid: int, fields: PolicyChange, user: Ready, s: Session):
    await managed_source(s, pid, sid, user.id)
    current = policy_view(await s.scalar(policies(sid).limit(1)))
    if fields.version != current["version"]:
        raise HTTPException(409)
    if set(fields.allowed) == set(current["allowed"]):
        return current
    if set(current["allowed"]) - set(fields.allowed):
        await s.run_sync(source_changed, pid, sid)
    row = SourcePolicy(
        source_id=sid,
        version=fields.version + 1,
        actor_id=user.id,
        **{kind: kind in fields.allowed for kind in CATEGORIES},
    )
    s.add(row)
    s.add(
        Audit(
            actor_id=user.id,
            project_id=pid,
            target_id=sid,
            action=f"source.policy.{row.version}",
        )
    )
    result = policy_view(row)
    await s.commit()
    return result


@router.get("/repositories/mine")
async def my_repositories(pid: int, user: Ready, s: Session):
    from app.db.models import Repository
    from app.domain.access import authorize

    await authorize(s, pid, user.id, "content")
    rows = await s.scalars(
        readable_sources(pid, user.id)
        .join(Repository, Repository.source_id == Source.id)
        .where(Repository.owner_id != user.id, Repository.status != "disconnected")
    )
    return [describe(row) for row in rows]
