import json
from contextlib import ExitStack

from app.api.auth import Ready, Session
from app.db.models import (
    Audit,
    Document,
    DocumentVersion,
    ImportBatch,
    ImportItem,
    Normalized,
    SourceBlock,
)
from app.domain.access import authorize, require_owner
from app.domain.members import lock_project
from app.jobs.lifecycle import submit
from app.knowledge.paths import paths
from app.knowledge.preview import inspect_file, limits, preview
from app.knowledge.search import search
from app.knowledge.storage import Storage
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

router = APIRouter(prefix="/api/projects/{pid}")


def receive_files(form, store, cleanup):
    files = form.getlist("files")
    try:
        names = json.loads(form["paths"])
        if (
            not isinstance(names, list)
            or not files
            or len(files) != len(names)
            or not all(isinstance(f, UploadFile) for f in files)
        ):
            raise ValueError
        names = paths(names, form.get("root", ""))
    except (ValueError, KeyError, AttributeError, TypeError):
        raise HTTPException(422) from None
    rows = []
    keys = []
    for path, f in zip(names, files, strict=True):
        key = None
        if not (f.filename or "").lower().endswith(".md"):
            row = {"path": path, "size": f.size, "error": "extension", "digest": None}
        elif store:
            key = store.key()
            with store.writer(key) as output:
                cleanup.callback(store.staged(key).unlink, missing_ok=True)
                row = inspect_file(path, f.file, f.size, output)
            if row["error"]:
                store.staged(key).unlink()
                key = None
        else:
            row = inspect_file(path, f.file, f.size)
        rows.append(row)
        keys.append(key)
    return rows, keys


async def intake(pid, user, s, request, confirm):
    await require_owner(s, pid, user.id)
    _, count, total = limits()
    remaining = total + 1024**2

    async def bounded():
        nonlocal remaining
        message = await request.receive()
        remaining -= len(message.get("body", b""))
        if remaining < 0:
            raise HTTPException(413)
        return message

    limited = Request(request.scope, bounded)
    with ExitStack() as cleanup:
        async with limited.form(max_files=count + 1, max_fields=3) as form:
            rows, keys = await run_in_threadpool(
                receive_files, form, Storage() if confirm else None, cleanup
            )
            token = form.get("token")
        await lock_project(s, pid)
        await require_owner(s, pid, user.id)
        current = await s.execute(
            select(Document.path, DocumentVersion.digest)
            .join(DocumentVersion, Document.current_id == DocumentVersion.id)
            .where(Document.project_id == pid)
        )
        result = preview(rows, dict(current.all()))
        if not confirm:
            return result
        if result["error"] or not any(keys):
            raise HTTPException(422)
        if token != result["token"]:
            raise HTTPException(409)
        batch = ImportBatch(project_id=pid, user_id=user.id)
        s.add(batch)
        await s.flush()
        for row, key in zip(rows, keys, strict=True):
            s.add(
                ImportItem(
                    batch_id=batch.id,
                    path=row["path"],
                    digest=row["digest"],
                    stage=key,
                    state="pending" if key else "failed",
                    error=row["error"],
                )
            )
        batch.job_id = await s.run_sync(submit, pid, user.id, "import", f"batch-{batch.id}")
        s.add(
            Audit(actor_id=user.id, project_id=pid, target_id=batch.id, action="documents.import")
        )
        await s.commit()
        cleanup.pop_all()
        return {"id": batch.id, "job_id": batch.job_id}


@router.post("/imports/preview")
async def preflight(pid: int, user: Ready, s: Session, request: Request):
    return await intake(pid, user, s, request, False)


@router.post("/imports", status_code=202)
async def accept(pid: int, user: Ready, s: Session, request: Request):
    return await intake(pid, user, s, request, True)


def current_documents(pid):
    return (
        select(Document, DocumentVersion)
        .join(
            DocumentVersion,
            (Document.current_id == DocumentVersion.id)
            & (Document.id == DocumentVersion.document_id),
        )
        .where(Document.project_id == pid, Document.deleted_at.is_(None))
    )


def describe(doc, version, role):
    result = {
        "id": doc.id,
        "path": doc.path,
        "name": doc.path.split("/")[-1],
        "version": version.number,
        "uploaded_at": version.uploaded_at,
        "published_at": version.published_at,
    }
    if role == "owner":
        result["replace_path"] = doc.path
    return result


@router.get("/documents")
async def directory(pid: int, user: Ready, s: Session):
    role = await authorize(s, pid, user.id, "content")
    rows = await s.execute(current_documents(pid).order_by(Document.path))
    return [describe(doc, v, role) for doc, v in rows]


@router.get("/documents/{did}")
async def read(pid: int, did: int, user: Ready, s: Session):
    role = await authorize(s, pid, user.id, "content")
    row = (
        await s.execute(current_documents(pid).where(Document.id == did).with_for_update(read=True))
    ).first()
    if not row:
        raise HTTPException(404)
    doc, v = row
    blocks = (
        await s.scalars(
            select(SourceBlock).filter_by(version_id=v.id).order_by(SourceBlock.position)
        )
    ).all()
    return dict(
        **describe(doc, v, role),
        text=(await s.get(Normalized, v.id)).body,
        sections=[{"id": b.position, "title": b.title} for b in blocks if b.kind == "heading"],
        blocks=[
            {"id": b.position, "section": b.section, "body": b.body, "kind": b.kind, "line": b.line}
            for b in blocks
        ],
    )


@router.delete("/documents/{did}", status_code=204)
async def remove(pid: int, did: int, user: Ready, s: Session, version: int | None = None):
    from app.db.models import Project
    from app.domain.revisions import revise
    from app.knowledge.publication import overview
    from sqlalchemy import func

    await require_owner(s, pid, user.id)
    project = await s.get(Project, pid, with_for_update=True, populate_existing=True)
    await require_owner(s, pid, user.id)
    row = (
        await s.execute(current_documents(pid).where(Document.id == did).with_for_update())
    ).first()
    if not row:
        raise HTTPException(404)
    doc, current = row
    if version != current.number:
        raise HTTPException(409)
    doc.current_id = None
    doc.deleted_at = func.utc_timestamp()
    revision = await s.run_sync(revise, pid, [(did, None)])
    project.last_deletion_revision = revision
    await s.run_sync(overview, pid, user.id, revision)
    s.add(Audit(actor_id=user.id, project_id=pid, target_id=did, action="document.delete"))
    await s.commit()


def can_retry(item, job):
    return bool(
        item.stage
        and (
            item.state == "failed"
            or (
                job.state in ("failed", "cancelled")
                and item.state in ("pending", "parsing", "indexing")
            )
        )
    )


async def batch_for(s, pid, bid, uid, lock=False):
    from app.db.models import Job

    await require_owner(s, pid, uid)
    query = (
        select(ImportBatch, Job)
        .join(Job, ImportBatch.job_id == Job.id)
        .where(ImportBatch.project_id == pid, ImportBatch.id == bid)
    )
    row = (await s.execute(query.with_for_update() if lock else query)).first()
    if not row:
        raise HTTPException(404)
    items = (
        await s.scalars(select(ImportItem).filter_by(batch_id=bid).order_by(ImportItem.id))
    ).all()
    return *row, items


@router.get("/imports")
async def recent(pid: int, user: Ready, s: Session):
    await require_owner(s, pid, user.id)
    return list(
        await s.scalars(
            select(ImportBatch.id)
            .filter_by(project_id=pid)
            .order_by(ImportBatch.id.desc())
            .limit(20)
        )
    )


@router.get("/imports/{bid}")
async def status(pid: int, bid: int, user: Ready, s: Session):
    batch, job, items = await batch_for(s, pid, bid, user.id)
    return {
        "id": batch.id,
        "state": job.state,
        "items": [
            {"path": i.path, "state": i.state, "error": i.error, "retryable": can_retry(i, job)}
            for i in items
        ],
    }


@router.post("/imports/{bid}/retry", status_code=202)
async def retry(pid: int, bid: int, user: Ready, s: Session):
    batch, job, items = await batch_for(s, pid, bid, user.id, True)
    if job.state in ("queued", "running"):
        raise HTTPException(409)
    eligible = [i for i in items if can_retry(i, job)]
    if not eligible:
        raise HTTPException(409)
    for item in eligible:
        item.state = "pending"
        item.error = None
    batch.job_id = await s.run_sync(submit, pid, user.id, "import", f"retry-{job.id}")
    s.add(Audit(actor_id=user.id, project_id=pid, target_id=bid, action="documents.retry"))
    await s.commit()
    return {"id": bid, "job_id": batch.job_id}


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=256)
    revision: int | None = Field(default=None, ge=0)
    limit: int = Field(default=12, ge=1, le=20)


@router.post("/search")
async def project_search(pid: int, body: SearchRequest, user: Ready, s: Session):
    return await s.run_sync(search, user.id, pid, body.revision, body.query, body.limit)
