"""A bounded, depth-first directory listing. Names describe location only."""

from collections import Counter

from app.db.models import SnapshotFile, SourceRequest
from app.knowledge.capabilities import capabilities
from app.knowledge.project_files import TEXT_LANGUAGES
from app.knowledge.snapshots import manifest
from app.knowledge.source_parser import LANGUAGES
from sqlalchemy import select


def tree(files, moved):
    categories, languages = Counter(), Counter()
    entries, seen = [], set()
    for path in sorted(files, key=lambda p: p.split("/")):
        parts = path.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            if folder not in seen:
                entries.append({"type": "directory", "path": folder})
                seen.add(folder)
        v = files[path]
        if v.category in LANGUAGES | TEXT_LANGUAGES:
            languages[v.category] += 1
            categories["source"] += 1
        else:
            categories[v.category] += 1
        entries.append(
            {
                "type": "file",
                "path": path,
                "category": v.category,
                "version_id": v.id,
                "moved_from": moved.get(path),
            }
        )
    return {"entries": entries, "categories": dict(categories), "languages": dict(languages)}


def describe(s, rid, path=None):
    moved = dict(
        s.execute(
            select(SnapshotFile.path, SnapshotFile.moved_from).where(
                SnapshotFile.request_id == rid, SnapshotFile.moved_from.is_not(None)
            )
        ).all()
    )
    from app.knowledge.relations import stack_evidence

    files = manifest(s, rid)
    selected = files if path is None else {p: v for p, v in files.items() if p == path}
    listing = tree(files, moved)
    summaries = dict(
        s.execute(
            select(SnapshotFile.path, SnapshotFile.analysis).where(SnapshotFile.request_id == rid)
        ).all()
    )
    graph = (s.get(SourceRequest, rid).seal or {}).get("relations", {})
    for entry in listing["entries"]:
        if entry["type"] != "file":
            continue
        key = entry["path"]
        entry["capabilities"] = capabilities(
            entry["category"], summaries.get(key), graph.get(key, ())
        )
        if summaries.get(key) and summaries[key].get("status") != "metadata":
            entry["analysis"] = {k: v for k, v in summaries[key].items() if k != "parts"}
    return {"tree": listing, "stack": stack_evidence(s, rid, selected)}
