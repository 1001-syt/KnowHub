"""No derived text enters a model prompt or the public file index."""

from hashlib import sha256
from uuid import uuid4

from app.knowledge import catalog as kb
from app.knowledge.knowledge_answers import fields
from fastapi import HTTPException


def normalized(refs):
    return [
        {"key": k, "first": a, "last": b}
        for k, a, b in sorted({(r["key"], r["first"], r["last"]) for r in refs})
    ]


def identity(pid, evidence, refs):
    import json

    for labels in (("原始工单号", "工单号"), ("小节标识", "小节ID")):
        keys = set()
        for source in evidence:
            values = fields(source["text"])
            for label in labels:
                if value := values.get(label):
                    origin = (
                        ("source", source["source_id"])
                        if source["source_id"]
                        else ("document", source["document_id"])
                    )
                    scope = origin if labels[0] == "原始工单号" else (*origin, source["path"])
                    keys.add((scope, labels[0], value))
        if len(keys) > 1:
            raise HTTPException(422)
        if keys:
            key = keys.pop()
            break
    else:
        key = refs
    return sha256(json.dumps([pid, key], sort_keys=True).encode()).hexdigest()


def propose(s, pid, uid, items, refs):
    refs = normalized(refs)
    evidence = [kb.read(s, pid, items, p) for p in refs]
    if any(r["category"] != "document" for r in evidence):
        raise HTTPException(422)
    f = fields("\n".join(r["text"] for r in evidence))
    if f.get("类型") not in ("故障复盘", "已解决工单") or not f.get("现象"):
        raise HTTPException(422)
    subject = identity(pid, evidence, refs)
    existing = None
    for row in heads(s, pid).values():
        if (
            row.subject == subject
            or normalized(row.data.get("original_refs", row.data["refs"])) == refs
        ):
            existing = row
            break
    if existing:
        if not all(r["key"] in items for r in existing.data["refs"]):
            return {"state": "submitted"}
        if existing.actor_id != uid:
            from app.db.models import Membership

            if s.get(Membership, (pid, uid)).role != "owner":
                return {"state": "submitted"}
        return kb.describe(existing)
    return kb.describe(
        kb.record(
            s,
            pid,
            uid,
            "experience",
            subject,
            event_id=uuid4().hex,
            original_refs=refs,
            refs=refs,
            symptom=f["现象"],
            module=f.get("模块") or f.get("业务名称"),
            alias=f.get("别名") or f.get("模块别名") or f.get("操作说明"),
            operation=f.get("操作"),
            cause=f.get("根因") or f.get("原因"),
            sequence=f.get("经过") or f.get("事件经过"),
            fix=f.get("处理"),
            result=f.get("结果"),
            condition=f.get("条件"),
            state="pending",
        )
    )


def requested(q):
    import re

    return bool(
        re.search("故障|经验|复盘|工单|报错|排障|超时怎么|只查|只看", q)
        or (
            re.search("登录|上传|login|upload", q, re.IGNORECASE)
            and re.search("超时|失败", q)
            and not re.search("配置|数值|多少|上线|选型|方案|实现|代码|环境", q)
        )
    )


def matches(row, q):
    import re

    from app.knowledge.source_search import VOCAB, terms

    def operations(text):
        tokens = set(terms(text))
        return {
            op
            for op in ("登录", "上传", "导入", "检索", "取消", "删除", "发布", "替换", "更新")
            if op in text or tokens.intersection(VOCAB[op].split())
        }

    symptom = " ".join(row.get(k) or "" for k in ("module", "operation", "symptom")).casefold()
    query = q.casefold()
    text = " ".join([symptom, *(row[k] or "" for k in ("cause", "fix", "condition"))]).casefold()
    if focus := re.search(r"(?:只查|只看|仅查|只考虑)\s*([^，。？！?]+)", query):
        return focus[1].strip() in text and operations(query) <= operations(symptom)
    target = operations(query)
    if target:
        return target <= operations(symptom)
    if query in text:
        return True
    tokens = set(
        terms(
            re.sub(
                "故障|经验|工单|复盘|有什么|有没有|如何|处理|怎么|查询|排查|相关|问题|请问",
                " ",
                query,
            )
        )
    )
    specific = tokens - {"超时", "异常", "失败", "错误", "timeout", "报错"}
    return bool((specific or tokens).intersection(terms(symptom))) or not tokens


def listing(s, pid, items, review=False, q=""):
    rows = {
        e.data["event_id"]: e
        for e in kb.entries(s, pid, "experience")
        if review or e.data["state"] == "approved"
    }
    result = []
    for e in rows.values():
        if not all(r["key"] in items for r in e.data["refs"]):
            continue
        row = kb.describe(e)
        if stale(items, e.data) or e.data.get("identity_review"):
            if not review:
                continue
            row["needs_review"] = True
        if not q or matches(row, q):
            result.append(row)
    if len(result) > 1 and q:
        focused = [
            r
            for r in result
            if any(r[k] and r[k].casefold() in q.casefold() for k in ("cause", "condition", "fix"))
        ]
        return focused or result
    return result


def describe_case(row):
    return " · ".join(
        label + "：" + (row[k] or "未知")
        for label, k in (
            ("现象", "symptom"),
            ("原因", "cause"),
            ("处理", "fix"),
            ("条件", "condition"),
        )
    )


def clarify(rows):
    options = list(
        dict.fromkeys(r["cause"] or r["condition"] for r in rows if r["cause"] or r["condition"])
    )
    return "这次故障更符合哪种情况？" + (" / ".join(options[:4]) or "请补充发生条件或错误提示。")


def answers(s, pid, items, topic, q):
    rows = listing(s, pid, items, q=topic + " " + q)
    result = [
        {
            "kind": "experience",
            "event_id": r["event_id"],
            "text": describe_case(r),
            "refs": [kb.read(s, pid, items, p) for p in r["refs"]],
        }
        for r in rows
    ]
    if len(rows) > 1:
        result.insert(0, {"kind": "clarify", "text": clarify(rows), "refs": []})
    return result or [{"kind": "experience", "text": "未找到相关经验", "refs": []}]


def heads(s, pid):
    return {e.data["event_id"]: e for e in kb.entries(s, pid, "experience")}


def review(s, pid, uid, items, eid, action, changes):
    entry = next((e for e in heads(s, pid).values() if e.id == eid), None)
    if not entry or entry.data.get("candidate"):
        raise HTTPException(409)
    originals = [kb.read(s, pid, items, ref)["text"] for ref in entry.data["refs"]]
    if (
        action == "approved"
        and entry.data.get("cause")
        and not any(
            supported_cause(line, entry.data["cause"])
            for text in originals
            for line in text.splitlines()
        )
    ):
        raise HTTPException(422)
    if action == "approved" and (stale(items, entry.data) or entry.data.get("identity_review")):
        raise HTTPException(409)
    if action == "edit":
        if not changes:
            raise HTTPException(422)
        action = "pending"
    elif changes or entry.data["state"] != "pending":
        raise HTTPException(409)
    data = {**entry.data, **changes, "state": action, "previous": eid}
    if action == "pending":
        data.pop("identity_review", None)
    return kb.describe(kb.record(s, pid, uid, "experience", entry.subject, **data))


def stale(items, data):
    if data.get("candidate") and not all(
        kb.active(items[p["key"]]) and items[p["key"]].get("withdrawn", 0) < data["candidate"]
        for p in data["refs"]
    ):
        return True
    return any(
        not items[p["key"]]["current"]
        or (items[p["key"]]["status"] is not None and not kb.active(items[p["key"]]))
        for p in data["refs"]
    )


def detail(s, pid, items, eid, owner=False):
    for e in kb.entries(s, pid, "experience"):
        if e.id == eid and (owner or e.data["state"] == "approved"):
            evidence = [kb.read(s, pid, items, p) for p in e.data["refs"]]
            return dict(
                kb.describe(e),
                needs_review=bool(stale(items, e.data) or e.data.get("identity_review")),
                evidence=evidence,
            )
    raise HTTPException(404)


def supplement(s, pid, uid, items, event_id, refs):
    head = heads(s, pid).get(event_id)
    if not head or head.data.get("candidate"):
        raise HTTPException(404)
    base = head
    if head.data["state"] == "returned":
        approved = [
            r
            for r in kb.entries(s, pid, "experience")
            if r.data["event_id"] == event_id and r.data["state"] == "approved"
        ]
        if not approved:
            raise HTTPException(409)
        base = approved[-1]
    combined = normalized(base.data["refs"] + refs)
    if len(combined) > 8 or base.data.get("identity_review"):
        raise HTTPException(422)
    for ref in combined:
        if kb.read(s, pid, items, ref)["category"] != "document":
            raise HTTPException(422)
    if combined == normalized(base.data["refs"]):
        return kb.describe(base)
    data = dict(
        base.data,
        refs=combined,
        state="pending",
        previous=head.id,
        original_refs=base.data.get("original_refs", base.data["refs"]),
    )
    return kb.describe(kb.record(s, pid, uid, "experience", base.subject, **data))


def supported_cause(line, value):
    import re

    from app.knowledge.comparison import confirmed

    return bool(
        confirmed(value)
        and re.search(r"(?:根因|原因|查明|定位到|确认为)[是为：: ]*" + re.escape(value), line)
        and not re.search("未确认|疑似|可能|推测|排除|尚未", line)
    )
