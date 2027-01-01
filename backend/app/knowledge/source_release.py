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
from app.knowledge.project_files import TEXT_LANGUAGES
from app.knowledge.snapshots import manifest
from app.knowledge.source_parser import structured
from app.knowledge.source_versions import read_version
from sqlalchemy import func, select


def check_text(s, rid, files, rows):
    """Compare each physical interval and its indexed bytes against the original."""
    from collections import defaultdict

    from app.knowledge.reading import MAX_BYTES, MAX_LINES
    from app.knowledge.source_text import SourceText

    expected = {
        r.path: r
        for r in rows
        if (files[r.path].category in TEXT_LANGUAGES or (r.analysis or {}).get("status") == "text")
        and not r.analysis_id
    }
    hits = defaultdict(list)
    for h in s.scalars(
        select(SourceHit)
        .where(SourceHit.snapshot_id == rid, SourceHit.kind.in_(["text", "unreadable"]))
        .order_by(SourceHit.id)
    ):
        if (
            h.path not in expected
            or h.version_id != expected[h.path].version_id
            or any((h.name, h.notes, h.owner, h.terms))
        ):
            raise ValueError("unbound text")
        hits[h.path].append((h.kind, h.first, h.last, h.body))
    for path, row in expected.items():
        summary = row.analysis or {}
        if (
            summary.get("status") != "text"
            or "parts" not in summary
            or summary.get("language") != files[path].category
            or not summary.get("rule")
        ):
            raise ValueError("missing text analysis")
        src = SourceText(read_version(files[path]))
        target = []
        pos = 0
        for part in summary["parts"]:
            a, b = part["first"], part["last"]
            raw = src.lines(a, b)
            size = len(raw.encode())
            if (
                not size
                or b - a >= MAX_LINES
                or part["start"] != pos
                or src.starts[a - 1] != pos
                or part["end"] != pos + size
                or part["oversize"] != (size > MAX_BYTES)
                or (part["oversize"] and a != b)
            ):
                raise ValueError("invalid text range")
            pos += size
            if not part["oversize"]:
                target.append(("text", a, b, raw))
        if (
            pos != len(src.data)
            or len(target) != summary["chunks"]
            or row.indexed_rows != max(1, len(target))
            or hits[path] != (target or [("unreadable", 1, 1, "")])
        ):
            raise ValueError("incomplete text")


def checked(s, rid, *, restoring=False):
    files = manifest(s, rid)
    counts = dict(
        s.execute(
            select(SourceHit.version_id, func.count())
            .where(SourceHit.snapshot_id == rid)
            .group_by(SourceHit.version_id)
        ).all()
    )
    rows = list(s.scalars(select(SnapshotFile).filter_by(request_id=rid)))
    check_text(s, rid, files, rows)
    for row in rows:
        v = files[row.path]
        is_text = (row.analysis or {}).get("status") == "text"
        if is_text and (row.analysis_id or v.category not in TEXT_LANGUAGES):
            raise ValueError("conflicting analysis")
        if (
            not row.indexed_rows
            or row.indexed_rows != counts.pop(v.id, None)
            or row.parser_error
            or (
                structured(v.category)
                and not row.analysis_id
                and not (restoring and (row.analysis or {}).get("status") == "text")
            )
        ):
            raise ValueError("incomplete")
    if restoring:
        actual = {
            row.path: row.analysis["rule"]
            for row in rows
            if (row.analysis or {}).get("status") == "text"
        }
        if actual != (s.get(SourceRequest, rid).seal or {}).get("text_rules", {}):
            raise ValueError("text rules changed")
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

    text_rules = {
        r.path: r.analysis["rule"]
        for r in s.scalars(select(SnapshotFile).filter_by(request_id=request.id))
        if (r.analysis or {}).get("status") == "text"
    }
    return {
        "index_version": "manifest-v1" + ("/" + fingerprint(text_rules) if text_rules else ""),
        "text_rules": text_rules,
        "metadata_version": "metadata-v1",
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
    from app.jobs.extract import enqueue

    for version in files.values():
        if version.category == "document" and version.stage_id == stage.id:
            enqueue(s, pid, stage.user_id, f"f{version.id}")
    return {"state": request.state, "revision": number}


def restore_text(s, source, uid, current, target):
    """Re-pin an already published index only. Never revert files, commits or policies."""
    comparison = source.comparison
    if not source.enabled or not comparison or comparison.get("ref") != current:
        raise ValueError("stale")
    active = s.get(SourceRequest, current)
    prior = s.get(SourceRequest, target)
    if not active or not active.seal or not prior or prior.state != "published" or not prior.seal:
        raise ValueError("not published")
    stage = s.get(SourceStage, prior.stage_id)
    if (
        not stage
        or stage.source_id != source.id
        or stage.project_id != source.project_id
        or comparison.get("remote") != stage.remote
        or prior.seal["remote"] != fingerprint(stage.remote)
        or prior.seal["versions"] != active.seal["versions"]
        or prior.seal["relation_version"] != active.seal["relation_version"]
    ):
        raise ValueError("incompatible")
    rules = prior.seal.get("text_rules", {})
    if not rules.items() > active.seal.get("text_rules", {}).items():
        raise ValueError("no text fallback")
    files = checked(s, target, restoring=True)
    if prior.seal["versions"] != {p: v.id for p, v in files.items()}:
        raise ValueError("changed")
    for version in files.values():
        read_version(version)
    source.comparison = {**comparison, "ref": target}
    number = revise(s, source.project_id, [], source=(source.id, target))
    s.add(
        Audit(
            actor_id=uid,
            project_id=source.project_id,
            target_id=source.id,
            action="source.restore_text",
        )
    )
    return {"snapshot_id": target, "revision": number}
