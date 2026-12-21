from uuid import uuid4

from app.db.models import Chunk, Evidence, SourceBlock
from app.jobs.tools import scope
from app.knowledge.search import scoped
from sqlalchemy import select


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

    def verify(self, s, job, key):
        if scope(job) != self.scope or key not in self.items:
            raise ValueError("unknown reference")
        v, p, blocks = self.items[key]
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
