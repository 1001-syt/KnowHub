"""Project-scoped business questions in the ordinary, private answer lifecycle."""

import re

from app.db.models import Answer, Job
from app.jobs import lifecycle, tools
from app.knowledge import catalog, experience, knowledge_answers
from app.knowledge.document_facts import environment, settings
from sqlalchemy import select


def focus(q, previous=None):
    previous = previous or {}
    env = environment(q)
    dates = re.findall(r"20\d\d(?:[-年/]\d{1,2}(?:[-月/]\d{1,2}日?)?)?", q)
    follow = bool(re.search("呢|现在用什么|为什么|为何|它|该模块|这个|那[么个]|何时|哪天", q))
    name = re.search(r"\b[a-zA-Z_][\w.-]*", q, re.ASCII)
    op = next((v for v in ("登录", "上传", "导入", "检索", "删除", "更新") if v in q), None)
    prefix = re.sub(
        r"请问|请查|比较|对比|环境|生产|测试|预发|当前|现行|现在|历史|最近|最新|这个|那个|它|该模块|的|20\d\d[-年/月日\d]*",
        "",
        q,
    )
    prefix = re.split(
        "如何|用什么|方案|为什么|为何|选型|何时|什么时候|哪天|上线|发布|进度|进展|超时|故障|经验|决策|配置|呢|已完成",
        prefix,
    )[0].strip(" ，、。？?")
    topic = (
        name[0]
        if name and name[0].lower() not in ("production", "prod", "test", "staging")
        else op or prefix
    )
    if op and "超时" in q and not re.search("经验|故障|排障|怎么", q):
        topic = op + "超时"
    if follow and not topic:
        topic = previous.get("topic", "")
        op = previous.get("operation")
        env = env or previous.get("environment")
        dates = dates or previous.get("dates", [])
    return {"topic": topic[:120], "operation": op, "environment": env, "dates": dates[:2]}


def prior(s, job):
    last = s.scalar(
        select(Answer)
        .join(Job, Job.id == Answer.job_id)
        .where(
            Job.project_id == job.project_id,
            Job.user_id == job.user_id,
            Job.conversation_id == job.conversation_id,
            Job.state == "succeeded",
        )
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(1)
    )
    return last.content[-1].get("focus") if last and last.content else None


PATTERNS = {
    "experience": "故障|经验|复盘|报错|排障|工单|超时怎么",
    "plan": "方案|现在用什么|采用什么",
    "decision": "为什么|为何|选型|决策|原因",
    "development": "上线|进度|进展|何时发布|已完成|什么时候发布",
    "configuration": "配置|超时|参数|环境呢|数值|取值",
    "code": "实现|源码|代码",
}


def split(question, previous=None):
    result = []
    seen = set()
    context = previous or focus("")
    for clause in re.split(r"[，,、；;。？?\n]+", question):
        clause = clause.strip()
        if not clause:
            continue
        here = focus(clause, context)
        if not here["topic"] and result:
            here = dict(context, environment=here["environment"] or context["environment"])
        matches = {k: m.start() for k, p in PATTERNS.items() if (m := re.search(p, clause))}
        if "experience" in matches:
            matches.pop("configuration", None)
            matches.pop("decision", None)
        if "plan" in matches and "配置" not in clause:
            matches.pop("configuration", None)
        for kind in sorted(matches, key=matches.get):
            fact = kind
            if kind == "development" and "上线" in clause:
                fact = "launch"
            if kind == "plan" and "历史" in clause:
                fact = "past"
            key = (fact, here["topic"], here["environment"], tuple(here["dates"]))
            if key not in seen:
                result.append({"question": clause, "focus": here, "kind": kind, "fact": fact})
                seen.add(key)
        if matches or here["topic"]:
            context = here
    return result


# The same allowlist applies to first reads and follow-up reads.
SOURCES = {
    "code": ["source_definition", "source_text"],
    "plan": ["active_document"],
    "past": ["retired_document"],
    "decision": ["confirmed_decision"],
    "development": ["dated_status"],
    "launch": ["dated_status"],
    "experience": ["approved_experience"],
    "configuration": ["active_setting", "registered_conflict"],
}


def check(s, pid, uid, items, part):
    kind = part["kind"]
    context = part["focus"]
    topic = context["topic"]
    question = part["question"]
    part["allowed"] = SOURCES[part["fact"]]
    if not topic and "环境" in question:
        return [{"text": "请问要查询哪个模块或配置？", "kind": "clarify", "refs": []}]
    if kind == "configuration":
        from app.knowledge.conflicts import answer as conflicts

        differences = conflicts(s, pid, uid, items, topic, context["environment"])
        if differences:
            return differences
        rows = [
            {"kind": "configuration", "text": text + "，实际运行值未核实", "refs": [ref]}
            for text, ref in settings(s, pid, items, (context["environment"] or "") + " " + topic)
        ]
        return rows or [{"kind": "configuration", "text": "生效文档未说明配置值", "refs": []}]
    if kind == "experience":
        return experience.answers(s, pid, items, topic, question)
    canonical = {
        "plan": "当前方案",
        "past": "历史方案",
        "decision": "选型",
        "launch": "何时上线",
        "development": "进度",
        "code": "实现限流" if "限流" in question else "实现",
    }
    rows = knowledge_answers.answer(s, pid, uid, items, topic, canonical[part["fact"]])
    if kind == "development":
        dates = context["dates"]
        result = []
        for row in rows:
            for ref in row["refs"]:
                if dates:

                    def normalized(value):
                        return tuple(map(int, re.findall(r"\d+", value)))

                    found = re.search(r"20\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}", ref["text"])
                    if not found:
                        continue
                    actual = normalized(found[0])
                    first, last = normalized(dates[0]), normalized(dates[-1])
                    if actual[: len(first)] < first or actual[: len(last)] > last:
                        continue
                result.append(dict(row, text=ref["text"].strip(), refs=[ref]))
        return result or [{"kind": kind, "text": "进度缺少日期和状态", "refs": []}]
    return rows


def describe(pid, row):
    kind = row["kind"]
    status = "verified" if row["refs"] else "missing"
    if kind == "location":
        status = "unverified"
    if kind == "conflict":
        status = "conflict" if "存在分歧" in row["text"] else "resolved"
    evidence = []
    for ref in row["refs"]:
        date = ref.get("effective")
        if kind in ("development", "decision"):
            match = re.search(r"20\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}", ref["text"])
            date = match[0] if match else None
        evidence.append(
            {
                "project_id": pid,
                "type": kind,
                "version": ref["key"],
                "first": ref["first"],
                "last": ref["last"],
                "date": date,
            }
        )
    from app.knowledge.feedback import failure

    result = dict(row, project_id=pid, verification=status, evidence=evidence)
    if cause := failure(result):
        result["failure"] = cause
    return result


def query(s, pid, uid, items, topic, q):
    parts = split(q)
    if experience.requested(q) and not re.search("方案|选型|上线|配置|环境|数值|多少", q):
        parts = [{"kind": "experience", "fact": "experience", "question": q, "focus": focus(q)}]
    if not parts:
        parts = [{"kind": "code", "fact": "code", "question": q, "focus": focus(q)}]
    for part in parts:
        part["focus"]["topic"] = topic
    return [
        describe(pid, check_row) for part in parts for check_row in check(s, pid, uid, items, part)
    ]


def investigate(s, pid, uid, items, parts, guard=None):
    from app.knowledge import windows

    guard = guard or (lambda: None)
    code = windows.read(s, pid, uid, items, parts, guard) if len(parts) > 1 else {}
    for i, part in enumerate(parts):
        guard()
        part["allowed"] = SOURCES[part["fact"]]
        rows = [code[i]] if i in code else check(s, pid, uid, items, part)
        part["read"] = [
            {k: r[k] for k in ("key", "first", "last")} for row in rows for r in row["refs"]
        ]
        for row in rows:
            yield dict(describe(pid, row), focus=part["focus"])


def stamp(s, pid, items):
    """Version the visible catalogue and append-only business events, excluding query history."""
    import hashlib
    import json
    from datetime import date

    from app.db.models import KnowledgeEntry

    versions = {k: [r["status"], r["effective"], r["current"], r["kind"]] for k, r in items.items()}
    events = {}
    for e in s.scalars(
        select(KnowledgeEntry)
        .where(
            KnowledgeEntry.project_id == pid,
            KnowledgeEntry.action.in_(
                [
                    "status",
                    "replace",
                    "experience",
                    "resolution",
                    "fact",
                    "decision",
                    "development",
                    "classify",
                ]
            ),
        )
        .order_by(KnowledgeEntry.id)
    ):
        if e.action == "experience":
            if e.data["state"] != "approved" or not all(p["key"] in items for p in e.data["refs"]):
                continue
        elif e.action != "resolution" and e.subject not in items:
            continue
        events[e.action] = e.id
    encoded = json.dumps([date.today().isoformat(), versions, events], sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def prepare(s, job, question):
    tools.guard(s, tools.scope(job))
    parts = split(question, prior(s, job))
    if not parts or len(parts) == 1 and parts[0]["kind"] == "code":
        return False
    pid, uid = job.project_id, job.user_id
    items = catalog.catalog(s, pid, uid)
    kinds = [part["kind"] for part in parts]
    if (
        not any(r["status"] for r in items.values())
        and not {"plan", "experience"}.intersection(kinds)
        and kinds.count("code") < 2
    ):
        return False
    content = []
    for row in investigate(s, pid, uid, items, parts, lambda: tools.guard(s, tools.scope(job))):
        originals = [{k: v for k, v in ref.items() if k != "uploaded_at"} for ref in row["refs"]]
        content.append(
            {
                "text": row["text"],
                "refs": [],
                "kind": row["kind"],
                "originals": originals,
                "focus": row["focus"],
                "evidence": row["evidence"],
                "verification": row["verification"],
                "failure": row.get("failure"),
                "project_id": pid,
            }
        )
    if content:
        content[0]["checks"] = parts
        content[0]["business_version"] = stamp(s, pid, items)
    return content


def release(s, job, content):
    tools.guard(s, tools.scope(job))
    items = catalog.catalog(s, job.project_id, job.user_id)
    if stamp(s, job.project_id, items) != content[0]["business_version"]:
        lifecycle.cancel(s, job.id, "knowledge_changed")
        return
    for row in content:
        if row["project_id"] != job.project_id or len(row["evidence"]) != len(row["originals"]):
            raise ValueError("unbound claim")
        for ref, meta in zip(row["originals"], row["evidence"], strict=True):
            span = {"key": meta["version"], "first": meta["first"], "last": meta["last"]}
            original = catalog.read(s, job.project_id, items, span)
            if any(
                original.get(k) != ref.get(k)
                for k in (
                    "project_id",
                    "key",
                    "source_id",
                    "document_id",
                    "version_id",
                    "snapshot_id",
                    "path",
                    "first",
                    "last",
                    "text",
                )
            ):
                raise ValueError("evidence mismatch")
    s.add(Answer(job_id=job.id, content=content))
    lifecycle.complete(s, job.id, job.attempt_id, job.id)
