from app.api.auth import Ready, Session
from app.api.sources import managed_source
from app.db.models import Audit, Repository
from app.repositories import Provider, RemoteError, encrypt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from starlette.concurrency import run_in_threadpool

router = APIRouter(prefix="/api/projects/{pid}/sources/{sid}/repository")


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address: str = Field(max_length=128)
    repository: str = Field(max_length=512)
    branch: str = Field(default="", max_length=255)
    scope: str = Field(default="", max_length=640)
    token: SecretStr = Field(default=SecretStr(""), max_length=512)
    since: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    until: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def window(self):
        from datetime import date

        if (self.since or self.until) and (
            not self.since
            or not self.until
            or date.fromisoformat(self.since) > date.fromisoformat(self.until)
        ):
            raise ValueError("window")
        return self


def describe(row):
    if row is None:
        return None
    return {
        "address": row.address,
        "repository": row.repository,
        "branch": row.branch,
        "scope": row.scope,
        "since": row.since,
        "until": row.until,
        "credential": bool(row.encrypted),
        "status": row.status,
        "minutes": row.minutes,
        "attempts": row.attempts,
        "next_at": row.next_at,
        "success_at": row.success_at,
    }


@router.get("")
async def read(pid: int, sid: int, user: Ready, s: Session):
    source = await managed_source(s, pid, sid, user.id)
    from app.api.project_import import view
    from app.db.models import SourceStage

    row = await s.get(Repository, sid)
    if row and row.status == "disconnected":
        return None
    result = describe(row)
    if row and row.stage and row.status == "preview" and row.owner_id == user.id:
        stage = await s.get(SourceStage, row.stage)
        from app.domain.repository_access import access

        if (
            source.enabled
            and stage
            and stage.review
            and await s.run_sync(access, source, user.id) == "verified"
        ):
            result["preview"] = dict(
                **view(stage), sha=stage.remote["sha"], development=stage.remote.get("development")
            )
    return result


@router.put("")
async def connect(pid: int, sid: int, body: Connection, user: Ready, s: Session):
    source = await managed_source(s, pid, sid, user.id)
    if not source.enabled:
        raise HTTPException(409)
    row = Repository(source_id=sid, owner_id=user.id, **body.model_dump(exclude={"token"}))
    try:
        provider = Provider(source.kind, row)
        row.encrypted = encrypt(row, body.token.get_secret_value())
        row.remote_id = str((await run_in_threadpool(provider.metadata))["id"])
    except RemoteError:
        raise HTTPException(502) from None
    except ValueError:
        raise HTTPException(422) from None
    old = await s.get(Repository, sid)
    if old and old.remote_id != row.remote_id:
        raise HTTPException(409)
    row.generation = old.generation + 1 if old else 1
    row.stage = None
    row.status, row.attempts, row.next_at, row.minutes = "ready", 0, None, 0
    row = await s.merge(row)
    s.add(Audit(actor_id=user.id, project_id=pid, target_id=sid, action="repository.connect"))
    await s.commit()
    return describe(row)


class Schedule(BaseModel):
    minutes: int = Field(ge=0, le=10080, strict=True)


class Mirror(BaseModel):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    token: str = Field(pattern="^[0-9a-f]{64}$")
    mirror: bool = Field(strict=True)


async def editable(s, pid, sid, uid):
    source = await managed_source(s, pid, sid, uid)
    row = await s.get(Repository, sid, with_for_update=True)
    if not source.enabled or not row or row.status == "disconnected" or row.owner_id != uid:
        raise HTTPException(409)
    return row


@router.put("/schedule")
async def schedule(pid: int, sid: int, user: Ready, s: Session, body: Schedule):
    from datetime import timedelta

    from app.jobs.lifecycle import now

    row = await editable(s, pid, sid, user.id)
    row.minutes = body.minutes
    if row.status == "ready":
        row.next_at = (
            (await s.run_sync(now)) + timedelta(minutes=row.minutes) if row.minutes else None
        )
    await s.commit()
    return describe(row)


@router.post("/pause")
async def pause(pid: int, sid: int, user: Ready, s: Session):
    row = await editable(s, pid, sid, user.id)
    row.status, row.stage, row.next_at = "paused", None, None
    row.generation += 1
    await s.commit()
    return describe(row)


@router.post("/sync", status_code=202)
async def trigger(pid: int, sid: int, user: Ready, s: Session):
    from app.jobs.lifecycle import now
    from app.jobs.repository_schedule import ACTIVE

    row = await editable(s, pid, sid, user.id)
    if row.status not in ACTIVE:
        row.status, row.attempts, row.next_at = "queued", 0, await s.run_sync(now)
        row.stage = None
        await s.commit()
    return describe(row)


@router.post("/confirm", status_code=202)
async def confirm(pid: int, sid: int, user: Ready, s: Session, body: Mirror):
    from app.jobs.repository_sync import approve

    row = await editable(s, pid, sid, user.id)
    from app.db.models import Source
    from app.domain.repository_access import access

    source = await s.get(Source, sid)
    if await s.run_sync(access, source, user.id) != "verified":
        raise HTTPException(409)
    if not body.mirror or row.status != "preview":
        raise HTTPException(409)
    try:
        jid = await s.run_sync(approve, sid, body.id, body.token, user.id)
    except (RemoteError, ValueError, OSError):
        raise HTTPException(409) from None
    await s.commit()
    return {"task_id": jid}


class AccessToken(BaseModel):
    token: SecretStr = Field(max_length=512)


async def granted(s, pid, sid, uid):
    from app.db.models import Source
    from app.domain.sources import readable_sources

    source = await s.scalar(readable_sources(pid, uid).where(Source.id == sid))
    if not source or source.kind not in ("github", "gitlab"):
        raise HTTPException(404)
    return source


@router.get("/access")
async def access_state(pid: int, sid: int, user: Ready, s: Session):
    from app.domain.repository_access import access

    source = await granted(s, pid, sid, user.id)
    return {"access": await s.run_sync(access, source, user.id)}


@router.put("/access", status_code=204)
async def personal(pid: int, sid: int, user: Ready, s: Session, body: AccessToken):
    from app.db.models import RepositoryGrant
    from app.domain.repository_access import access
    from app.jobs.invalidate import source_changed

    source = await granted(s, pid, sid, user.id)
    row = await s.get(Repository, sid)
    if not row or row.status == "disconnected" or user.id == row.owner_id:
        raise HTTPException(409)
    try:
        value = encrypt(row, body.token.get_secret_value())
    except ValueError:
        raise HTTPException(422) from None
    await s.run_sync(source_changed, pid, sid, user.id)
    await s.merge(RepositoryGrant(source_id=sid, user_id=user.id, encrypted=value))
    await s.flush()
    if value and await s.run_sync(access, source, user.id) != "verified":
        raise HTTPException(422)
    await s.commit()


@router.delete("", status_code=204)
async def disconnect(pid: int, sid: int, user: Ready, s: Session):
    from app.db.models import RepositoryGrant
    from app.jobs.invalidate import source_changed
    from sqlalchemy import delete

    await managed_source(s, pid, sid, user.id)
    row = await s.get(Repository, sid, with_for_update=True)
    if row:
        await s.run_sync(source_changed, pid, sid)
        await s.execute(delete(RepositoryGrant).where(RepositoryGrant.source_id == sid))
        row.status, row.encrypted, row.next_at, row.stage = "disconnected", "", None, None
        row.generation += 1
        s.add(
            Audit(actor_id=user.id, project_id=pid, target_id=sid, action="repository.disconnect")
        )
        await s.commit()
