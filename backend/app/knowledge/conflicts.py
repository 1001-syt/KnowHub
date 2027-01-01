"""Only compare explicitly scoped claims in force today."""

import re
from datetime import date
from hashlib import sha256

from app.knowledge import catalog as kb
from fastapi import HTTPException


def register(s, pid, uid, items, data):
    ref = data["ref"]
    source = kb.read(s, pid, items, ref)
    if data["start"] and data["end"] and data["start"] > data["end"]:
        raise HTTPException(422)
    pattern = (
        r"(?<!\w)"
        + re.escape(data["environment"])
        + r"\s+"
        + re.escape(data["topic"])
        + r"\s*[=:：]\s*"
        + re.escape(data["value"])
        + r"\s*$"
    )
    if not re.search(pattern, source["text"], re.MULTILINE):
        raise HTTPException(422)
    return kb.describe(kb.record(s, pid, uid, "fact", ref["key"], **data))


def conflicts(s, pid, items):
    groups = {}
    today = date.today().isoformat()
    for e in kb.entries(s, pid, "fact"):
        d = e.data
        if (
            e.subject not in items
            or not items[e.subject]["current"]
            or not kb.active(items[e.subject])
        ):
            continue
        if (d["start"] or today) > today or (d["end"] or today) < today:
            continue
        group = groups.setdefault((d["topic"], d["environment"]), [])
        group.append(dict(kb.describe(e), evidence=kb.read(s, pid, items, d["ref"])))
    result = []
    for (topic, env), facts in groups.items():
        if len({f["value"] for f in facts}) > 1:
            key = sha256(",".join(str(f["id"]) for f in facts).encode()).hexdigest()
            result.append({"key": key, "topic": topic, "environment": env, "facts": facts})
    return result


def resolve(s, pid, uid, items, data):
    group = next((g for g in conflicts(s, pid, items) if g["key"] == data["key"]), None)
    if not group or data["chosen"] not in {None, *(f["id"] for f in group["facts"])}:
        raise HTTPException(409)
    return kb.describe(kb.record(s, pid, uid, "resolution", group["key"], **data))


def answer(s, pid, uid, items, topic, env=None):
    from app.knowledge.document_facts import environment

    decisions = kb.latest(s, pid, "resolution")
    results = []
    for group in conflicts(s, pid, items):
        if topic != group["topic"] or env and environment(group["environment"]) != env:
            continue
        facts = group["facts"]
        decision = decisions.get(group["key"])
        chosen = decision and decision.data["chosen"]
        if chosen:
            selected = next(f for f in facts if f["id"] == chosen)
            text = "已确认 " + selected["value"] + "，" + decision.data["reason"]
        else:
            text = "存在分歧 " + " / ".join(f["value"] for f in facts)
        row = kb.record(
            s,
            pid,
            uid,
            "history",
            group["key"],
            text=group["environment"] + " " + text,
            refs=[f["ref"] for f in facts],
        )
        results.append(history(s, pid, uid, items, row.id))
    return results


def history(s, pid, uid, items, eid):
    from app.db.models import KnowledgeEntry

    row = s.get(KnowledgeEntry, eid)
    if not row or (row.project_id, row.actor_id, row.action) != (pid, uid, "history"):
        raise HTTPException(404)
    return {
        "history": eid,
        "kind": "conflict",
        "text": row.data["text"],
        "refs": [kb.read(s, pid, items, r) for r in row.data["refs"]],
    }
