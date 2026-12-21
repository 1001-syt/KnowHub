"""Search a single current revision. Use the caller's authenticated identity."""

import re

from app.db.models import Chunk, Document, DocumentVersion, Membership, Project, RevisionEntry
from app.domain.access import memberships
from fastapi import HTTPException
from sqlalchemy import Integer, and_, func, select
from sqlalchemy.dialects.mysql import match


def scoped(statement, uid, pid, revision):
    return (
        statement.select_from(Chunk)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .join(
            Document,
            and_(
                Document.id == DocumentVersion.document_id,
                Document.current_id == Chunk.version_id,
                Document.deleted_at.is_(None),
            ),
        )
        .join(
            RevisionEntry,
            and_(
                RevisionEntry.document_id == Document.id,
                RevisionEntry.project_id == Document.project_id,
                RevisionEntry.version_id == Chunk.version_id,
            ),
        )
        .join(Project, Project.id == Document.project_id)
        .where(
            Project.id == pid,
            Project.revision == revision,
            RevisionEntry.number == revision,
            memberships(uid).where(Membership.project_id == pid).exists(),
        )
    )


def search(s, uid, pid, revision, query, limit=12):
    if not 1 <= limit <= 20 or not 1 <= len(query.strip()) <= 256:
        raise ValueError("invalid search")
    if not s.scalar(memberships(uid).where(Membership.project_id == pid)):
        raise HTTPException(403)
    current = s.scalar(select(Project.revision).where(Project.id == pid))
    if revision is not None and revision != current:
        raise HTTPException(409)
    terms = list(dict.fromkeys(re.findall(r"[a-z0-9_][a-z0-9_.+#-]*|[^\W\da-z_]+", query.lower())))[
        :12
    ]
    hits = {}
    if terms and current:
        full = match(
            Chunk.title, Chunk.body, Chunk.terms, against=" ".join(terms)
        ).in_natural_language_mode()
        title = sum((func.locate(t, Chunk.title) > 0).cast(Integer) for t in terms)
        exact = sum((func.locate(t, Chunk.terms) > 0).cast(Integer) for t in terms)
        # FULLTEXT statistics include unrelated versions. Exact term coverage
        # must dominate global IDF and dense, repetitive ngram matches.
        coverage = sum(
            ((func.locate(t, Chunk.title) > 0) | (func.locate(t, Chunk.terms) > 0)).cast(Integer)
            for t in terms
        )
        lexical = coverage * 10 + title + exact
        fields = select(
            Document.path,
            Chunk.version_id,
            Chunk.position,
            Chunk.section,
            Chunk.title,
            Chunk.body,
            Chunk.sources,
        )
        for condition, score in [
            (full, full / (1.0 + full)),
            (coverage > 0, lexical),
        ]:
            stmt = scoped(fields.add_columns(score.label("score")), uid, pid, current)
            rows = s.execute(
                stmt.where(condition)
                .order_by(score.desc(), Document.path, Chunk.position)
                .limit(limit)
            )
            for row in rows.mappings():
                hits[(row.version_id, row.position)] = dict(row)
    ranked = sorted(hits.values(), key=lambda r: (-r["score"], r["path"], r["position"]))
    for hit in ranked:
        del hit["score"]
    return {"revision": current, "hits": ranked[:limit]}
