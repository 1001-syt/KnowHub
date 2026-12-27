"""Read members' current revision, never all successful candidates."""

from app.db.models import Project, Revision, Source, SourceHit, SourceRequest, SourceStage
from app.domain.sources import readable_sources
from sqlalchemy import select


def visible(s, pid, uid):
    project = s.get(Project, pid, with_for_update={"read": True}, populate_existing=True)
    if not project or not project.revision:
        return {}
    pins = s.get(Revision, (pid, project.revision)).snapshots or {}
    if not pins:
        return {}
    rows = s.execute(
        readable_sources(pid, uid)
        .join(SourceStage, SourceStage.source_id == Source.id)
        .join(SourceRequest, SourceRequest.stage_id == SourceStage.id)
        .where(SourceRequest.id.in_(pins.values()), SourceRequest.state == "published")
        .with_only_columns(Source.id, Source.name, SourceRequest.id)
        .with_for_update(read=True)
    )
    return {
        rid: {"source_id": sid, "name": name}
        for sid, name, rid in rows
        if pins.get(str(sid)) == rid
    }


def visible_hits(s, pid, uid):
    return select(SourceHit).where(SourceHit.snapshot_id.in_(list(visible(s, pid, uid))))


async def availability(s, pid, uid, revision):
    from app.db.models import RevisionEntry

    docs = await s.scalar(
        select(RevisionEntry.version_id).filter_by(project_id=pid, number=revision).limit(1)
    )
    if docs is not None:
        return "documents"
    return "sources" if await s.run_sync(visible, pid, uid) else "empty"


def location(hit, sources):
    return {
        **sources[hit.snapshot_id],
        "snapshot_id": hit.snapshot_id,
        "version_id": hit.version_id,
        "path": hit.path,
        "symbol": hit.name,
        "owner": hit.owner,
        "first": hit.first,
        "last": hit.last,
        "kind": hit.kind,
    }


def definitions(s, pid, uid, name, source_id=None, path=None, owner=None):
    sources = visible(s, pid, uid)
    if source_id is not None:
        sources = {rid: v for rid, v in sources.items() if v["source_id"] == source_id}
    stmt = select(SourceHit).where(
        SourceHit.snapshot_id.in_(list(sources)),
        SourceHit.kind == "definition",
        SourceHit.name == name,
    )
    if path is not None:
        stmt = stmt.where(SourceHit.path == path)
    if owner is not None:
        stmt = stmt.where(SourceHit.owner == owner)
    return [
        location(hit, sources)
        for hit in s.scalars(stmt.order_by(SourceHit.path, SourceHit.first, SourceHit.id))
    ]
