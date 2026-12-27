"""Each hit belongs to a single snapshot and immutable original."""

import re

from app.db.models import SourceAnalysis, SourceHit
from app.knowledge.markdown import parse
from app.knowledge.source_versions import read_version


def words(name):
    separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    return " ".join(re.findall(r"[^\W_]+", separated)).casefold()


def index_file(s, row, version):
    data = read_version(version)
    count = 0

    def hit(kind, region, name="", owner="", notes="", body=""):
        nonlocal count
        s.add(
            SourceHit(
                snapshot_id=row.request_id,
                version_id=version.id,
                path=row.path,
                kind=kind,
                name=name,
                owner=owner,
                terms=words(name),
                notes=notes,
                body=body,
                first=region["first"],
                last=region["last"],
            )
        )
        count += 1

    hit("file", {"first": 1, "last": 1})
    if row.analysis_id:
        result = s.get(SourceAnalysis, row.analysis_id).result
        symbols = result["symbols"]
        for symbol in symbols[1:]:
            parent = symbols[symbol["parent"]]
            hit(
                "definition",
                symbol,
                symbol["name"],
                parent["name"] if symbol["parent"] else "",
                symbol.get("doc") or "",
            )

        def raw(part):
            return data[part["start"] : part["end"]].decode()

        for part in result.get("comments", []):
            hit("comment", part, notes=raw(part))
        for part in result["chunks"]:
            hit("chunk", part, body=raw(part))
    elif version.category == "document":
        for block in parse(data).blocks:
            hit(
                "document",
                {"first": block.line, "last": block.line + block.text.count("\n")},
                body=block.text,
            )
    row.indexed_rows = count
    s.flush()
