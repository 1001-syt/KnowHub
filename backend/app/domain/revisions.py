"""Project lock serializes deltas. A missing version in a delta removes the entry."""

from app.db.models import Project, Revision, RevisionEntry
from sqlalchemy import select


def versions(s, pid, number):
    if not s.get(Revision, (pid, number)):
        raise LookupError
    rows = s.execute(
        select(RevisionEntry.document_id, RevisionEntry.version_id).filter_by(
            project_id=pid, number=number
        )
    )
    return dict(rows.all())


def revise(s, pid, changes, *, source=None):
    pairs = list(changes)
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate document")
    project = s.get(Project, pid, with_for_update=True, populate_existing=True)
    if project is None:
        raise LookupError
    previous = project.revision
    docs = versions(s, pid, previous) if previous else {}
    for document, version in pairs:
        if version is None:
            docs.pop(document, None)
        else:
            docs[document] = version
    number = previous + 1
    pinned = dict(s.get(Revision, (pid, previous)).snapshots or {}) if previous else {}
    if source:
        sid, rid = source
        pinned[str(sid)] = rid
    s.add(Revision(project_id=pid, number=number, snapshots=pinned, source_pending=bool(pinned)))
    s.flush()
    s.add_all(
        RevisionEntry(project_id=pid, number=number, document_id=d, version_id=v)
        for d, v in docs.items()
    )
    s.flush()
    project.revision = number
    s.flush()
    from app.db.models import Job
    from app.jobs.invalidate import invalidate

    invalidate(s, "revision_changed", Job.project_id == pid, Job.revision != number)
    return number


def snapshot(s, pid):
    project = s.get(Project, pid, with_for_update={"read": True}, populate_existing=True)
    if not project:
        raise LookupError
    return project.revision or None
