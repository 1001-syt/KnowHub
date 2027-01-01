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
    from app.knowledge.document_facts import conclusion, lines
    from app.knowledge.source_intent import MISSING_REASON, MISSING_STATUS, intents

    implement, why, when = intents(q)
    from app.knowledge.conflicts import answer as differences
    from app.knowledge.document_facts import configuration, environment

    results = []
    if configuration(q) or re.search("多少|数值|取值|分歧|超时", q):
        results = differences(s, pid, uid, items, topic, environment(q))
        if results:
            implement = bool(re.search("实现|怎么做|代码", q))

    def add(kind, refs, text):
        results.append({"kind": kind, "refs": refs, "text": text})

    if re.search("当前方案|现行方案|现在用什么方案|历史方案", q):
        past = "历史方案" in q
        for key, r in items.items():
            if (
                r["category"] != "document"
                or r["kind"] in ("decision", "development", "experience")
                or not (r["status"] in ("replaced", "retired") if past else kb.active(r))
            ):
                continue
            for n, line in lines(s, pid, r):
                if conclusion(topic, line):
                    add("plan", [kb.read(s, pid, items, {"key": key, "first": n, "last": n})], line)
                    break
        if not any(x["kind"] == "plan" for x in results):
            add("plan", [], "现有资料未说明")
        implement = bool(re.search("实现|怎么做|代码", q))
    if implement:
        from app.knowledge import rate_limit

        def read(hit, key, first, last):
            return kb.read(s, pid, items, {"key": key, "first": first, "last": last})

        refs = rate_limit.locations(s, pid, uid, items, topic, read, rate_limit.requested(q))
        refs = [r for r in refs if topic.casefold() in r["text"].casefold()]
        if refs and rate_limit.requested(q):
            results.extend(rate_limit.assess(refs))
        else:
            add("code", refs, "实现相关源码" if refs else "现有资料未说明")
    if why:
        matches = []
        for e in kb.entries(s, pid, "decision"):
            d = e.data
            if (
                e.subject in items
                and kb.active(items[e.subject])
                and items[e.subject]["current"]
                and items[e.subject].get("withdrawn", 0) < e.id
                and (not d.get("effective") or d["effective"] <= date.today().isoformat())
                and d["stage"] == "confirmed"
                and topic.casefold() in d["question"].casefold()
            ):
                matches.append(d)
        for d in matches:
            add(
                "decision",
                [kb.read(s, pid, items, r) for r in d.get("refs", [d["ref"]])],
                f"候选 {d.get('options') or '未知'}，决定 {d['choice']}，原因为{d['reason'] or '资料未说明'}，{d['date'] or '日期未知'}",
            )
        if not matches:
            add("decision", [], MISSING_REASON)
    if when:
        refs = []
        for entry in kb.entries(s, pid, "development"):
            item = items.get(entry.subject)
            d = entry.data
            if (
                not item
                or not item["current"]
                or not kb.active(item)
                or item.get("withdrawn", 0) > entry.id
                or topic.casefold() not in d["module"].casefold()
            ):
                continue
            if "上线" in q and not d.get("actual"):
                continue
            refs.append(kb.read(s, pid, items, d["ref"]))
        for key, r in items.items():
            if r["kind"] != "development" or not r["current"] or not kb.active(r):
                continue
            if r["category"] != "document":
                continue
            for n, line in lines(s, pid, r):
                if (
                    topic.casefold() in line.casefold()
                    and re.search(r"20\d\d[-年/.]\d{1,2}[-月/.]\d{1,2}", line)
                    and (
                        re.search("上线", line)
                        and not re.search("预计|计划|待上线|未上线|拟上线|取消|延期", line)
                        if "上线" in q
                        else re.search("上线|发布|完成|延期|计划|进行中|取消", line)
                    )
                ):
                    refs.append(kb.read(s, pid, items, {"key": key, "first": n, "last": n}))
        add("development", refs, "\n".join(r["text"] for r in refs) or MISSING_STATUS)
    return results
