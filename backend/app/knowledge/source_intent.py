"""Separate implementation evidence from written reasons and dated status."""

import re

from app.knowledge.source_search import search

MISSING_REASON = "决策依据未说明"
MISSING_STATUS = "进度缺少日期和状态"


def intents(q):
    needs_reason = re.search(r"为何|为什么|动机|原因|选型|why\b", q, re.IGNORECASE)
    needs_status = re.search(r"何时|什么时候|进度|进展|上线|when\b", q, re.IGNORECASE)
    implementation = not (needs_reason or needs_status) or re.search(
        r"实现|怎么做|如何做|返回|怎么调用|怎么运行|如何调用|代码在哪", q
    )
    return bool(implementation), bool(needs_reason), bool(needs_status)


def route(s, job, data, reg):
    q = data["question"]
    implementation, needs_reason, needs_status = intents(q)
    items = []
    if needs_reason or needs_status:
        notes = [(r["body"], r["id"]) for r in data["evidence"]]
        for hit in search(s, job.project_id, job.user_id, q[:256], documents_only=True)["hits"]:
            try:
                row = reg.offer_source(
                    s,
                    hit["snapshot_id"],
                    hit["version_id"],
                    hit["first"],
                    min(hit["last"], hit["first"] + 59),
                )
                notes.append((row["text"], row["id"]))
            except ValueError:
                continue
        for needed, missing, pattern in [
            (needs_reason, MISSING_REASON, r"因为|原因|理由|为了|由于|动机|because"),
            (
                needs_status,
                MISSING_STATUS,
                r"^(?=.*(?:20\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}))(?=.*(?:上线|发布|完成|延期|计划|进行中|取消))",
            ),
        ]:
            if not needed:
                continue
            found = [
                {"text": line[:600], "refs": [key]}
                for body, key in notes
                for line in body.splitlines()
                if (not data.get("topic") or data["topic"].casefold() in line.casefold())
                and re.search(pattern, line[:600], re.IGNORECASE)
                and "？" not in line
                and "?" not in line
            ]
            items.extend(found[:3] or [{"text": missing, "refs": []}])
    data["task"] = (
        "只回答实现部分，先查源码。动机与进度由服务端另行核对，不在此回答。"
        if items
        else "实现问题优先查源码，读取具体行段并引用。"
    )
    from app.knowledge.reading import parts

    if tasks := parts(q):
        data["checks"] = tasks
        data["task"] += (
            "按 checks 分别查询，给每个模块预留一次调用和正文空间，逐项引用。缺证时仅说明未核实。"
        )
    return bool(implementation), items


def resolve(s, job, data, previous):
    """Use prior identifiers only for lookup, never as evidence or model history."""
    from app.db.models import Job, SourceEvidence
    from app.knowledge.source_query import definitions
    from sqlalchemy import select

    q = data["question"]

    def query(name):
        return definitions(s, job.project_id, job.user_id, name)

    words = re.findall(r"[a-zA-Z_$][a-zA-Z_$0-9]*", q)[:8]
    hits = next((rows for name in words if (rows := query(name))), [])
    if not hits and re.search("模块|目录|文件|那个|这个|返回|现在|它|再看|更新后|呢|路径", q):
        prior = s.scalar(
            select(SourceEvidence)
            .join(Job, Job.attempt_id == SourceEvidence.attempt_id)
            .where(
                Job.conversation_id == job.conversation_id,
                Job.state == "succeeded",
                SourceEvidence.symbol.is_not(None),
            )
            .order_by(Job.created_at.desc(), Job.id.desc())
            .limit(1)
        )
        if prior and "模块" not in q:
            hits = [
                h
                for h in query(prior.symbol)
                if h["path"] == prior.path and h["source_id"] == prior.source_id
            ]
            if not hits:
                return "现有资料未说明"
        else:
            for _, text in previous:
                for name in re.findall(r"[a-zA-Z_$][a-zA-Z_$0-9]*", text)[:8]:
                    hits = query(name)
                    if hits:
                        break
                if hits:
                    break
    if len(hits) > 1:

        def named(value):
            return bool(
                value and re.search(r"(?<![\w$])" + re.escape(value) + r"(?![\w$])", q, re.ASCII)
            )

        chosen = [
            h
            for h in hits
            if h["path"] in q
            or named(h["name"])
            or named(h["owner"])
            or any(named(part) for part in h["path"].split("/")[:-1])
        ]
        if len(chosen) != 1:
            data["choice_sources"] = sorted({h["source_id"] for h in hits})
            options = "、".join(
                f"{h['name']}/{h['path']} ({h['owner'] or h['first']})" for h in hits[:8]
            )
            return f"请问要查看哪个同名定义（{options}）？"
        hits = chosen
    if hits:
        hit = hits[0]
        data.update(topic=hit["symbol"], module=hit["path"])
        return hit


def text_locations(s, job, q, reg):
    """Make lexical matches explicit even when external inference is disabled."""
    if not re.search(
        r"调用链|调用方|谁调用|定义|归属|唯一实现|在哪实现|调用路径|callers?|call chain|definition",
        q,
        re.IGNORECASE,
    ):
        return
    from app.db.models import FileVersion
    from app.knowledge.relation_query import query
    from app.knowledge.source_query import definitions
    from app.knowledge.source_text import SourceText
    from app.knowledge.source_versions import read_version

    for name in re.findall(r"[a-zA-Z_$][a-zA-Z_$0-9]*", q)[:8]:
        pid, uid = job.project_id, job.user_id
        refs = []
        for hit in search(s, pid, uid, name)["hits"]:
            if hit["kind"] != "text":
                continue
            source = SourceText(read_version(s.get(FileVersion, hit["version_id"])))
            for n in range(hit["first"], hit["last"] + 1):
                if name.casefold() in source.lines(n, n).casefold():
                    refs.append(
                        reg.offer_source(s, hit["snapshot_id"], hit["version_id"], n, n)["id"]
                    )
                    if len(refs) == 12:
                        break
            if len(refs) == 12:
                break
        if not refs:
            continue
        result = [
            {
                "text": "以下仅为文本命中，可能包括注释或字符串，无法据此确认唯一实现或调用方。",
                "refs": refs,
            }
        ]
        for label, hits in [
            ("静态解析定位到的定义", definitions(s, pid, uid, name)),
            ("静态分析记录的调用位置", query(s, pid, uid, "call", name)),
        ]:
            keys = []
            for h in hits[:12]:
                try:
                    keys.append(
                        reg.offer_source(
                            s, h["snapshot_id"], h["version_id"], h["first"], h["first"]
                        )["id"]
                    )
                except ValueError:
                    continue
            if keys:
                result.append({"text": label + "。", "refs": keys})
        return result
