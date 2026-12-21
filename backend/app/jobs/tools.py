"""Only authenticated Worker state determines the scope of a tool call."""

from app.db.models import Conversation, Membership
from app.domain.access import memberships
from app.domain.revisions import snapshot
from app.jobs import lifecycle as jobs
from app.knowledge.evidence import retrieve
from pydantic import BaseModel, ConfigDict, Field


def scope(job):
    return {
        "run_id": job.id,
        "attempt_id": job.attempt_id,
        "user_id": str(job.user_id),
        "project_id": str(job.project_id),
        "revision": str(job.revision),
    }


def guard(s, ctx):
    uid, pid = int(ctx["user_id"]), int(ctx["project_id"])
    from app.db.models import User

    s.get(User, uid, with_for_update={"read": True}, populate_existing=True)
    revision = snapshot(s, pid)
    access = memberships(uid).where(Membership.project_id == pid).with_for_update(read=True)
    if not revision or not s.scalar(access):
        raise jobs.Conflict
    job = jobs.current(s, ctx["run_id"], ctx["attempt_id"])
    if scope(job) != ctx or job.revision != revision:
        raise jobs.Conflict
    if job.kind == "answer":
        c = s.get(Conversation, job.conversation_id)
        if not c or (c.project_id, c.user_id, c.active_job_id) != (pid, uid, job.id):
            raise jobs.Conflict
    elif job.kind != "overview":
        raise jobs.Conflict
    return job


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1, max_length=256)


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version_id: int = Field(gt=0, le=2147483647)
    section: int = Field(ge=0, le=2147483647)
    position: int = Field(ge=0, le=2147483647)


def read(s, ctx, name, args):
    j = guard(s, ctx)
    if name == "search_project_documents":
        return retrieve(
            s, j.user_id, j.project_id, j.revision, Search.model_validate(args).query, 12000
        )
    if name == "read_document_sections":
        from app.db.models import Chunk, Document
        from app.knowledge.search import scoped
        from sqlalchemy import select

        a = Section.model_validate(args)
        fields = select(
            Document.path,
            Chunk.version_id,
            Chunk.position,
            Chunk.section,
            Chunk.sources,
            Chunk.body,
        )
        row = (
            s.execute(
                scoped(fields, j.user_id, j.project_id, j.revision).where(
                    Chunk.version_id == a.version_id,
                    Chunk.position == a.position,
                    Chunk.section == a.section,
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise ValueError("outside snapshot")
        return [dict(row)]
    raise ValueError("unknown tool")
