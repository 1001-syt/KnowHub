"""Bind path-free import facts only within a single, immutable manifest."""

import ast
import posixpath

from app.knowledge.source_symbols import field, text

VERSION = "static-v1"


def imports(root, language, details, data):
    if language == "python":
        try:
            tree = ast.parse(data.decode("utf-8-sig"))
        except (SyntaxError, ValueError, OverflowError, RecursionError):
            return
        from app.knowledge.frameworks import inspect

        details["frameworks"] = list(inspect(tree))
        for stmt in tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                for name in stmt.names:
                    spec = (
                        name.name
                        if isinstance(stmt, ast.Import)
                        else "." * stmt.level + (stmt.module or "")
                    )
                    yield {
                        "spec": spec,
                        "line": name.lineno,
                        "local": name.asname or name.name.split(".")[0],
                        "member": name.name if isinstance(stmt, ast.ImportFrom) else None,
                    }
    else:
        for stmt in root.named_children:
            src = field(stmt, "source")
            if (
                stmt.has_error
                or stmt.type not in ("import_statement", "export_statement")
                or not src
            ):
                continue
            spec = text(src)[1:-1]
            clause = next((c for c in stmt.named_children if c.type == "import_clause"), None)
            bindings = []
            for n in clause.named_children if clause else []:
                if n.type == "identifier":
                    bindings.append((text(n), "default"))
                elif n.type == "namespace_import":
                    bindings.append((text(n.named_children[-1]), None))
                elif n.type == "named_imports":
                    for item in n.named_children:
                        key = text(field(item, "name"))
                        bindings.append((text(field(item, "alias")) or key, key))
            for local, member in bindings or [(None, None)]:
                yield {
                    "spec": spec,
                    "line": stmt.start_point.row + 1,
                    "local": local,
                    "member": member,
                }


def resolve(path, item, paths):
    spec = item["spec"]
    folder = posixpath.dirname(path)
    member = item["member"]
    if path.endswith((".py", ".pyi")):
        dots = len(spec) - len(spec.lstrip("."))
        parts = folder.split("/") if folder else []
        if dots > len(parts) + 1:
            return "unresolved", None, member
        prefix = parts[: len(parts) + 1 - dots] if dots else []
        stem = "/".join([*prefix, *spec[dots:].split(".")]).strip("/")

        def candidates(key):
            return paths.intersection({key + ".py", key + "/__init__.py", key + ".pyi"})

        matches = candidates(stem)
        if member:
            children = candidates((stem + "/" + member).lstrip("/"))
            if children and (
                not matches or not spec[dots:] or all(m.endswith("/__init__.py") for m in matches)
            ):
                matches = children
                member = None
        if (
            not matches
            and not dots
            and not any(p.startswith(spec.split(".")[0] + "/") for p in paths)
        ):
            return "external", None, member
    else:
        if not spec.startswith("."):
            return (
                ("external" if spec and not spec.startswith(("/", "#", "@/")) else "unresolved"),
                None,
                member,
            )
        stem = posixpath.normpath(posixpath.join(folder, spec))
        matches = paths.intersection(
            {stem}
            | {
                stem + extra + "." + ext
                for extra in ("", "/index")
                for ext in ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")
            }
        )
    if len(matches) != 1:
        return "unresolved", None, member
    return "local", next(iter(matches)), member


def reusable(graph, old, new):
    # Added/removed paths can also change previously unresolved imports.
    if old.keys() != new.keys():
        return set()
    changed = {p for p in new if new[p] != old[p]}
    return {
        p
        for p, edges in graph.items()
        if p not in changed and p in new and not any(e.get("target") in changed for e in edges)
    }


def link(analyses, previous=None, keep=frozenset()):
    paths = set(analyses)
    graph = {}
    for path, data in analyses.items():
        if path in keep:
            graph[path] = [
                edge for edge in previous[path] if edge["kind"] not in ("model", "route")
            ]
            continue
        edges = []
        for item in data.get("imports", []):
            status, target, member = resolve(path, item, paths)
            edges.append(dict(item, member=member, kind="import", status=status, target=target))
        graph[path] = edges
    from app.knowledge.source_bindings import references

    references(analyses, graph, keep)
    from app.knowledge.frameworks import routes

    routes(graph, analyses)
    return graph


def build(s, rid, base=None):
    from app.db.models import SnapshotFile, SourceAnalysis, SourceRequest
    from sqlalchemy import select

    rows = s.execute(
        select(SnapshotFile.path, SnapshotFile.analysis_id)
        .where(SnapshotFile.request_id == rid, SnapshotFile.analysis_id.is_not(None))
        .order_by(SnapshotFile.path)
    ).all()
    # Identical content may occur at many paths. Fetch each parse only once.
    ids = {aid for _, aid in rows}
    parsed = dict(
        s.execute(
            select(SourceAnalysis.id, SourceAnalysis.result).where(SourceAnalysis.id.in_(ids))
        ).all()
    )
    analyses = {path: parsed[aid] for path, aid in rows if parsed[aid].get("language") != "java"}
    if base:
        old = s.get(SourceRequest, base["ref"]).seal or {}
        if old.get("relation_version") == VERSION:
            previous = old.get("relations", {})
            old_ids = dict(
                s.execute(
                    select(SnapshotFile.path, SnapshotFile.analysis_id).where(
                        SnapshotFile.request_id == base["ref"],
                        SnapshotFile.analysis_id.is_not(None),
                    )
                ).all()
            )
            return link(analyses, previous, reusable(previous, old_ids, dict(rows)))
    return link(analyses)


def stack_evidence(s, rid, files):
    from app.db.models import SourceRequest
    from app.knowledge.technology import classify

    graph = (s.get(SourceRequest, rid).seal or {}).get("relations", {})
    refs, missing = [], []
    for path, v in files.items():
        seen = set()
        for edge in graph.get(path, []):
            if edge["kind"] != "import":
                continue
            name = edge["target"] or edge["spec"]
            key = (edge["line"], name)
            if key in seen:
                continue
            seen.add(key)
            rows = missing if edge["status"] == "unresolved" else refs
            rows.append(
                {
                    "kind": "reference",
                    "name": name,
                    "path": path,
                    "line": edge["line"],
                    "version_id": v.id,
                    "ecosystem": edge["status"],
                }
            )
    return dict(**classify(files, references=refs), unresolved=missing)


def walk_calls(graph, path, line, depth):
    from collections import deque

    queue = deque([(path, line, 0)])
    seen = set()
    while queue:
        p, start, d = queue.popleft()
        if (p, start) in seen or d >= min(8, depth):
            continue
        seen.add((p, start))
        for edge in graph.get(p, []):
            if edge["kind"] == "call" and edge["origin"] == start:
                yield dict(edge, path=p, depth=d + 1)
                queue.append((edge["target"], edge["definition"], d + 1))


def calls(graph, path, line, depth):
    return list(walk_calls(graph, path, line, depth))
