"""Only the source's explicit comparison may supply a prior version. Never publish here."""

from collections import Counter

from app.db.models import FileVersion, SnapshotFile, Source, SourcePath, SourceRequest, SourceStage
from app.jobs.failures import Failure
from app.knowledge import source_index
from app.knowledge.confirmation import verify
from app.knowledge.project_files import FILE_COUNT, TOTAL_BYTES, project_paths
from app.knowledge.source_cache import attach
from app.knowledge.source_versions import archive, read_version
from sqlalchemy import select


def moves(old, new, removed):
    before, after = Counter(old.values()), Counter(new.values())
    unique = {old[path]: path for path in removed if before[old[path]] == 1}
    return {
        path: unique[digest]
        for path, digest in new.items()
        if path not in old and digest in unique and after[digest] == 1
    }


def manifest(s, rid):
    request = s.get(SourceRequest, rid)
    sid = s.get(SourceStage, request.stage_id).source_id
    rows = s.execute(
        select(SnapshotFile.path, FileVersion, SourcePath.path)
        .outerjoin(FileVersion, SnapshotFile.version_id == FileVersion.id)
        .outerjoin(SourcePath, FileVersion.path_id == SourcePath.id)
        .where(SnapshotFile.request_id == rid)
        .order_by(SnapshotFile.path)
    )
    result = {}
    for path, version, original_path in rows:
        if not version or version.source_id != sid or path != original_path:
            raise ValueError("invalid snapshot entry")
        result[path] = version
    if not result and not s.get(SourceStage, request.stage_id).remote:
        raise ValueError("empty snapshot")
    return result


def prepare(s, rid):
    request = s.get(SourceRequest, rid, with_for_update=True)
    stage = s.get(SourceStage, request.stage_id)
    source = s.get(Source, stage.source_id, with_for_update=True)
    if not source.enabled or stage.state != "confirmed":
        raise ValueError("source unavailable")
    if request.state != "pending":
        if request.state in ("running", "candidate"):
            return
        raise ValueError("inactive request")
    base = source.comparison
    verify(stage, base, request.token, request.decisions)
    old = {}
    if base:
        previous = s.get(SourceRequest, base["ref"])
        if (
            not previous
            or previous.state not in ("candidate", "published")
            or s.get(SourceStage, previous.stage_id).source_id != source.id
        ):
            raise ValueError("invalid snapshot")
        old = manifest(s, previous.id)
        if {k: v.digest for k, v in old.items()} != base["files"]:
            raise ValueError("invalid baseline")
    removed = {k for k, choice in request.decisions.items() if choice == "remove"}
    # Excluded replacements and explicit keeps retain their previous original.
    items = {i["path"]: i for i in stage.items if not i["reason"]}
    before = {k: v.digest for k, v in old.items()}
    after = {k: d for k, d in before.items() if k not in removed}
    after.update({k: i["digest"] for k, i in items.items()})
    project_paths(list(after))
    total = sum(items[p]["size"] if p in items else old[p].size for p in after)
    if len(after) > FILE_COUNT or total > TOTAL_BYTES:
        raise ValueError("snapshot capacity")
    renamed = moves(before, after, removed)
    for path, digest in after.items():
        reused = old.get(path) if before.get(path) == digest else None
        if reused:
            read_version(reused)
        s.add(
            SnapshotFile(
                request_id=rid,
                path=path,
                version_id=reused.id if reused else None,
                moved_from=renamed.get(path),
            )
        )
    request.state = "running"
    s.flush()


def store_next(s, rid):
    """Commit the file and its completion marker together in the caller's transaction."""
    request = s.get(SourceRequest, rid, with_for_update=True)
    if request.state == "candidate":
        return False
    if request.state != "running":
        raise ValueError("inactive request")
    row = s.scalar(
        select(SnapshotFile)
        .where(
            SnapshotFile.request_id == rid,
            SnapshotFile.indexed_rows.is_(None),
            SnapshotFile.parser_error.is_(None),
        )
        .order_by(SnapshotFile.path)
        .limit(1)
        .with_for_update()
    )
    if not row:
        if s.scalar(
            select(SnapshotFile.path)
            .where(SnapshotFile.request_id == rid, SnapshotFile.parser_error.is_not(None))
            .limit(1)
        ):
            raise Failure("parser_failure")
        from app.knowledge.source_release import seal

        request.seal = seal(s, request)
        request.state = "candidate"
        return False
    stage = s.get(SourceStage, request.stage_id)
    source = s.get(Source, stage.source_id, with_for_update=True)
    if row.version_id:
        version = s.get(FileVersion, row.version_id)
        if version.source_id != stage.source_id:
            raise ValueError("invalid source")
    else:
        item = next(i for i in stage.items if i["path"] == row.path)
        version = archive(s, stage, item, (stage.remote or {}).get("sha"))
        row.version_id = version.id
    attach(s, row, version, source.comparison)
    if not row.parser_error and not source_index.reuse(s, row, source.comparison):
        source_index.index_file(s, row, version)
    s.flush()
    return True
