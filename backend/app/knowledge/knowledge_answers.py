"""Extract only explicitly labelled fields from pinned, authorized text."""

import re
from datetime import date

from app.knowledge import catalog as kb
from fastapi import HTTPException


def fields(text):
    result = {}
    for line in text.splitlines():
        if m := re.fullmatch(r"\s*([^：:]{1,12})[：:]\s*(.+)", line):
            label, value = m.groups()
            if label in result:
                raise HTTPException(422)
            result[label] = value.strip()
    return result


def decide(s, pid, uid, items, ref, stage):
    source = kb.read(s, pid, items, ref)
    f = fields(source["text"])
    if stage == "confirmed" and (
        source["category"] != "document"
        or not all(f.get(k) for k in ("问题", "候选", "决定", "原因"))
        or re.search("拟议|推测|待讨论|待定|建议|未确认|[?？]", source["text"])
    ):
        raise HTTPException(422)
    try:
        when = date.fromisoformat(f["日期"]).isoformat() if "日期" in f else None
    except ValueError:
        raise HTTPException(422) from None
    return kb.describe(
        kb.record(
            s,
            pid,
            uid,
            "decision",
            ref["key"],
            stage=stage,
            ref=ref,
            question=f.get("问题"),
            options=f.get("候选"),
            choice=f.get("决定"),
            reason=f.get("原因"),
            date=when,
        )
    )


def answer(s, pid, uid, items, topic, q):
    from app.db.models import SourceBlock
    from app.knowledge.source_intent import MISSING_REASON, MISSING_STATUS, intents
    from app.knowledge.source_search import search
    from sqlalchemy import select

    implement, why, when = intents(q)
    results = []

    def add(kind, refs, text):
        results.append({"kind": kind, "refs": refs, "text": text})

    if re.search("当前方案|现行方案|历史方案", q):
        past = "历史方案" in q
        for key, r in items.items():
            if r["category"] != "document" or not (
                r["status"] in ("replaced", "retired") if past else kb.active(r)
            ):
                continue
            if "document_id" in r:
                blocks = s.scalars(select(SourceBlock).filter_by(version_id=r["version_id"]))
                lines = (
                    (b.line + i, line) for b in blocks for i, line in enumerate(b.body.splitlines())
                )
            else:
                from app.db.models import FileVersion
                from app.knowledge.source_versions import read_version

                lines = enumerate(
                    read_version(s.get(FileVersion, r["version_id"])).decode().splitlines(), 1
                )
            for n, line in lines:
                if topic.casefold() in line.casefold() or topic.casefold() in r["path"].casefold():
                    add("plan", [kb.read(s, pid, items, {"key": key, "first": n, "last": n})], line)
                    break
        if not results:
            add("plan", [], "现有资料未说明")
        implement = bool(re.search("实现|怎么做|代码", q))
    if implement:
        refs = []
        for h in search(s, pid, uid, topic)["hits"]:
            key = f"f{h['version_id']}"
            if items[key]["kind"] != "code" or items[key]["status"] and not kb.active(items[key]):
                continue
            ref = kb.read(
                s,
                pid,
                items,
                {"key": key, "first": h["first"], "last": min(h["last"], h["first"] + 11)},
            )
            if topic.casefold() in ref["text"].casefold():
                refs.append(ref)
        add("code", refs, "实现相关源码" if refs else "现有资料未说明")
    if why:
        matches = []
        for e in kb.entries(s, pid, "decision"):
            d = e.data
            if (
                e.subject in items
                and kb.active(items[e.subject])
                and d["stage"] == "confirmed"
                and topic.casefold() in d["question"].casefold()
            ):
                matches.append(d)
        for d in matches:
            add(
                "decision",
                [kb.read(s, pid, items, d["ref"])],
                f"{d['choice']}，原因为{d['reason']}，{d['date'] or '日期未知'}",
            )
        if not matches:
            add("decision", [], MISSING_REASON)
    if when:
        refs = []
        for key, r in items.items():
            if r["kind"] != "development" or not kb.active(r):
                continue
            if "document_id" in r:
                blocks = s.scalars(select(SourceBlock).filter_by(version_id=r["version_id"]))
                lines = (
                    (b.line + i, line) for b in blocks for i, line in enumerate(b.body.splitlines())
                )
            else:
                from app.db.models import FileVersion
                from app.knowledge.source_versions import read_version

                if r["category"] != "document":
                    continue
                lines = enumerate(
                    read_version(s.get(FileVersion, r["version_id"])).decode().splitlines(), 1
                )
            for n, line in lines:
                if (
                    topic.casefold() in line.casefold()
                    and re.search(r"20\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}", line)
                    and re.search("上线|发布|完成|延期|计划|进行中|取消", line)
                ):
                    refs.append(kb.read(s, pid, items, {"key": key, "first": n, "last": n}))
        add("development", refs, "\n".join(r["text"] for r in refs) or MISSING_STATUS)
    return results
