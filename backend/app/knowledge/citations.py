from hashlib import sha256
from uuid import uuid4

from app.db.models import Chunk, DevelopmentEvidence, Evidence, SourceBlock, SourceEvidence
from app.jobs.tools import guard, scope
from app.knowledge.search import scoped
from app.knowledge.source_read import read
from sqlalchemy import select


def binding(job, data):
    fields = data.copy()
    text = fields.pop("text")
    return dict(fields, attempt_id=job.attempt_id, digest=sha256(text.encode()).hexdigest())


class Registry:
    def __init__(self, job):
        self.scope = scope(job)
        self.items = {}

    def offer(self, rows):
        result = []
        for row in rows:
            key = uuid4().hex
            self.items[key] = (row["version_id"], row["position"], list(row["sources"]))
            sid = f"{row['version_id']}:{row['section']}:{row['position']}"
            result.append({**row, "id": key, "section_id": sid})
        return result

    def offer_source(self, s, snapshot_id, version_id, first, last):
        job = guard(s, self.scope)
        if job.kind != "answer":
            raise ValueError("private answer required")
        data = read(s, job.project_id, job.user_id, snapshot_id, version_id, first, last)
        key = uuid4().hex
        self.items[key] = binding(job, data)
        return dict(data, id=key)

    def offer_record(self, sid, rid, position, record):
        from app.knowledge.project_diff import fingerprint

        key = uuid4().hex
        self.items[key] = DevelopmentEvidence(
            id=key,
            attempt_id=self.scope["attempt_id"],
            source_id=sid,
            snapshot_id=rid,
            position=position,
            digest=fingerprint(record),
        )
        return key

    def verify(self, s, job, key):
        if scope(job) != self.scope or key not in self.items:
            raise ValueError("unknown reference")
        item = self.items[key]
        if isinstance(item, DevelopmentEvidence):
            from app.knowledge.record_read import evidence

            guard(s, self.scope)
            try:
                evidence(s, job, item)
            except LookupError:
                raise ValueError("invalid record") from None
            return item
        if isinstance(item, dict):
            guard(s, self.scope)
            try:
                data = read(
                    s,
                    job.project_id,
                    job.user_id,
                    item["snapshot_id"],
                    item["version_id"],
                    item["first"],
                    item["last"],
                )
            except (LookupError, OSError):
                raise ValueError("invalid source") from None
            if item != binding(job, data):
                raise ValueError("changed source")
            return SourceEvidence(id=key, **item)
        v, p, blocks = item
        stmt = scoped(select(Chunk), job.user_id, job.project_id, job.revision)
        row = s.scalar(stmt.where(Chunk.version_id == v, Chunk.position == p))
        if (
            not row
            or not blocks
            or row.sources != blocks
            or not all(s.get(SourceBlock, (v, b)) for b in blocks)
        ):
            raise ValueError("invalid source")
        return Evidence(id=key, attempt_id=job.attempt_id, version_id=v, position=p, blocks=blocks)
