"""Explicit upload after local selection. Staging never changes a knowledge revision."""

from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.api.auth import Ready, Session
from app.api.sources import managed_source
from app.db.models import Audit, Source, SourceRequest, SourceStage
from app.domain.access import require_owner
from app.jobs.lifecycle import submit
from app.jobs.stage_cleanup import collect
from app.knowledge.capabilities import capabilities
from app.knowledge.confirmation import verify
from app.knowledge.project_diff import review
from app.knowledge.project_files import FILE_COUNT, TOTAL_BYTES
from app.knowledge.project_zip import zip_upload
from app.knowledge.staging import Staging, directory
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteError

router = APIRouter(prefix="/api/projects/{pid}/sources/{sid}/stages")


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def view(stage):
    if not stage.review:
        raise HTTPException(409)
    return {
        **{field: stage.review[field] for field in ("token", "missing", "complete")},
        "id": stage.id,
        "state": stage.state,
        "items": [
            dict(
                {k: v for k, v in i.items() if k != "key"},
                capabilities=capabilities(i["category"], excluded=bool(i["reason"])),
            )
            for i in stage.items
        ],
    }


def invalid(code):
    if code in ("file_size", "file_count", "total_size"):
        status = 413
    else:
        status = 422
        if code not in ("manifest", "path", "zip_error"):
            code = "path"
    return JSONResponse({"error": {"code": code}}, status_code=status)


async def owned_stage(s, pid, sid, uid, bid):
    source = await managed_source(s, pid, sid, uid)
    row = await s.scalar(
        select(SourceStage)
        .filter_by(project_id=pid, source_id=sid, user_id=uid, id=bid)
        .with_for_update()
    )
    if row and row.remote:
        from app.domain.repository_access import access

        if await s.run_sync(access, source, uid) != "verified":
            raise HTTPException(404)
    if not row or not source.enabled:
        raise HTTPException(404)
    if row.state in ("cancelled", "cleared") or (
        row.expires_at <= now() and row.state == "preview"
    ):
        raise HTTPException(410)
    return row, source


@router.get("/{bid}")
async def preview(pid: int, sid: int, bid: str, user: Ready, s: Session):
    stage, _ = await owned_stage(s, pid, sid, user.id, bid)
    return view(stage)


@router.post("", status_code=201)
async def upload(pid: int, sid: int, user: Ready, s: Session, request: Request):
    uid = user.id
    await require_owner(s, pid, uid)
    kind = await s.scalar(select(Source.kind).filter_by(project_id=pid, id=sid, enabled=True))
    if kind not in ("directory", "zip"):
        raise HTTPException(404)
    # Release the read transaction while the body is in flight.
    await s.commit()
    remaining = TOTAL_BYTES + 4 * 1024**2

    async def bounded():
        nonlocal remaining
        message = await request.receive()
        remaining -= len(message.get("body", b""))
        if remaining < 0:
            raise ValueError("total_size")
        return message

    limited = Request(request.scope, bounded)
    store = Staging()
    with ExitStack() as cleanup:
        try:
            async with limited.form(
                max_files=FILE_COUNT + 1, max_fields=3, max_part_size=3 * 1024**2
            ) as form:
                items = await run_in_threadpool(
                    zip_upload if kind == "zip" else directory, form, store, cleanup
                )
        except StarletteError as exc:
            return invalid("file_count" if "Too many files" in str(exc.detail) else "manifest")
        except (ValueError, RecursionError) as exc:
            return invalid(str(exc))
        source = await managed_source(s, pid, sid, uid)
        if not source.enabled or source.kind != kind:
            raise HTTPException(409)
        created = now()
        stage = SourceStage(
            id=store.key(),
            project_id=pid,
            source_id=sid,
            user_id=uid,
            items=items,
            state="preview",
            created_at=created,
            expires_at=created + timedelta(hours=24),
        )
        review(stage, source.comparison)
        s.add(stage)
        s.add(Audit(actor_id=uid, project_id=pid, action="source.stage", target_id=sid))
        result = view(stage)
        await s.commit()
        cleanup.pop_all()
        return result


class Acceptance(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    token: str = Field(pattern="^[0-9a-f]{64}$")
    confirmed: bool
    decisions: dict[str, Literal["keep", "remove"]] = Field(max_length=FILE_COUNT)


@router.post("/{bid}/confirm", status_code=202)
async def confirm(pid: int, sid: int, bid: str, body: Acceptance, user: Ready, s: Session):
    stage, source = await owned_stage(s, pid, sid, user.id, bid)
    if stage.remote:
        raise HTTPException(409)
    if not body.confirmed:
        raise HTTPException(422)
    try:
        await run_in_threadpool(verify, stage, source.comparison, body.token, body.decisions)
    except (ValueError, OSError):
        raise HTTPException(409) from None
    await require_owner(s, pid, user.id)
    task = await s.scalar(select(SourceRequest).filter_by(stage_id=stage.id).with_for_update())
    if task:
        if task.token != body.token or task.decisions != body.decisions:
            raise HTTPException(409)
    else:
        if stage.state != "preview" or stage.expires_at <= now():
            raise HTTPException(409)
        task = SourceRequest(
            id=await s.run_sync(submit, pid, user.id, "source", stage.id),
            stage_id=stage.id,
            token=body.token,
            decisions=body.decisions,
            state="pending",
            created_at=now(),
        )
        stage.state = "confirmed"
        s.add(task)
        s.add(Audit(actor_id=user.id, project_id=pid, action="source.confirm", target_id=sid))
        await s.commit()
    return {"task_id": task.id, "state": task.state}


@router.delete("/{bid}", status_code=204)
async def cancel(pid: int, sid: int, bid: str, user: Ready, s: Session):
    stage, _ = await owned_stage(s, pid, sid, user.id, bid)
    if stage.state != "preview":
        raise HTTPException(409)
    stage.state = "cancelled"
    s.add(Audit(actor_id=user.id, project_id=pid, action="source.cancel", target_id=sid))
    # Persist invalidation first. A crash during deletion is retried by scheduled collection.
    await s.commit()
    await s.run_sync(collect, bid)
    await s.commit()


@router.get("/{bid}/progress")
async def progress(
    pid: int, sid: int, bid: str, user: Ready, s: Session, manifest: str | None = None
):
    from app.db.models import SnapshotFile
    from sqlalchemy import func

    source = await managed_source(s, pid, sid, user.id)
    task = await s.scalar(
        select(SourceRequest)
        .join(SourceStage)
        .where(
            SourceStage.id == bid,
            SourceStage.project_id == pid,
            SourceStage.source_id == sid,
            SourceStage.user_id == user.id,
        )
    )
    if source.kind in ("github", "gitlab"):
        from app.domain.repository_access import access

        if await s.run_sync(access, source, user.id) != "verified":
            raise HTTPException(404)
    if not task or not source.enabled:
        raise HTTPException(404)
    done, total = (
        await s.execute(
            select(func.count(SnapshotFile.version_id), func.count(SnapshotFile.path)).where(
                SnapshotFile.request_id == task.id
            )
        )
    ).one()
    result = {"task_id": task.id, "state": task.state, "done": done, "total": total}
    if task.state == "failed":
        failures = await s.execute(
            select(SnapshotFile.path, SnapshotFile.parser_error)
            .where(SnapshotFile.request_id == task.id, SnapshotFile.parser_error.is_not(None))
            .order_by(SnapshotFile.path)
        )
        result["failures"] = [{"path": p, "reason": code} for p, code in failures]
    if task.state == "candidate":
        from app.knowledge.candidate_tree import describe

        try:
            result.update(await s.run_sync(describe, task.id, manifest))
        except ValueError:
            raise HTTPException(409) from None
    return result


@router.post("/{bid}/publish")
async def publish(pid: int, sid: int, bid: str, user: Ready, s: Session):
    from app.knowledge.source_release import release

    source = await managed_source(s, pid, sid, user.id)
    stage = await s.scalar(
        select(SourceStage)
        .filter_by(id=bid, source_id=sid, project_id=pid, user_id=user.id)
        .with_for_update()
    )
    if not source.enabled or not stage:
        raise HTTPException(404)
    try:
        result = await s.run_sync(release, source, stage)
        await s.commit()
        return result
    except (ValueError, OSError):
        await s.rollback()
        raise HTTPException(409) from None


class RestoreText(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    current: str = Field(pattern="^[a-f0-9]{32}$")
    target: str = Field(pattern="^[a-f0-9]{32}$")


@router.post("/restore-text")
async def restore(pid: int, sid: int, body: RestoreText, user: Ready, s: Session):
    from app.domain.repository_access import access
    from app.knowledge.source_release import restore_text

    source = await managed_source(s, pid, sid, user.id)
    if (
        source.kind in ("github", "gitlab")
        and await s.run_sync(access, source, user.id) != "verified"
    ):
        raise HTTPException(404)
    try:
        result = await s.run_sync(restore_text, source, user.id, body.current, body.target)
        await s.commit()
        return result
    except (ValueError, OSError):
        await s.rollback()
        raise HTTPException(409) from None
