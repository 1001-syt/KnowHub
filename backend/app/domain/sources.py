"""Logical path identity for trusted imports. These records do not publish files."""

from collections.abc import Callable
from typing import Literal, get_args

from app.db.models import Membership, Source, SourcePath, SourcePolicy, SourceReader
from app.domain.access import memberships
from app.domain.repository_access import verified
from app.knowledge.paths import paths
from sqlalchemy import select
from sqlalchemy.orm import Session


def register_path(s: Session, pid: int, sid: int, path: str) -> int:
    source = s.scalar(
        select(Source.id).filter_by(project_id=pid, id=sid, enabled=True).with_for_update()
    )
    if source is None:
        raise LookupError("source")
    row = SourcePath(source_id=source, path=paths([path])[0])
    s.add(row)
    s.flush()
    return row.id


def find_path(s: Session, pid: int, sid: int, path: str) -> int | None:
    return s.scalar(
        select(SourcePath.id)
        .join(Source)
        .where(
            Source.project_id == pid,
            Source.id == sid,
            Source.enabled,
            SourcePath.path == paths([path])[0],
        )
    )


def readable_sources(pid: int, uid: int):
    """Read the current account, project role, enabled flag and per-source grant together."""
    return (
        memberships(uid)
        .select_from(Membership)
        .join(Source, Source.project_id == Membership.project_id)
        .outerjoin(
            SourceReader,
            (SourceReader.source_id == Source.id) & (SourceReader.user_id == Membership.user_id),
        )
        .where(
            Source.project_id == pid,
            Source.enabled,
            (Membership.role == "owner") | SourceReader.user_id.is_not(None),
        )
        .with_only_columns(Source)
    )


def read_source(
    s: Session, pid: int, sid: int, uid: int, path_id: int, load: Callable[[int], bytes]
) -> bytes:
    """Gate access before a trusted loader touches bytes. Never accept a client filesystem path."""
    key = s.scalar(
        verified(s, pid, uid)
        .join(SourcePath, SourcePath.source_id == Source.id)
        .where(Source.id == sid, SourcePath.id == path_id)
        .with_only_columns(SourcePath.id)
        .with_for_update(read=True)
    )
    if key is None:
        raise LookupError("source")
    return load(key)


Category = Literal["paths_symbols", "documents", "code", "development"]
CATEGORIES = get_args(Category)


def can_send(s: Session, pid: int, sid: int, uid: int, version: int, category: str) -> bool:
    """Check only the newest policy, never filter old grants into the result."""
    if category not in CATEGORIES or type(version) is not int or version < 1:
        return False
    current = s.scalar(
        verified(s, pid, uid)
        .join(SourcePolicy, SourcePolicy.source_id == Source.id)
        .where(Source.id == sid)
        .order_by(SourcePolicy.version.desc())
        .limit(1)
        .with_only_columns(SourcePolicy)
        .with_for_update(read=True)
    )
    return current is not None and current.version == version and getattr(current, category)


async def hidden_answers(s, pid, uid):
    """Never replay answer content or draft events derived from a revoked source."""
    from app.db.models import Attempt, DevelopmentEvidence, Job, SourceEvidence

    allowed = (await s.run_sync(verified, pid, uid)).with_only_columns(Source.id)
    hidden = set()
    for model in (SourceEvidence, DevelopmentEvidence):
        hidden.update(
            await s.scalars(
                select(Job.id)
                .join(Attempt, Attempt.id == Job.attempt_id)
                .join(model, model.attempt_id == Attempt.id)
                .where(Job.project_id == pid, Job.user_id == uid, model.source_id.not_in(allowed))
            )
        )
    from app.db.models import Answer

    readable = set(await s.scalars(allowed))
    rows = await s.execute(
        select(Job.id, Answer.content)
        .join(Answer, Answer.job_id == Job.id)
        .where(Job.project_id == pid, Job.user_id == uid)
    )
    for jid, content in rows:
        if any(set(part.get("choice_sources", [])) - readable for part in content) or any(
            r["source_id"] is not None and r["source_id"] not in readable
            for part in content
            for r in part.get("originals", [])
        ):
            hidden.add(jid)
    return hidden
