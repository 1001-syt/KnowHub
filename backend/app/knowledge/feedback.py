"""Owner projections contain only deliberately shared project-local evidence."""

from app.db.models import Membership, Source, User
from app.domain.repository_access import verified
from app.knowledge import catalog as kb
from sqlalchemy import select


def visible(s, pid, uid, refs, items=None):
    items = kb.catalog(s, pid, uid) if items is None else items
    for r in refs:
        if "key" in r:
            if r["key"] not in items:
                return False
        elif not s.scalar(verified(s, pid, uid).where(Source.id == r["source_id"])):
            return False
    return True


def recipients(s, pid, refs):
    owners = s.scalars(
        select(User.id)
        .join(Membership)
        .where(
            Membership.project_id == pid,
            Membership.role == "owner",
            User.is_active,
            ~User.must_change,
        )
        .order_by(User.id)
    )
    return [uid for uid in owners if visible(s, pid, uid, refs)]


def team(s, pid, uid):
    items = kb.catalog(s, pid, uid)
    events = {}
    for event in kb.entries(s, pid, "handling"):
        events.setdefault(event.subject, []).append(kb.describe(event))
    result = []
    for e in kb.entries(s, pid, "shared"):
        data = e.data
        if uid not in data["recipients"] or not visible(s, pid, uid, data["refs"], items):
            continue
        history = events.get(str(e.id), [])
        if any(not visible(s, pid, uid, h.get("links", []), items) for h in history):
            continue
        row = dict(
            id=e.id,
            time=e.created_at,
            version=e.id,
            state="open",
            owner=None,
            history=history,
            **{k: data[k] for k in ("refs", "text", "note", "kind")},
        )
        row["scope"] = data["scope"]
        row["gap"] = (
            group_key(pid, data["scope"], data["refs"], data["recipients"])
            if all(data["scope"])
            else str(e.id)
        )
        row["failure"] = data.get("failure")
        for h in history:
            row["version"] = h["id"]
            if h["action"] == "split":
                row["gap"] = str(e.id)
                continue
            if h["action"] == "absent":
                row["failure"] = "absent"
            row["state"] = h["action"]
            if h["action"] == "reopened":
                row["owner"] = None
            if h["action"] == "claim":
                row["owner"] = h["actor"]
        result.append(row)
    return result


def record_event(s, pid, uid, rid, data):
    from app.db.models import KnowledgeEntry

    row = KnowledgeEntry(
        project_id=pid, actor_id=uid, action="handling", subject=str(rid), data=data
    )
    s.add(row)
    s.flush()
    return row


def failure(row, kind=None):
    text = row.get("text", "")
    if row.get("verification") == "conflict" or text.startswith("存在分歧"):
        return "conflict"
    if row.get("incomplete") or any(
        x in text for x in ("已达本轮查阅限制", "缺少完整实现", "模型响应超时")
    ):
        return "incomplete"
    if kind == "mismatch" or text == "该项未核实" or text.endswith("状态未核实"):
        return "citation"
    if not row.get("refs") and not row.get("originals"):
        return "no_match"
    return None


def scope(question):
    import re

    from app.knowledge.document_facts import environment

    module = next(
        (
            label
            for label, pattern in [
                ("登录", "登录|login"),
                ("上传", "上传|upload"),
                ("检索", "检索|search"),
            ]
            if re.search(pattern, question, re.IGNORECASE)
        ),
        "",
    )
    fact = next(
        (
            label
            for label, pattern in [
                ("超时配置", "超时|timeout"),
                ("选型", "选型|为什么"),
                ("当前方案", "当前方案|现行方案"),
                ("实现", "实现|代码"),
            ]
            if re.search(pattern, question, re.IGNORECASE)
        ),
        "",
    )
    return [module, environment(question) or ("生产" if "线上" in question else ""), fact]


def group_key(pid, scope, refs, owners):
    import hashlib
    import json

    sources = sorted({r.get("source_id") or 0 for r in refs})
    return hashlib.sha256(
        json.dumps([pid, [x.casefold().strip() for x in scope], sources, owners]).encode()
    ).hexdigest()


def summary(rows, order):
    groups = {}
    for row in rows:
        if row["state"] == "resolved":
            continue
        groups.setdefault(row["gap"], []).append(row)
    ordered = sorted(
        groups.values(),
        key=lambda g: (-len(g) if order == "frequency" else 0, g[0]["time"], g[0]["id"]),
    )
    return {
        "total": sum(map(len, ordered)),
        "groups": [
            {
                "gap": g[0]["gap"],
                "scope": g[0]["scope"],
                "count": len(g),
                "first": g[0]["time"],
                "latest": g[-1]["time"],
                "states": sorted({x["state"] for x in g}),
            }
            for g in ordered
        ],
    }


def repair(s, pid, uid, value):
    from app.knowledge.conflicts import conflicts
    from fastapi import HTTPException

    items = kb.catalog(s, pid, uid)
    if value.startswith("r"):
        for group in conflicts(s, pid, items):
            entry = kb.latest(s, pid, "resolution").get(group["key"])
            if entry and f"r{entry.id}" == value and entry.data["chosen"]:
                return [{"key": fact["ref"]["key"]} for fact in group["facts"]]
    else:
        row = kb.require(items, value)
        if kb.active(row) and row["current"]:
            return [{"key": value}]
    raise HTTPException(409)


def rerun(s, pid, uid, item):
    """A fresh, local-only answer. Re-pin the complete original scope before reading."""
    from app.db.models import KnowledgeEntry
    from app.knowledge import inquiry, research
    from fastapi.encoders import jsonable_encoder

    old = item["answer"]
    q = item["question"]
    items = kb.catalog(s, pid, uid)
    pins = []
    if item["origin"] == "research":
        original = s.get(KnowledgeEntry, int(old)).data
        pins = research.pin(s, uid, original["projects"])
        groups = [research.candidates(s, uid, p, q) for p in pins]
        suggestion = research.compare(s, uid, q, groups, original)
        if research.pin(s, uid, original["projects"]) != pins:
            from fastapi import HTTPException

            raise HTTPException(409)
        for pin, group in zip(pins, groups, strict=True):
            pin["documents"] = sorted(
                {ref["key"] for ref in group["refs"] if ref.get("document_id")}
            )
        g = next(g for g in groups if g["project_id"] == pid)
        section = item["position"].split(".")[0]
        if section == "suggestion":
            rows = [{"text": suggestion, "refs": []}]
        else:
            cells = (
                g.get(section, [])
                if section in ("incidents", "checks")
                else [g["comparison"].get(section, {})]
            )
            rows = [
                {"text": c["text"], "refs": [g["refs"][i] for i in c["refs"]]}
                for cell in cells
                for c in (cell.get("cells") or [cell])
                if c.get("text")
            ]
    elif item["origin"] == "knowledge":
        original = s.get(KnowledgeEntry, int(old)).data
        rows = inquiry.query(s, pid, uid, items, original["topic"], q)
    else:
        from app.db.models import Answer

        saved = s.get(Answer, old).content[int(item["position"])]
        parts = inquiry.split(q, saved.get("focus"))
        rows = list(inquiry.investigate(s, pid, uid, items, parts))
        if not parts:
            rows = inquiry.query(s, pid, uid, items, inquiry.focus(q)["topic"], q)
    return jsonable_encoder(
        {"pins": pins, "rows": rows or [{"text": "当前范围未命中", "refs": []}], "external": False}
    )
