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

    if (row.analysis or {}).get("status") == "text":
        for part in row.analysis["parts"]:
            if not part["oversize"]:
                hit("text", part, body=data[part["start"] : part["end"]].decode())
        if not count:
            # A file with no readable lines remains visible in the directory only.
            hit("unreadable", {"first": 1, "last": 1})
    elif version.category == "deployment" and any(
        f["ecosystem"] == "compose" for f in version.facts or ()
    ):
        from app.knowledge.compose_services import public_lines

        for number, label in public_lines(data).items():
            hit("service", {"first": number, "last": number}, name=label, body=label)
        if not count:
            hit("file", {"first": 1, "last": 1})
    else:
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
    elif version.category == "dependency":
        from app.knowledge.manifest_index import declarations

        for record in declarations(version.facts or ()):
            hit(**record)
    elif version.category == "document":
        for block in parse(data).blocks:
            hit(
                "document",
                {"first": block.line, "last": block.line + block.text.count("\n")},
                body=block.text,
            )
    row.indexed_rows = count
    s.flush()


def reuse(s, row, base):
    """Copy immutable hits only for the same path, version and parse result."""
    from app.db.models import SnapshotFile, SourceRequest
    from sqlalchemy import insert, literal, select

    if not base:
        return False
    metadata = row.analysis is None
    if (
        metadata
        and (s.get(SourceRequest, base["ref"]).seal or {}).get("metadata_version") != "metadata-v1"
    ):
        return False
    if not metadata and not (row.analysis_id or row.analysis.get("reused")):
        return False
    older = s.get(SnapshotFile, (base["ref"], row.path))
    if not older or (older.version_id, older.analysis_id) != (row.version_id, row.analysis_id):
        return False
    fields = [col for col in SourceHit.__table__.columns if col.name not in ("snapshot_id", "id")]
    prior = (
        select(literal(row.request_id), *fields)
        .where(
            SourceHit.snapshot_id == older.request_id,
            SourceHit.version_id == row.version_id,
            SourceHit.path == row.path,
        )
        .order_by(SourceHit.id)
    )
    count = s.execute(
        insert(SourceHit.__table__).from_select(
            ["snapshot_id", *[col.name for col in fields]], prior
        )
    ).rowcount
    if count != older.indexed_rows or not count:
        raise ValueError("incomplete previous index")
    row.indexed_rows = count
    if metadata:
        row.analysis = {"status": "metadata", "reused": True}
    return True
