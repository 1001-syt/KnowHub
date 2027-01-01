"""Publish a complete version under the project lock; readers follow only current_id."""

from hashlib import sha256

from app.db.models import (
    Audit,
    Document,
    DocumentVersion,
    ImportBatch,
    ImportItem,
    Membership,
    Project,
)
from app.domain.access import memberships
from app.domain.revisions import revise
from app.jobs import lifecycle
from app.knowledge.indexing import index_version
from app.knowledge.markdown import parse
from app.knowledge.storage import Storage
from sqlalchemy import func, select


def overview(s, pid, uid, revision):
    from app.db.models import Job

    existing = s.scalar(
        select(Job.id)
        .filter_by(project_id=pid, kind="overview", revision=revision)
        .where(~Job.request_key.startswith("sg:"))
    )
    if existing:
        return existing
    return lifecycle.submit(s, pid, uid, "overview", f"revision-{revision}")


def flush_overview(s, batch, uid):
    if not batch.overview_pending:
        return
    project = s.get(Project, batch.project_id, with_for_update=True, populate_existing=True)
    overview(s, project.id, uid, project.revision)
    batch.overview_pending = False


def release(s, jid, aid, iid, parsed):
    job = lifecycle.current(s, jid, aid)
    pid = job.project_id
    s.get(Project, pid, with_for_update=True, populate_existing=True)
    item = s.get(ImportItem, iid, with_for_update=True)
    batch = s.get(ImportBatch, item.batch_id)
    if (
        batch.job_id != jid
        or batch.project_id != pid
        or item.state in ("published", "unchanged", "failed")
    ):
        raise lifecycle.Conflict
    if not s.scalar(
        memberships(job.user_id).where(Membership.project_id == pid, Membership.role == "owner")
    ):
        raise PermissionError
    store = Storage()
    if sha256(store.staged(item.stage).read_bytes()).hexdigest() != item.digest:
        raise OSError("integrity")
    doc = s.scalar(select(Document).filter_by(project_id=pid, path=item.path).with_for_update())
    number = 1
    if doc is None:
        doc = Document(project_id=pid, path=item.path)
        s.add(doc)
        s.flush()
    else:
        if doc.current_id and s.get(DocumentVersion, doc.current_id).digest == item.digest:
            item.state = "unchanged"
            item.version_id = doc.current_id
            return
        number = 1 + s.scalar(
            select(func.max(DocumentVersion.number)).filter_by(document_id=doc.id)
        )
    version = DocumentVersion(
        document_id=doc.id,
        number=number,
        digest=item.digest,
        user_id=batch.user_id,
        uploaded_at=batch.uploaded_at,
        published_at=lifecycle.now(s),
    )
    s.add(version)
    s.flush()
    store.publish(item.stage, pid, doc.id, version.id)
    index_version(s, version.id, parsed)
    doc.deleted_at = None
    doc.current_id = item.version_id = version.id
    from app.jobs.extract import enqueue

    enqueue(s, pid, batch.user_id, f"d{version.id}")
    item.state = "published"
    revise(s, pid, [(doc.id, version.id)])
    batch.overview_pending = True
    if not s.scalar(
        select(ImportItem.id)
        .where(
            ImportItem.batch_id == batch.id,
            ImportItem.state.in_(("pending", "parsing", "indexing")),
        )
        .limit(1)
    ):
        flush_overview(s, batch, job.user_id)
    s.add(
        Audit(actor_id=job.user_id, project_id=pid, target_id=version.id, action="document.publish")
    )
    lifecycle.current(s, jid, aid)


def process(job, aid):
    from app.jobs.worker import sessions

    factory = sessions()
    store = Storage()
    with factory() as s:
        batch = s.scalars(select(ImportBatch).filter_by(job_id=job.id)).one()
        ids = s.scalars(
            select(ImportItem.id).filter_by(batch_id=batch.id).order_by(ImportItem.id)
        ).all()
    for iid in ids:
        with factory.begin() as s:
            lifecycle.current(s, job.id, aid)
            item = s.get(ImportItem, iid)
            if item.state in ("published", "unchanged", "failed"):
                continue
            item.state = "parsing"
            key = item.stage
        error = "parse"
        try:
            raw = store.staged(key).read_bytes()
            parsed = parse(raw)
            with factory.begin() as s:
                lifecycle.current(s, job.id, aid)
                s.get(ImportItem, iid).state = "indexing"
            error = "index"
            with factory.begin() as s:
                release(s, job.id, aid, iid, parsed)
        except lifecycle.Conflict:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate each file and expose only stable error codes
            if isinstance(exc, PermissionError):
                error = "access"
            elif isinstance(exc, OSError):
                error = "storage"
            with factory.begin() as s:
                lifecycle.current(s, job.id, aid)
                failed = s.get(ImportItem, iid)
                failed.state = "failed"
                failed.error = error
                s.add(
                    Audit(
                        actor_id=job.user_id,
                        project_id=job.project_id,
                        target_id=iid,
                        action="document.failed",
                        result=error,
                    )
                )
            continue
        store.staged(key).unlink(missing_ok=True)
    with factory.begin() as s:
        lifecycle.current(s, job.id, aid)
        flush_overview(s, s.get(ImportBatch, batch.id), job.user_id)
    return f"batch-{batch.id}"
