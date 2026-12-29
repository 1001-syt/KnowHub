"""Recheck sealed candidate after temporary upload bytes may already be gone."""

from app.db.models import (
    Audit,
    Job,
    Project,
    Revision,
    SnapshotFile,
    Source,
    SourceHit,
    SourceRequest,
    SourceStage,
)
from app.domain.revisions import revise
from app.knowledge.project_diff import fingerprint
from app.knowledge.snapshots import manifest
from app.knowledge.source_parser import LANGUAGES
from app.knowledge.source_versions import read_version
from sqlalchemy import func, select


def checked(s, rid):
    files = manifest(s, rid)
    counts = dict(
        s.execute(
            select(SourceHit.version_id, func.count())
            .where(SourceHit.snapshot_id == rid)
            .group_by(SourceHit.version_id)
        ).all()
    )
    for row in s.scalars(select(SnapshotFile).filter_by(request_id=rid)):
        v = files[row.path]
        if (
            not row.indexed_rows
            or row.indexed_rows != counts.pop(v.id, None)
            or row.parser_error
            or (v.category in LANGUAGES and not row.analysis_id)
        ):
            raise ValueError("incomplete")
    if counts:
        raise ValueError("extra index")
    return files


def seal(s, request):
    stage = s.get(SourceStage, request.stage_id)
    files = checked(s, request.id)
    base = s.get(Source, stage.source_id).comparison
    expected = dict(base["files"]) if base else {}
    for path, choice in request.decisions.items():
        if choice == "remove":
            expected.pop(path, None)
    expected.update({i["path"]: i["digest"] for i in stage.items if not i["reason"]})
    if expected != {p: v.digest for p, v in files.items()} or stage.review["base"] != fingerprint(
        base
    ):
        raise ValueError("incomplete manifest")
    from app.knowledge.relations import VERSION, build

    return {
        "index_version": "manifest-v1",
        "relation_version": VERSION,
        "relations": build(s, request.id, base),
        "base": stage.review["base"],
        "remote": fingerprint(stage.remote),
        "versions": {p: v.id for p, v in files.items()},
    }


def register(s, pid, sid, uid, number):
    if not s.get(Revision, (pid, number)).source_pending:
        raise ValueError("missing guide request")
    s.add(Audit(actor_id=uid, project_id=pid, target_id=sid, action="source.publish"))


def release(s, source, stage):
    request = s.scalar(select(SourceRequest).filter_by(stage_id=stage.id).with_for_update())
    if (
        not request
        or request.state != "candidate"
        or not request.seal
        or s.get(Job, request.id).state != "succeeded"
    ):
        raise ValueError("inactive")
    if request.seal.get("remote", fingerprint(None)) != fingerprint(stage.remote):
        raise ValueError("changed")
    if request.seal["base"] != fingerprint(source.comparison):
        raise ValueError("stale")
    if (stage.remote or {}).get("development"):
        from app.knowledge.development import checked_records

        checked_records(stage)
    files = checked(s, request.id)
    if request.seal["versions"] != {p: v.id for p, v in files.items()}:
        raise ValueError("changed")
    for v in files.values():
        read_version(v)
    digests = {p: v.digest for p, v in files.items()}
    pid = source.project_id
    if (
        source.comparison
        and (s.get(SourceRequest, source.comparison["ref"]).seal or {}).get("relation_version")
        == request.seal.get("relation_version")
        and (s.get(SourceRequest, source.comparison["ref"]).seal or {}).get("index_version")
        == request.seal.get("index_version")
        and digests == source.comparison["files"]
        and source.comparison.get("remote") == stage.remote
    ):
        request.state = "unchanged"
        return {"state": request.state, "revision": s.get(Project, pid).revision}
    request.state = "published"
    source.comparison = {"ref": request.id, "files": digests}
    if stage.remote:
        source.comparison = {**source.comparison, "remote": stage.remote}
    s.flush()
    number = revise(s, pid, [], source=(source.id, request.id))
    register(s, pid, source.id, stage.user_id, number)
    return {"state": request.state, "revision": number}
