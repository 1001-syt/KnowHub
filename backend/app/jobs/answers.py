from app.db.models import Answer, Job, Question
from app.jobs import events, tools
from app.jobs import lifecycle as jobs
from app.jobs.bridge import generate
from app.jobs.failures import Failure
from app.jobs.source_tools import LOCAL, SourceTools, local, permissions
from app.knowledge.citations import Registry
from app.knowledge.prompt import RULES, prepare
from app.knowledge.source_intent import MISSING_REASON, MISSING_STATUS, resolve, route
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import select

TIMEOUT = "模型响应超时，仅列出已读取的原文，结论尚未核实。"
INCOMPLETE = "已达本轮查阅限制，以下仅提供已取得的证据，其余部分尚未核实。"


class Paragraph(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    refs: list[str] = Field(max_length=12)


def publish(s, ctx, reg, raw, additions=(), *, choice_sources=None):
    job = tools.guard(s, ctx)
    if job.kind != "answer":
        raise jobs.Conflict
    rows = TypeAdapter(list[Paragraph]).validate_json(raw)
    rows.extend(Paragraph(**item) for item in additions)
    if not 1 <= len(rows) <= 32:
        raise ValueError
    for row in rows:
        if (
            not row.refs
            and row.text
            not in ("现有资料未说明", LOCAL, INCOMPLETE, TIMEOUT, MISSING_REASON, MISSING_STATUS)
            and not (len(rows) == 1 and row.text.startswith("请问") and row.text.endswith("？"))
        ):
            raise ValueError
    keys = {k for r in rows for k in r.refs}
    verified = {key: reg.verify(s, job, key) for key in keys}
    from app.knowledge.claims import separate

    content = [part for row in rows for part in separate(s, row.model_dump(), verified)]
    used = {k for part in content for k in part["refs"]}
    s.add_all(verified[k] for k in used)
    if choice_sources:
        content[0]["choice_sources"] = choice_sources
    s.add(Answer(job_id=job.id, content=content))
    jobs.complete(s, job.id, job.attempt_id, job.id)


def run(job, aid):
    from app.jobs.worker import PUBLISHED, sessions

    factory = sessions()
    ctx = tools.scope(job)
    reg = Registry(job)
    with factory.begin() as s:
        tools.guard(s, ctx)
        q = s.get(Question, job.id)
        from app.knowledge import inquiry

        draft = inquiry.prepare(s, job, q.text)
    if draft:
        with factory.begin() as s:
            inquiry.release(s, job, draft)
        return PUBLISHED
    with factory.begin() as s:
        tools.guard(s, ctx)
        from app.knowledge.timeline import answer

        progress = answer(s, job, q.text, reg)
        if progress is not None:
            publish(s, ctx, reg, "[]", progress)
            return PUBLISHED
        from app.knowledge.impact import answer as impact_answer

        impact = impact_answer(s, job, q.text, reg)
        if impact is not None:
            publish(s, ctx, reg, "[]", impact)
            return PUBLISHED
        from app.knowledge.stack_answer import answer as stack_answer

        stack = stack_answer(s, job, q.text, reg)
        if stack is not None:
            publish(s, ctx, reg, "[]", stack)
            return PUBLISHED
        from app.knowledge.rate_limit import ordinary
        from app.knowledge.source_intent import text_locations

        locations = ordinary(s, job, q.text, reg) or text_locations(s, job, q.text, reg)
        if locations:
            publish(s, ctx, reg, "[]", locations)
            return PUBLISHED
        policies = permissions(s, job)
        if policies is None:
            publish(s, ctx, reg, local(s, job, q.text, reg))
            return PUBLISHED
        previous = s.execute(
            select(Job.revision, Question.text)
            .join(Question)
            .where(Job.conversation_id == job.conversation_id, Job.state == "succeeded")
            .order_by(Job.created_at.desc(), Job.id.desc())
            .limit(2)
        ).all()
        events.append(s, job.id, aid, "status", "正在查找资料")
        from app.db.models import Revision

        has_snapshots = s.get(Revision, (job.project_id, job.revision)).snapshots
        data = prepare(s, job, q.text, [] if has_snapshots else list(reversed(previous)), reg.offer)
        additions = []
        focus = None
        if policies:
            focus = resolve(s, job, data, previous)
            if isinstance(focus, str):
                publish(
                    s,
                    ctx,
                    reg,
                    "[]",
                    [{"text": focus, "refs": []}],
                    choice_sources=data.get("choice_sources"),
                )
                return PUBLISHED
            implementation, additions = route(s, job, data, reg)
            if not implementation:
                publish(s, ctx, reg, "[]", additions)
                return PUBLISHED
    initial = reg.items.copy()
    previous_turn = None
    for part in ("main", "repair"):
        reg.items = initial.copy()
        source = SourceTools(reg, policies, focus) if policies else None
        if source:
            if previous_turn:
                source.remaining = previous_turn.remaining
                source.calls = previous_turn.calls
                source.deadline = previous_turn.deadline
            source.pending = len(data.get("checks", []))
        try:
            raw = generate(job, q.model_id, RULES, data, part, reg.offer, source=source)
        except Failure as exc:
            if not source or exc.code not in ("context", "timeout", "tool_limit"):
                raise
            with factory.begin() as s:
                publish(
                    s,
                    ctx,
                    reg,
                    "[]",
                    [
                        {
                            "text": TIMEOUT if exc.code == "timeout" else INCOMPLETE,
                            "refs": list(source.seen.values())[:12],
                        },
                        *additions,
                    ],
                )
            return PUBLISHED
        try:
            with factory.begin() as s:
                tools.guard(s, ctx)
                if source:
                    source.authorize(s, job)
                events.append(s, job.id, aid, "status", "正在核对引用")
                extra = list(additions)
                if source:
                    from app.knowledge.reading import supports, unresolved

                    paragraphs = TypeAdapter(list[Paragraph]).validate_json(raw)
                    for paragraph in paragraphs:
                        cited = [source.bodies[k] for k in paragraph.refs if k in source.bodies]
                        if cited and not supports(paragraph.text, cited):
                            paragraph.text = "现有资料未说明"
                            paragraph.refs = []
                    raw = TypeAdapter(list[Paragraph]).dump_json(paragraphs)
                    bodies = [
                        source.bodies[k] for r in paragraphs for k in r.refs if k in source.bodies
                    ]
                    if bodies and unresolved(data["question"], bodies):
                        extra.append({"text": INCOMPLETE, "refs": []})
                    # Never stream an unchecked source assertion; this transaction also verifies every ID.
                    for row in paragraphs:
                        events.append(s, job.id, aid, "delta", row.text)
                publish(s, ctx, reg, raw, extra)
            return PUBLISHED
        except ValueError:
            if source:
                previous_turn = source
            data["correction"] = "上次格式或引用无效，请重新回答，只用可见证据编号。"
    with factory.begin() as s:
        jobs.fail(s, job.id, aid, "invalid_citations")
    return PUBLISHED
