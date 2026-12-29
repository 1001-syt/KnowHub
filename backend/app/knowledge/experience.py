"""No derived text enters a model prompt or the public file index."""

from hashlib import sha256

from app.knowledge import catalog as kb
from app.knowledge.knowledge_answers import fields
from fastapi import HTTPException


def propose(s, pid, uid, items, refs):
    refs = sorted(refs, key=lambda p: (p["key"], p["first"], p["last"]))
    evidence = [kb.read(s, pid, items, p) for p in refs]
    if any(r["category"] != "document" for r in evidence):
        raise HTTPException(422)
    f = fields("\n".join(r["text"] for r in evidence))
    if f.get("类型") not in ("故障复盘", "已解决工单") or not f.get("现象"):
        raise HTTPException(422)
    subject = sha256(",".join(sorted({p["key"] for p in refs})).encode()).hexdigest()
    existing = kb.latest(s, pid, "experience").get(subject)
    if existing:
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
            refs=refs,
            symptom=f["现象"],
            cause=f.get("原因"),
            fix=f.get("处理"),
            condition=f.get("条件"),
            state="pending",
        )
    )


def listing(s, pid, items, review=False, q=""):
    rows = {
        e.subject: e
        for e in kb.entries(s, pid, "experience")
        if review or e.data["state"] == "approved"
    }
    result = []
    for e in rows.values():
        if not all(r["key"] in items for r in e.data["refs"]):
            continue
        row = kb.describe(e)
        if stale(items, e.data):
            if not review:
                continue
            row["needs_review"] = True
        if not q or any(
            q.casefold() in (row[k] or "").casefold()
            for k in ("symptom", "cause", "fix", "condition")
        ):
            result.append(row)
    return result


def review(s, pid, uid, items, eid, action, changes):
    entry = next((e for e in kb.latest(s, pid, "experience").values() if e.id == eid), None)
    if not entry:
        raise HTTPException(409)
    for ref in entry.data["refs"]:
        kb.read(s, pid, items, ref)
    if action == "approved" and stale(items, entry.data):
        raise HTTPException(409)
    if action == "edit":
        if not changes:
            raise HTTPException(422)
        action = "pending"
    elif changes or entry.data["state"] != "pending":
        raise HTTPException(409)
    data = {**entry.data, **changes, "state": action, "previous": eid}
    return kb.describe(kb.record(s, pid, uid, "experience", entry.subject, **data))


def stale(items, data):
    return any(not items[p["key"]]["current"] for p in data["refs"])


def detail(s, pid, items, eid):
    for e in kb.entries(s, pid, "experience"):
        if e.id == eid and e.data["state"] == "approved":
            evidence = [kb.read(s, pid, items, p) for p in e.data["refs"]]
            return dict(kb.describe(e), needs_review=stale(items, e.data), evidence=evidence)
    raise HTTPException(404)
