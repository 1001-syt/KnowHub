"""Short-lived source locations, never paths supplied to a filesystem."""

import json
from uuid import uuid4

from app.db.models import FileVersion, SnapshotFile, SourcePolicy
from app.jobs.tools import guard
from app.knowledge.source_query import definitions, visible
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
    def __init__(self, registry, policies=None, focus=None):
        self.focus = focus
        self.policies = policies
        self.registry = registry
        self.locations = {}
        self.remaining = 32768
        self.seen = {}

    def authorize(self, s, job):
        from app.jobs.failures import Failure

        current = permissions(s, job)
        if not current or self.policies is not None and current != self.policies:
            raise Failure("access_changed")
        self.policies = current

    def locate(self, hit):
        locator = uuid4().hex
        self.locations[locator] = hit
        return {
            "locator": locator,
            "path": hit["path"],
            "symbol": ".".join(filter(None, [hit["owner"], hit["symbol"]])),
            "first": hit["first"],
            "last": hit["last"],
        }

    def excerpt(self, s, locator, first, last):
        hit = self.locations.get(locator)
        if not hit or first > hit["last"] + 60 or last < hit["first"] - 60:
            raise ValueError("location")
        key = (hit["snapshot_id"], hit["version_id"], first, last)
        if key in self.seen:
            return None
        value = self.registry.offer_source(s, hit["snapshot_id"], hit["version_id"], first, last)
        self.seen[key] = value["id"]
        return dict(
            locator=locator,
            **{key: value[key] for key in ("id", "path", "symbol", "first", "last", "text")},
        )

    def call(self, s, request):
        msg = Tool.model_validate(request)
        ctx = self.registry.scope
        job = guard(s, ctx)
        if job.kind != "answer" or msg.run_id != job.id or msg.attempt_id != job.attempt_id:
            raise ValueError("attempt")
        self.authorize(s, job)
        pid, uid = job.project_id, job.user_id
        args = msg.args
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
            if self.focus and self.focus["symbol"] in args.query:
                hits = [self.focus]
            for hit in hits:
                loc = self.locate(hit)
                try:
                    rows.append(
                        self.excerpt(
                            s, loc["locator"], hit["first"], min(hit["last"], hit["first"] + 11)
                        )
                    )
                except ValueError:
                    rows.append(loc)
        elif args.name == "query_development":
            from app.knowledge.record_read import query

            rows = []
            for row in query(s, job, args, self.registry):
                if len(json.dumps([*rows, row], ensure_ascii=False).encode()) > min(
                    16000, self.remaining
                ):
                    break
                rows.append(row)
                self.seen[row["id"]] = row["id"]
        elif args.name == "read_lines":
            rows = [self.excerpt(s, args.locator, args.first, args.last)]
        else:
            raise ValueError("unavailable")
        rows = [row for row in rows if row is not None]
        cost = len(json.dumps(rows, ensure_ascii=False).encode())
        if cost > self.remaining:
            from app.jobs.failures import Failure

            raise Failure("context")
        self.remaining -= cost
        return SourceResult(
            version="1",
            kind="source_result",
            run_id=job.id,
            attempt_id=job.attempt_id,
            request_id=msg.request_id,
            rows=rows,
        ).model_dump(exclude_unset=True)
