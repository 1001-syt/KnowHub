from app.db.models import DocumentVersion, Guide, RevisionEntry
from app.jobs import lifecycle, tools
from app.jobs.answers import Paragraph
from pydantic import TypeAdapter
from sqlalchemy import func, select

SECTIONS = ("背景", "目标", "进展", "决策", "阅读顺序", "缺口与冲突")
VERSION = "guide-v1"


def validate(raw):
    data = TypeAdapter(dict[str, list[Paragraph]]).validate_json(raw)
    if set(data) != set(SECTIONS):
        raise ValueError("sections")
    for rows in data.values():
        if not 1 <= len(rows) <= 10:
            raise ValueError("length")
        for r in rows:
            if not r.refs and r.text not in ("现有资料未说明", "现有资料未说明业务日期"):
                raise ValueError("unsupported")
    return data


def save(s, ctx, reg, mid, raw):
    j = tools.guard(s, ctx)
    if j.kind != "overview":
        raise lifecycle.Conflict
    uploaded, published = s.execute(
        select(func.max(DocumentVersion.uploaded_at), func.max(DocumentVersion.published_at))
        .join(RevisionEntry, RevisionEntry.version_id == DocumentVersion.id)
        .where(RevisionEntry.project_id == j.project_id, RevisionEntry.number == j.revision)
    ).one()
    if not uploaded:
        raise ValueError("empty")
    data = validate(raw)
    keys = {k for rows in data.values() for r in rows for k in r.refs}
    refs = [reg.verify(s, j, k) for k in keys]
    s.add_all(refs)
    s.add(
        Guide(
            job_id=j.id,
            project_id=j.project_id,
            revision=j.revision,
            model_id=mid,
            prompt=VERSION,
            generated_at=lifecycle.now(s),
            uploaded_at=uploaded,
            published_at=published,
            content={name: [r.model_dump() for r in data[name]] for name in SECTIONS},
        )
    )
    lifecycle.complete(s, j.id, j.attempt_id, j.id)
