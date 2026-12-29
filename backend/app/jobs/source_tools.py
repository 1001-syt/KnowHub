"""Short-lived source locations, never paths supplied to a filesystem."""

import json
import time
from uuid import uuid4

from app.db.models import FileVersion, SnapshotFile, SourcePolicy
from app.jobs.failures import Failure
from app.jobs.tools import guard
from app.knowledge.reading import fit, identity, missing, window
from app.knowledge.source_query import definitions, visible
from app.knowledge.source_text import SourceText
from app.knowledge.source_versions import read_version
from app.protocol import SourceResult, Tool
from sqlalchemy import select

LOCAL = "当前来源未完全授权外发，已仅在站内检索。可打开引用或在项目目录核对原文。"


def permissions(s, job):
    # The question itself can contain a path. Keep the whole turn local
    # unless all visible snapshot categories are cleared.
    result = {}
    for rid, source in visible(s, job.project_id, job.user_id).items():
        sid = source["source_id"]
        policy = s.scalar(
            select(SourcePolicy)
            .filter_by(source_id=sid)
            .order_by(SourcePolicy.version.desc())
            .limit(1)
            .with_for_update(read=True)
        )
        categories = s.scalars(
            select(FileVersion.category)
            .join(SnapshotFile, SnapshotFile.version_id == FileVersion.id)
            .where(SnapshotFile.request_id == rid)
            .distinct()
        )
        required = {
            "paths_symbols",
            *("documents" if c == "document" else "code" for c in categories),
        }
        from app.knowledge.record_read import stage_for

        if (stage_for(s, rid).remote or {}).get("development", {}).get("count"):
            required.add("development")
        if not policy or not all(getattr(policy, c) for c in required):
            return None
        result[rid] = policy.version
    return result


def local(s, job, question, registry):
    from app.knowledge.source_search import search

    refs = []
    for hit in search(s, job.project_id, job.user_id, question[:256])["hits"][:3]:
        try:
            row = registry.offer_source(
                s,
                hit["snapshot_id"],
                hit["version_id"],
                hit["first"],
                min(hit["last"], hit["first"] + 11),
            )
        except ValueError:
            continue
        refs.append(row["id"])
    return json.dumps([{"text": LOCAL, "refs": refs}])


class SourceTools:
    def __init__(self, registry, policies=None, focus=None, *, strategy="legacy"):
        self.strategy = strategy
        self.focus = focus
        self.policies = policies
        self.registry = registry
        self.locations = {}
        self.remaining = 32768
        self.seen = {}
        self.bodies = {}
        self.pending = 0
        self.calls = 0
        self.deadline = time.monotonic() + 90

    def authorize(self, s, job):
        if time.monotonic() >= self.deadline:
            raise Failure("timeout")

        current = permissions(s, job)
        if not current or self.policies is not None and current != self.policies:
            raise Failure("access_changed")
        self.policies = current

    def span(self, hit, *extra):
        first, last = hit["first"], hit["last"]
        gaps = missing(identity(hit), first, last, [*self.seen, *extra])
        return {"first": first, "last": last, "unread": [list(g) for g in gaps]}

    def locate(self, hit):
        locator = uuid4().hex
        self.locations[locator] = hit
        return {
            **({"basis": "text"} if hit.get("kind") == "text" else {}),
            "locator": locator,
            "span": self.span(hit),
            "path": hit["path"],
            "symbol": ".".join(filter(None, [hit["owner"], hit["symbol"]])),
            "first": hit["first"],
            "last": hit["last"],
        }

    def excerpt(self, s, locator, first, last, rows, room, source=None):
        hit = self.locations.get(locator)
        if not hit or not hit["first"] <= first <= last <= hit["last"]:
            raise ValueError("location")
        if source is None:
            source = SourceText(read_version(s.get(FileVersion, hit["version_id"])))
        for a, b in missing(identity(hit), first, last, self.seen):

            def proposed(start, end, text):
                return {
                    "span": self.span(hit, (*identity(hit), start, end)),
                    **({"basis": "text"} if hit.get("kind") == "text" else {}),
                    "locator": locator,
                    "path": hit["path"],
                    "symbol": hit["symbol"],
                    "id": "0" * 32,
                    "first": start,
                    "last": end,
                    "text": text,
                }

            def fits(start, end, text):
                return room(proposed(start, end, text))

            end = fit(source, a, b, fits)
            if end is None:
                return False
            value = self.registry.offer_source(s, hit["snapshot_id"], hit["version_id"], a, end)
            row = proposed(a, end, value["text"])
            row["id"] = value["id"]
            self.seen[(*identity(hit), a, end)] = value["id"]
            self.bodies[value["id"]] = value["text"]
            rows.append(row)
            if end < b:
                return False
        return True

    def call(self, s, request):
        msg = Tool.model_validate(request)
        ctx = self.registry.scope
        job = guard(s, ctx)
        if job.kind != "answer" or msg.run_id != job.id or msg.attempt_id != job.attempt_id:
            raise ValueError("attempt")
        self.authorize(s, job)
        pid, uid = job.project_id, job.user_id
        args = msg.args
        rows = []
        header = {
            "version": "1",
            "kind": "source_result",
            "run_id": job.id,
            "attempt_id": job.attempt_id,
            "request_id": msg.request_id,
        }

        def cost(items):
            return len(json.dumps(dict(header, rows=items), ensure_ascii=False).encode())

        self.pending = max(0, self.pending - 1)
        ceiling = self.remaining - min(self.remaining // 2, self.pending * 4096)
        allowance = ceiling

        def room(row):
            return len(rows) < 50 and cost([*rows, row]) <= allowance

        if args.name == "browse_directory":
            prefix = args.directory.rstrip("/")
            if prefix:
                prefix += "/"
            stmt = (
                select(SnapshotFile.path)
                .where(
                    SnapshotFile.request_id.in_(list(visible(s, pid, uid))),
                    SnapshotFile.path.startswith(prefix, autoescape=True),
                )
                .order_by(SnapshotFile.path)
            )
            paths = {}
            for path in s.scalars(stmt):
                child, sep, _ = path[len(prefix) :].partition("/")
                paths[prefix + child + sep] = None
                if len(paths) == 50:
                    break
            rows = [{"path": p} for p in paths]
        elif args.name == "find_definition":
            rows = [self.locate(hit) for hit in definitions(s, pid, uid, args.symbol)[:20]]
        elif args.name == "query_relations":
            from app.knowledge.relation_query import query

            rows = [self.locate(hit) for hit in query(s, pid, uid, args.kind, args.query, 20)]
        elif args.name == "search_source":
            from app.knowledge.source_search import search

            rows = []
            hits = search(s, pid, uid, args.query)["hits"]
            if self.focus and self.focus["symbol"] == args.query.strip():
                hits = [self.focus]
            for rank, hit in enumerate(hits):
                version = s.get(FileVersion, hit["version_id"])
                if version.category == "deployment" and hit["kind"] == "file":
                    continue
                source = SourceText(read_version(version))
                first, last = window(source, hit, rank, args.query, self.strategy)
                loc = self.locate(hit)
                reserve = (len(hits) - rank - 1) * 2048 if self.strategy == "candidate" else 0
                allowance = ceiling - min(reserve, max(0, (ceiling - cost(rows)) // 2))
                before = len(rows)
                if (
                    not self.excerpt(s, loc["locator"], first, last, rows, room, source)
                    and len(rows) == before
                ):
                    if room(loc):
                        rows.append(loc)
                    elif not rows:
                        raise Failure("context")
        elif args.name == "query_development":
            from app.knowledge.record_read import query

            rows = []
            for row in query(s, job, args, self.registry):
                if cost([*rows, row]) > min(16000, self.remaining):
                    break
                rows.append(row)
                self.seen[row["id"]] = row["id"]
        elif args.name == "read_lines":
            if not self.excerpt(s, args.locator, args.first, args.last, rows, room) and not rows:
                raise Failure("context")
        else:
            raise ValueError("unavailable")
        size = cost(rows)
        if size > self.remaining:
            raise Failure("context")
        result = SourceResult(**header, rows=rows).model_dump(exclude_unset=True)
        self.remaining -= size
        return result
