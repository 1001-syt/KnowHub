"""Extractive notes. The immutable chunk remains the authority."""

import re

from app.db.models import Chunk, Document, Point
from app.jobs.tools import guard
from app.knowledge.search import scoped
from sqlalchemy import and_, select


def extract(body):
    if len(body) <= 420:
        return body
    important = re.search(
        r"[^。！？\n]{0,40}(?:目标|决定|决策|计划|变更|完成|进展|原因|20\d\d|goal|decision)[^。！？\n]{0,90}",
        body,
        re.IGNORECASE,
    )
    return " … ".join([body[:120], *([important[0]] if important else []), body[-140:]])


def collect(factory, ctx, limit=128, once=False):
    match = and_(Point.version_id == Chunk.version_id, Point.position == Chunk.position)
    while True:
        with factory.begin() as s:
            j = guard(s, ctx)

            def query(stmt, j=j):
                return scoped(stmt, j.user_id, j.project_id, j.revision).order_by(
                    Document.path, Chunk.position
                )

            missing = s.scalars(
                query(select(Chunk))
                .outerjoin(Point, match)
                .where(Point.version_id.is_(None))
                .limit(limit)
            ).all()
            if not missing:
                fields = select(
                    Document.path,
                    Chunk.version_id,
                    Chunk.position,
                    Chunk.section,
                    Chunk.sources,
                    Chunk.title,
                    Point.excerpt.label("body"),
                )
                return [dict(r) for r in s.execute(query(fields).join(Point, match)).mappings()]
            for row in missing:
                s.add(
                    Point(
                        version_id=row.version_id, position=row.position, excerpt=extract(row.body)
                    )
                )
        if once:
            return None
