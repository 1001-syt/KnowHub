"""Version-bound metadata. Never grant access through an annotation."""

from app.db.models import (
    Document,
    DocumentVersion,
    FileVersion,
    KnowledgeEntry,
    SnapshotFile,
    Source,
    SourceRequest,
    SourceStage,
)
from app.domain.repository_access import verified
from app.knowledge.source_query import visible
from fastapi import HTTPException
from sqlalchemy import select


def entries(s, pid, action):
    return s.scalars(
        select(KnowledgeEntry).filter_by(project_id=pid, action=action).order_by(KnowledgeEntry.id)
    )


def latest(s, pid, action):
    return {e.subject: e for e in entries(s, pid, action)}


def record(s, pid, uid, action, subject, **data):
    row = KnowledgeEntry(project_id=pid, actor_id=uid, action=action, subject=subject, data=data)
    s.add(row)
    s.flush()
    return row


def catalog(s, pid, uid):
    labels = latest(s, pid, "classify")
    result = {}
    docs = (
        select(Document, DocumentVersion)
        .join(DocumentVersion)
        .where(Document.project_id == pid, Document.deleted_at.is_(None))
    )
    for doc, v in s.execute(docs):
        key = f"d{v.id}"
        result[key] = {
            "key": key,
            "document_id": doc.id,
            "source_id": None,
            "version_id": v.id,
            "path": doc.path,
            "uploaded_at": v.uploaded_at,
            "current": v.id == doc.current_id,
            "kind": "unknown",
            "category": "document",
        }
    pins = visible(s, pid, uid)
    allowed = verified(s, pid, uid).with_only_columns(Source.id)
    files = (
        select(SnapshotFile, FileVersion, SourceStage.created_at)
        .join(FileVersion, SnapshotFile.version_id == FileVersion.id)
        .join(SourceStage, SourceStage.id == FileVersion.stage_id)
        .join(SourceRequest, SourceRequest.id == SnapshotFile.request_id)
        .where(FileVersion.source_id.in_(allowed), SourceRequest.state == "published")
        .order_by(SourceRequest.created_at)
    )
    for f, v, created in s.execute(files):
        key = f"f{v.id}"
        if key in result and result[key]["current"]:
            continue
        result[key] = {
            "key": key,
            "source_id": v.source_id,
            "version_id": v.id,
            "path": f.path,
            "uploaded_at": created,
            "current": f.request_id in pins,
            "snapshot_id": f.request_id,
            "kind": "unknown" if v.category in ("document", "dependency", "deployment") else "code",
            "category": v.category,
        }
    statuses = {}
    for event in entries(s, pid, "status"):
        statuses[event.subject] = event
        if event.subject in result and event.data["status"] in ("retired", "replaced"):
            result[event.subject]["withdrawn"] = event.id
    for key, row in result.items():
        row.update(status=None, effective=None)
        if key in statuses:
            row.update(statuses[key].data)
        if key in labels:
            row.update(labels[key].data)
    return result


def require(rows, key):
    if key not in rows:
        raise HTTPException(404)
    return rows[key]


def backfill(s, pid, uid):
    known = latest(s, pid, "classify")
    rows = catalog(s, pid, uid)
    for key in rows.keys() - known.keys():
        record(s, pid, uid, "classify", key, kind=rows[key]["kind"])
    return len(rows.keys() - known.keys())


def active(row):
    from datetime import date

    return row["status"] == "active" and (
        not row["effective"] or row["effective"] <= date.today().isoformat()
    )


def read(s, pid, items, span):
    from hashlib import sha256

    from app.knowledge.source_read import excerpt
    from app.knowledge.source_text import SourceText
    from app.knowledge.storage import Storage

    r = require(items, span["key"])
    a, b = span["first"], span["last"]
    try:
        if "document_id" in r:
            v = s.get(DocumentVersion, r["version_id"])
            raw = Storage().read(pid, v.document_id, v.id)
            if sha256(raw).hexdigest() != v.digest:
                raise HTTPException(404)
            if b - a >= 60:
                raise ValueError
            text = SourceText(raw).lines(a, b)
            if len(text.encode()) > 16384:
                raise ValueError
        else:
            text = excerpt(s.get(FileVersion, r["version_id"]), a, b)["text"]
    except ValueError:
        raise HTTPException(422) from None
    except OSError:
        raise HTTPException(404) from None
    return dict(r, project_id=pid, first=a, last=b, text=text)


def describe(e):
    return dict(e.data, id=e.id, actor=e.actor_id, time=e.created_at)


def edges(s, pid, items):
    return [
        describe(e)
        for e in entries(s, pid, "replace")
        if e.subject in items and e.data["new"] in items
    ]


def replace(s, pid, uid, items, old, new):
    previous = require(items, old)
    target = require(items, new)
    links = {e.subject: e.data["new"] for e in entries(s, pid, "replace")}
    if old == new or old in links or new in links or new in links.values():
        raise HTTPException(409)
    record(s, pid, uid, "status", old, status="replaced", effective=previous["effective"])
    record(s, pid, uid, "status", new, status="active", effective=target["effective"])
    return describe(record(s, pid, uid, "replace", old, old=old, new=new))


def link(s, pid, uid, items, pair):
    doc = read(s, pid, items, pair["document"])
    code = read(s, pid, items, pair["code"])
    if doc["category"] != "document" or code["category"] in (
        "document",
        "dependency",
        "deployment",
    ):
        raise HTTPException(422)
    record(s, pid, uid, "link", doc["key"], **pair)


def links(s, pid, items, key):
    results = []
    for edge in entries(s, pid, "link"):
        keys = {p["key"] for p in edge.data.values()}
        if key in keys and keys <= items.keys():
            results.append(
                dict(
                    changed=any(not items[k]["current"] for k in keys),
                    **{name: read(s, pid, items, p) for name, p in edge.data.items()},
                )
            )
    return results
