"""Project-local evidence only. Choices never update the catalogue."""

import re


def select_cases(rows, q, chosen=None):
    from app.knowledge import experience
    from app.knowledge.inquiry import focus

    def name(r):
        return r.get("operation") or r.get("module") or r["symptom"]

    topic = focus(q)["operation"] or focus(q)["topic"]
    symptom = next((w for w in ("超时", "失败", "报错") if w in q), None)
    pool = [r for r in rows if not symptom or symptom in r["symptom"]]
    exact = []
    for r in pool:
        labels = [r.get(k) or "" for k in ("module", "alias", "operation", "symptom")]
        if topic and any(topic.casefold() in v.casefold() for v in labels):
            exact.append(r)
    if not exact and not focus(q)["operation"]:
        exact = [
            r
            for r in pool
            if experience.matches(dict.fromkeys(("cause", "condition", "fix")) | r, q)
        ]
    options = list(dict.fromkeys(name(r) for r in (exact or pool)))
    if len(options) > 1 and (not exact or not topic or topic == symptom):
        if chosen in options:
            return [r for r in (exact or pool) if name(r) == chosen], []
        return [], options
    if re.search("只查|只看|仅查|只考虑", q):
        exact = [
            r
            for r in exact
            if experience.matches(dict.fromkeys(("cause", "condition", "fix")) | r, q)
        ]
    return exact, []


def matrix(checks, refs, kind):
    cells = []
    for check in checks:
        if check["kind"] not in ((kind, "conflict") if kind == "configuration" else (kind,)):
            continue
        if not check["refs"]:
            continue
        dates = [
            (refs[i].get("effective") or "未知") + " 至 " + (refs[i].get("expires") or "未注明")
            for i in check["refs"]
        ]
        cells.append(
            {"text": check["text"] + " · 有效期 " + "、".join(dates), "refs": check["refs"]}
        )
    missing = (
        "生效文档未说明配置值，实际运行值未核实"
        if kind == "configuration"
        else "候选、决定或理由缺少已确认依据"
    )
    return {
        kind: {
            "text": "\n".join(c["text"] for c in cells) or missing,
            "refs": [i for c in cells for i in c["refs"]],
            "cells": cells,
        }
    }


def confirmed(value):
    return (
        value
        if value
        and not re.search(
            "疑似|可能|推测|未确认|未核实|未知|待查|待定|排除|并非|[?？]|后.*(?:恢复|异常|超时|出现|失败)",
            value,
        )
        else None
    )


def incident(row):
    cause = confirmed(row.get("cause"))
    row = dict(
        row, cause=cause, sequence=row.get("sequence") or (None if cause else row.get("cause"))
    )
    return " · ".join(
        label + "：" + (row.get(key) or "未知")
        for key, label in (
            ("symptom", "现象"),
            ("cause", "根因"),
            ("sequence", "经过"),
            ("fix", "处置"),
            ("result", "结果"),
            ("condition", "适用条件"),
        )
    )


def assess(case, records):
    from app.knowledge.document_facts import environment

    requirements = []
    for part in re.split(r"并且|且|以及|和|[，,、；;。]", case.get("condition") or ""):
        part = part.strip()
        if part and part not in requirements:
            requirements.append(part)
    cause = confirmed(case.get("cause"))
    if cause and cause not in requirements:
        requirements.append(cause)

    def grade(req, record):
        text = record["text"]
        state = "资料不足"
        version = r"(?:版本\s*v?|v)(\d+(?:\.\d+)*)"
        if re.search(r"(?:未见|未发生|没有|非|排除|不是)\s*" + re.escape(req), text):
            state = "不符合"
        elif re.fullmatch("(生产|测试|预发)(环境)?", req) and environment(text):
            state = "符合" if environment(req) == environment(text) else "不符合"
        elif (a := re.fullmatch(version, req)) and (b := re.search(version, text)):
            state = "符合" if a[1] == b[1] else "不符合"
        elif (
            req in text
            and confirmed(text)
            and not re.search("未发现|未曾|不涉及|不存在|无此", text)
        ):
            state = "符合"
        return {
            "requirement": req,
            "state": state,
            "source": case["refs"],
            "target": record["refs"],
        }

    if not requirements:
        return []
    rows = [[grade(req, r) for req in requirements] for r in records or [{"text": "", "refs": []}]]
    # Never assemble a positive match by joining unrelated incidents.
    return max(
        rows,
        key=lambda row: (
            all(x["state"] == "符合" for x in row),
            sum(x["state"] != "资料不足" for x in row),
        ),
    )


def running(s, pid, items, question, refs, clue):
    from app.knowledge import catalog, document_facts, inquiry

    op = inquiry.focus(question)["operation"] or inquiry.focus(question)["topic"]
    records = []
    for item in items.values():
        if item["category"] != "document" or not item["current"] or not catalog.active(item):
            continue
        for n, line in document_facts.lines(s, pid, item):
            if any(w in question and w not in line for w in ("超时", "失败", "报错")):
                continue
            if not narrow([{"text": line}], clue):
                continue
            if op and op in line and re.match(r"^(?:运行记录|监控记录|运行日志)[：:]", line):
                ref = catalog.read(s, pid, items, {"key": item["key"], "first": n, "last": n})
                ref.pop("uploaded_at", None)
                refs.append(ref)
                records.append({"text": line, "refs": [len(refs) - 1]})
    return records


def recommend(case):
    checks = case["checks"]
    for state, label in (("不符合", "不适用，条件冲突"), ("资料不足", "请补充目标项目的运行依据")):
        missing = [x["requirement"] for x in checks if x["state"] == state]
        if missing:
            return label + "：" + "、".join(missing)
    if not checks or not confirmed(case.get("condition")) or not confirmed(case.get("cause")):
        return "请补充明确的适用条件"
    result = confirmed(case.get("result"))
    if (
        not case.get("fix")
        or not result
        or re.search("未|无效|失败|仍|没有|不|再次|复发", result)
        or not re.search("恢复|解决|成功|消失|有效|正常", result)
    ):
        return "缺少明确有效的处置结果"
    return "候选做法：" + case["fix"] + "。请先在隔离环境验证。"


def suggestions(groups, target):
    if not target:
        return ""
    if any(g.get("choices") for g in groups):
        return "请先确认要比较的对象"
    return "\n".join(
        f"{g['name']} · 事件 {n}　{recommend(case)}"
        for g in groups
        if g["project_id"] != target
        for n, case in enumerate(g.get("incidents", []), 1)
    )


def narrow(rows, clue):
    from app.knowledge.document_facts import environment

    if not clue:
        return rows
    labels = re.findall(r"高峰|低峰|登录|上传|20\d\d(?:-\d\d){0,2}", clue)
    if env := environment(clue):
        labels.append(env)
    if m := re.search(r"模块[：:为 ]+([\w.-]+)", clue):
        labels.append(m[1])
    keys = ("module", "operation", "symptom", "condition", "sequence", "text", "alias", "date")
    return [r for r in rows if all(w in " ".join(r.get(k) or "" for k in keys) for w in labels)]


def validity(s, pid, refs):
    from app.knowledge import catalog

    for entry in catalog.entries(s, pid, "fact"):
        data = entry.data
        for ref in refs:
            if all(ref.get(k) == v for k, v in data["ref"].items()):
                ref["effective"] = data["start"] or ref.get("effective")
                ref["expires"] = data["end"]
