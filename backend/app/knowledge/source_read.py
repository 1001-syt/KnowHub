"""Line numbers are inclusive. Only the server resolves the private storage key."""

from app.db.models import FileVersion, SnapshotFile, SourceHit
from app.knowledge.reading import MAX_BYTES, MAX_LINES
from app.knowledge.source_query import visible
from app.knowledge.source_text import SourceText
from app.knowledge.source_versions import read_version
from sqlalchemy import select


def snapshot_commit(s, rid, version):
    from app.db.models import SourceRequest, SourceStage

    stage = s.get(SourceStage, s.get(SourceRequest, rid).stage_id)
    return stage.remote["sha"] if stage.remote else version.commit_sha


def excerpt(version, first, last):
    if type(first) is not int or type(last) is not int or not 1 <= last - first + 1 <= MAX_LINES:
        raise ValueError("range")
    source = SourceText(read_version(version))
    if not source.data:
        raise ValueError("empty original")
    if version.category == "deployment" and any(
        f["ecosystem"] == "compose" for f in version.facts or ()
    ):
        from app.knowledge.compose_services import public_lines

        allowed = public_lines(source.data)
        for n in range(first, last + 1):
            if n not in allowed and source.lines(n, n).strip() != "services:":
                raise ValueError("restricted deployment line")
    text = source.lines(first, last)
    if len(text.encode()) > MAX_BYTES:
        raise ValueError("bytes")
    start = source.starts[first - 1]
    return {
        "text": text,
        "first": first,
        "last": last,
        "start": start,
        "end": start + len(text.encode()),
    }


def read(s, pid, uid, snapshot_id, version_id, first, last):
    source = visible(s, pid, uid).get(snapshot_id)
    if not source:
        raise LookupError
    row = s.execute(
        select(SnapshotFile.path, FileVersion)
        .join(FileVersion, FileVersion.id == SnapshotFile.version_id)
        .where(
            SnapshotFile.request_id == snapshot_id,
            FileVersion.id == version_id,
            FileVersion.source_id == source["source_id"],
        )
    ).one_or_none()
    if not row:
        raise LookupError
    path, version = row
    symbol = s.scalar(
        select(SourceHit.name)
        .where(
            SourceHit.snapshot_id == snapshot_id,
            SourceHit.version_id == version_id,
            SourceHit.kind == "definition",
            SourceHit.first <= first,
            SourceHit.last >= last,
        )
        .order_by(SourceHit.last - SourceHit.first, SourceHit.id.desc())
        .limit(1)
    )
    return dict(
        project_id=pid,
        source_id=version.source_id,
        snapshot_id=snapshot_id,
        version_id=version_id,
        path=path,
        commit_sha=snapshot_commit(s, snapshot_id, version),
        symbol=symbol,
        **excerpt(version, first, last),
    )


def history(s, job, ref):
    from hashlib import sha256

    from app.db.models import Answer, Revision, Source
    from app.domain.repository_access import verified

    pid = job.project_id
    source = s.scalar(
        verified(s, pid, job.user_id).where(Source.id == ref.source_id).with_for_update(read=True)
    )
    answer = s.get(Answer, job.id)
    pins = s.get(Revision, (pid, job.revision)).snapshots or {}
    version = s.get(FileVersion, ref.version_id)
    original = s.get(SnapshotFile, (ref.snapshot_id, ref.path))
    if (
        not source
        or not answer
        or ref.project_id != pid
        or not any(ref.id in r["refs"] for r in answer.content)
        or pins.get(str(ref.source_id)) != ref.snapshot_id
        or not original
        or original.version_id != ref.version_id
        or version.source_id != ref.source_id
        or snapshot_commit(s, ref.snapshot_id, version) != ref.commit_sha
    ):
        raise LookupError
    part = excerpt(version, ref.first, ref.last)
    if (
        part["start"] != ref.start
        or part["end"] != ref.end
        or sha256(part["text"].encode()).hexdigest() != ref.digest
    ):
        raise LookupError
    # Follow confirmed moves across intervening snapshots; an unrelated later
    # publication must not make a rename look like a deletion.
    path = ref.path
    previous = ref.snapshot_id
    status = "current"
    for pins in s.scalars(
        select(Revision.snapshots)
        .where(Revision.project_id == pid, Revision.number > job.revision)
        .order_by(Revision.number)
    ):
        current = (pins or {}).get(str(ref.source_id))
        if not current or current == previous:
            continue
        previous = current
        row = s.get(SnapshotFile, (current, path))
        if row:
            if status != "moved" and row.version_id != ref.version_id:
                status = "updated"
            continue
        path = s.scalar(
            select(SnapshotFile.path).filter_by(request_id=current, moved_from=path).limit(1)
        )
        if path is None:
            status = "deleted"
            break
        status = "moved"
    return dict(
        kind="source",
        status=status,
        path=ref.path,
        version=ref.version_id,
        snapshot_id=ref.snapshot_id,
        commit_sha=ref.commit_sha,
        symbol=ref.symbol,
        **part,
    )
