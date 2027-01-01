"""Append-only candidate decisions under the owning project's write lock."""

from app.knowledge import catalog as kb
from fastapi import HTTPException

FIELDS = {
    "experience": [
        "symptom",
        "cause",
        "fix",
        "result",
        "condition",
        "sequence",
        "module",
        "operation",
        "alias",
    ],
    "decision": [
        "question",
        "options",
        "choice",
        "rejected",
        "discussion",
        "reason",
        "date",
        "effective",
    ],
    "development": ["module", "status", "planned", "actual"],
    "note": [],
}


def listing(s, pid, items):
    from collections import defaultdict
    from difflib import unified_diff

    rows = []
    heads = list(kb.latest(s, pid, "candidate").values())
    prior = defaultdict(list)
    replaced = {edge["old"]: edge["new"] for edge in kb.edges(s, pid, items)}

    def identity(item):
        if "document_id" in item:
            return ("d", item["document_id"])
        return ("f", item["source_id"], item["path"])

    for e in heads:
        ref = e.data["ref"]
        item = items.get(ref["key"])
        if (
            item
            and e.data["state"] == "approved"
            and (not item["current"] or item["key"] in replaced)
        ):
            dest = items.get(replaced.get(item["key"]), item)
            prior[identity(dest)].append(e)
    matched = set()
    for e in heads:
        data = e.data
        ref = data["ref"]
        if ref["key"] not in items or not items[ref["key"]]["current"]:
            continue
        try:
            original = kb.read(s, pid, items, ref)
            extra = [
                kb.read(s, pid, items, p)
                for p in data["proof"].values()
                if not ref["first"] <= p["first"] <= ref["last"]
            ]
        except HTTPException:
            continue
        current = items[ref["key"]]
        row = dict(kb.describe(e), original=original, extra=extra, fields=FIELDS[data["kind"]])
        if ref["key"] in replaced:
            continue
        if data["state"] == "approved" and current.get("withdrawn", 0) > e.id:
            row.update(state="recheck", diff="依据已废弃，重新生效后需再次批准。")
        for previous in reversed(prior[identity(current)]):
            if previous.data["kind"] != data["kind"]:
                continue
            before = kb.read(s, pid, items, previous.data["ref"])
            title = before["text"].splitlines()[0]
            if title.startswith(("#", "工单")):
                if title != original["text"].splitlines()[0]:
                    continue
            elif before["first"] != original["first"]:
                continue
            matched.update(
                p.id
                for p in prior[identity(current)]
                if p.data["kind"] == data["kind"] and p.data["ref"]["first"] == before["first"]
            )
            matched.add(previous.id)
            delta = unified_diff(
                before["text"].splitlines(),
                original["text"].splitlines(),
                fromfile=before["key"],
                tofile=current["key"],
                lineterm="",
            )
            row["diff"] = "\n".join(delta) or "版本已变化，本段文字未变。"
            if data["state"] == "pending":
                row["state"] = "recheck"
            break
        rows.append(row)
    for group in prior.values():
        for previous in group:
            if previous.id in matched:
                continue
            ref = previous.data["ref"]
            rows.append(
                dict(
                    kb.describe(previous),
                    state="recheck",
                    original=kb.read(s, pid, items, ref),
                    extra=[],
                    fields=[],
                    blocked=True,
                    diff="旧依据已失效，尚未定位新版对应段落，请核对新版。",
                )
            )
    return rows


def save(s, pid, uid, items, eid, body):
    entry = next((e for e in kb.latest(s, pid, "candidate").values() if e.id == eid), None)
    if not entry:
        raise HTTPException(409)
    old = entry.data
    ref = old["ref"]
    item = kb.require(items, ref["key"])
    if not item["current"] or (old["state"] == "approved" and item.get("withdrawn", 0) < eid):
        raise HTTPException(409)
    kb.read(s, pid, items, ref)
    kind = old["kind"]
    values = body["values"]
    action = body["action"]
    proof = {}
    if values.keys() - set(FIELDS[kind]):
        raise HTTPException(422)
    for key, value in values.items():
        n = body["lines"].get(key)
        if not n or not value.strip() or len(value) > 512:
            raise HTTPException(422)
        span = {"key": ref["key"], "first": n, "last": n}
        if not ref["first"] <= n <= ref["last"] and old["proof"].get(key) != span:
            raise HTTPException(422)
        source = kb.read(s, pid, items, span)["text"]
        if key == "actual" and action == "approved":
            import re

            if not re.search("已上线|已发布|实际发布", source) or re.search(
                "计划|预计|取消|延期|未上线|提交时间|工单关闭", source
            ):
                raise HTTPException(422)
        if key == "effective" and action == "approved" and "生效" not in source:
            raise HTTPException(422)
        if key == "cause" and action == "approved":
            from app.knowledge.experience import supported_cause

            if not supported_cause(source, value):
                raise HTTPException(422)
        if value not in source:
            raise HTTPException(422)
        proof[key] = span
    if action == "approved":
        if kind == "decision" and values.get("choice"):
            import re

            line = kb.read(s, pid, items, proof["choice"])["text"]
            if not re.search(
                r"(?:决定|采纳|通过了|选用|采用)[：: ]*(?:采用|选用)?"
                + re.escape(values["choice"]),
                line,
            ) or re.search("未决定|待讨论|延期讨论|不采纳", line):
                raise HTTPException(422)
        required = {
            "experience": ["symptom"],
            "decision": ["question"],
            "development": ["module", "status"],
        }
        if kind not in required or any(k not in values for k in required[kind]):
            raise HTTPException(422)
        if item["status"] in ("retired", "replaced"):
            raise HTTPException(409)
    changes = {
        k: [old["values"].get(k), values.get(k)]
        for k in old["values"].keys() | values.keys()
        if old["values"].get(k) != values.get(k)
    }
    data = dict(
        old,
        values=values,
        proof=proof,
        state=action,
        previous=eid,
        changes=changes,
        reason=body["reason"],
    )
    saved = kb.record(s, pid, uid, "candidate", entry.subject, **data)
    if action == "approved":
        publish(s, pid, uid, saved)
    return kb.describe(saved)


def publish(s, pid, uid, row):
    import re
    from datetime import date

    data = row.data
    values = data["values"]
    ref = data["ref"]
    key = ref["key"]
    for field in ("actual", "planned", "effective", "date"):
        if value := values.get(field):
            try:
                date.fromisoformat(value)
            except ValueError:
                raise HTTPException(422) from None
    refs = [ref]
    for p in data["proof"].values():
        if not ref["first"] <= p["first"] <= ref["last"] and p not in refs:
            refs.append(p)
    if data["kind"] == "experience":
        fields = dict.fromkeys(FIELDS["experience"]) | values
        kb.record(
            s,
            pid,
            uid,
            "experience",
            row.subject,
            event_id=row.subject,
            state="approved",
            candidate=row.id,
            refs=refs,
            original_refs=refs,
            **fields,
        )
    elif data["kind"] == "decision":
        if values.get("choice") and (
            values.get("discussion")
            or values["choice"] == values.get("rejected")
            or re.search("待定|未决定|讨论中", values["choice"])
        ):
            raise HTTPException(422)
        fields = dict.fromkeys(FIELDS["decision"]) | values
        kb.record(
            s,
            pid,
            uid,
            "decision",
            key,
            candidate=row.id,
            stage="confirmed" if values.get("choice") else "proposed",
            ref=ref,
            refs=refs,
            **fields,
        )
    else:
        if values.get("actual") and values["status"] not in ("已上线", "已发布", "实际发布"):
            raise HTTPException(422)
        kb.record(s, pid, uid, "development", key, candidate=row.id, ref=ref, **values)
