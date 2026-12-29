"""Path-free parse data under the source lock, with per-snapshot bindings."""

from app.db.models import SnapshotFile, SourceAnalysis, SourceRequest, SourceStage
from app.knowledge import source_chunks, source_parser
from app.knowledge.project_files import TEXT_LANGUAGES
from app.knowledge.source_versions import read_version
from sqlalchemy import select

EXTRACTOR = "symbols-v4"


def attach(s, row, version, base=None):
    lang = version.category
    if not source_parser.structured(lang):
        if lang in TEXT_LANGUAGES:
            from app.knowledge import text_chunks

            if base:
                prior = s.get(SnapshotFile, (base["ref"], row.path))
                old = (prior.analysis or {}) if prior else {}
                if (
                    prior
                    and prior.version_id == version.id
                    and not prior.analysis_id
                    and old.get("rule") == text_chunks.RULE
                    and old.get("language") == lang
                    and old.get("status") == "text"
                ):
                    row.analysis = dict(old, reused=True)
                    return
            parts = list(text_chunks.split(read_version(version)))
            row.analysis = {
                "status": "text",
                "rule": text_chunks.RULE,
                "language": lang,
                "reused": False,
                "parts": parts,
                "chunks": sum(not x["oversize"] for x in parts),
                "oversize": [x["first"] for x in parts if x["oversize"]],
            }
        elif lang not in {"document", "dependency", "deployment"}:
            row.parser_error = "unsupported"
        return
    key = {
        "source_id": version.source_id,
        "digest": version.digest,
        "language": lang,
        "parser": f"{source_parser.ENGINE}/{source_parser.GRAMMARS[lang]}/{EXTRACTOR}",
        "rule": source_chunks.RULE,
    }
    cached = s.scalar(select(SourceAnalysis).filter_by(**key))
    reused = cached is not None
    if not reused:
        try:
            data = source_parser.analyze(row.path, lang, read_version(version))
        except source_parser.ParserFailure as exc:
            row.parser_error = exc.reason
            return
        if data["status"] not in ("ok", "partial"):
            row.parser_error = data["status"]
            return
        cached = SourceAnalysis(**key, result=data)
        s.add(cached)
        s.flush()
    result = cached.result
    row.analysis_id = cached.id
    row.analysis = {
        "status": result["status"],
        "reused": reused,
        "definitions": len(result["symbols"]) - 1,
        "chunks": len(result["chunks"]),
        "uses": len(result["uses"]),
        "errors": len(result["errors"]),
        "first_error": next(iter(result["errors"]), None),
    }


def bound(s, rid, path):
    """Internal candidate data only. Resolve all ownership from the confirmed request."""
    from app.knowledge.snapshots import manifest

    request = s.get(SourceRequest, rid)
    if not request or request.state != "candidate":
        raise ValueError("unavailable candidate")
    stage = s.get(SourceStage, request.stage_id)
    version = manifest(s, rid).get(path)
    row = s.get(SnapshotFile, (rid, path))
    if not version or not row.analysis_id:
        raise ValueError("unavailable analysis")
    cached = s.get(SourceAnalysis, row.analysis_id)
    if (cached.source_id, cached.digest, cached.language) != (
        stage.source_id,
        version.digest,
        version.category,
    ):
        raise ValueError("mismatched analysis")
    return {
        **cached.result,
        "analysis_id": cached.id,
        "source_id": stage.source_id,
        "project_id": stage.project_id,
        "snapshot_id": rid,
        "path": path,
        "version_id": version.id,
        "chunks": source_chunks.version_chunks(cached.result, version.id),
    }
