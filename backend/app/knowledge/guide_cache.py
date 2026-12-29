"""Local source overviews share work only across identical current entitlements."""

import json
from hashlib import sha256
from uuid import uuid4

from app.db.models import (
    FileVersion,
    Guide,
    Job,
    ModelConfiguration,
    Project,
    Revision,
    SnapshotFile,
    SourceGuide,
    SourcePolicy,
)
from app.jobs import lifecycle, tools
from app.jobs.failures import Failure, message
from app.jobs.source_tools import permissions
from app.knowledge import guide
from app.knowledge.source_guide import assemble, observe
from app.knowledge.source_query import visible
from sqlalchemy import select

VERSION = "structure-v3"


def identity(s, pid, uid):
    sources = visible(s, pid, uid)
    if not sources:
        return None, {}, None
    policies = []
    for sid in sorted(v["source_id"] for v in sources.values()):
        version = s.scalar(
            select(SourcePolicy.version)
            .filter_by(source_id=sid)
            .order_by(SourcePolicy.version.desc())
            .limit(1)
            .with_for_update(read=True)
        )
        policies.append((sid, version or 0))
    mid = s.scalar(
        select(ModelConfiguration.id)
        .filter_by(active=True, verified=True)
        .with_for_update(read=True)
    )
    digest = sha256(json.dumps([policies, VERSION, guide.VERSION, mid]).encode()).hexdigest()
    return digest, sources, mid


def retained(s, row, project, sources):
    if row.revision < project.last_deletion_revision:
        return False
    if row.revision == project.revision:
        return True
    old = s.get(Revision, (project.id, row.revision)).snapshots or {}
    for rid, source in sources.items():
        prev = old.get(str(source["source_id"]))
        if not prev:
            return False
        if prev != rid:

            def paths(snapshot):
                return set(s.scalars(select(SnapshotFile.path).filter_by(request_id=snapshot)))

            if paths(prev) - paths(rid):
                return False
    return True


def request(s, project, uid, retry=False):
    # API holds the project lock across lookup, job insertion and commit.
    pid = project.id
    key, sources, mid = identity(s, pid, uid)
    if not sources:
        return None
    row = s.get(SourceGuide, (pid, project.revision, key))
    job = s.get(Job, row.job_id) if row else None
    if retry and (not job or job.state not in ("failed", "cancelled")):
        raise lifecycle.Conflict
    if not row or retry:
        jid = lifecycle.submit(s, pid, uid, "overview", "sg:" + uuid4().hex)
        if row:
            row.job_id = jid
        else:
            row = SourceGuide(project_id=pid, revision=project.revision, scope=key, job_id=jid)
            s.add(row)
        job = s.get(Job, jid)
    result = {
        "revision": project.revision,
        "task": job.id,
        "state": "generating",
        "guide": None,
        "stale": False,
    }
    if job.state in ("failed", "cancelled"):
        result.update(state="failed", message=message(job.reason))
    if row.generated_at:
        result["state"] = "ready"
    else:
        row = s.scalar(
            select(SourceGuide)
            .where(
                SourceGuide.project_id == pid,
                SourceGuide.scope == key,
                SourceGuide.generated_at.is_not(None),
                SourceGuide.revision < project.revision,
            )
            .order_by(SourceGuide.revision.desc())
            .limit(1)
        )
        if not row or not retained(s, row, project, sources):
            return result
        result["stale"] = True
    content = row.content["sections"].copy()
    # Document summaries are separately published by the existing document worker.
    doc = s.scalar(
        select(Guide).filter_by(
            project_id=pid, revision=row.revision, model_id=mid, prompt=guide.VERSION
        )
    )
    if doc:
        for section, items in doc.content.items():
            if section == "缺口与冲突":
                content[section] = items + content[section]
            else:
                content[section] = items
    result["guide"] = {
        "content": content,
        "coverage": row.content["coverage"],
        "revision": row.revision,
        "scope": key,
        "generated_at": row.generated_at.isoformat() + "Z",
        "model_id": mid,
        "prompt": VERSION,
    }
    return result


def current(s, job):
    tools.guard(s, tools.scope(job))
    key, sources, _ = identity(s, job.project_id, job.user_id)
    row = s.scalar(select(SourceGuide).filter_by(job_id=job.id))
    if not row or row.scope != key or row.generated_at:
        raise Failure("access_changed")
    return row, sources


def collect(factory, job, limit=24, once=False):
    # Ordered immutable snapshot files give the checkpoint a stable cursor.
    # A partial JSON document is never served without a publication timestamp.
    while True:
        with factory.begin() as s:
            row, sources = current(s, job)
            notes = (row.content or {}).get("notes", [])
            stmt = (
                select(SnapshotFile)
                .where(SnapshotFile.request_id.in_(list(sources)))
                .order_by(SnapshotFile.request_id, SnapshotFile.path)
                .offset(len(notes))
                .limit(limit + 1)
            )
            files = list(s.scalars(stmt))
            allowed = permissions(s, job) is not None
            notes = notes + [observe(s, file, allowed) for file in files[:limit]]
            row.content = {"notes": notes}
            if len(files) <= limit:
                return notes
        if once:
            return None


def build(factory, job):
    notes = collect(factory, job)
    content = assemble(notes, job.id)
    with factory.begin() as s:
        row, _ = current(s, job)
        row.content = content
        row.generated_at = lifecycle.now(s)
        lifecycle.complete(s, job.id, job.attempt_id, job.id)


def reference(s, key, uid):
    from app.knowledge.source_read import excerpt, snapshot_commit

    _, jid, rid, version, line = key.split(".")
    row = s.scalar(select(SourceGuide).filter_by(job_id=jid))
    if not row or not row.generated_at:
        raise LookupError
    project = s.get(Project, row.project_id, with_for_update={"read": True})
    digest, sources, _ = identity(s, row.project_id, uid)
    if digest != row.scope or not retained(s, row, project, sources):
        raise LookupError
    if not any(
        key in item["refs"] for section in row.content["sections"].values() for item in section
    ):
        raise LookupError
    file = s.get(FileVersion, int(version))
    pins = s.get(Revision, (project.id, row.revision)).snapshots or {}
    if not file or pins.get(str(file.source_id)) != rid:
        raise LookupError
    name = s.scalar(select(SnapshotFile.path).filter_by(request_id=rid, version_id=file.id))
    if not name:
        raise LookupError
    return dict(
        kind="source",
        path=name,
        status="current" if project.revision == row.revision else "updated",
        snapshot_id=rid,
        version=file.id,
        commit_sha=snapshot_commit(s, rid, file),
        symbol=None,
        **excerpt(file, int(line), int(line)),
    )
