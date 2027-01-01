"""Private feedback is addressed by server-side answer and conclusion, never client text."""

from typing import Literal

from app.api.auth import Ready, Session
from app.api.knowledge import Input
from app.api.sources import lock_owned_project
from app.db.models import Answer, Job, KnowledgeEntry, Question
from app.domain.access import authorize
from app.domain.members import lock_project
from app.domain.sources import hidden_answers
from app.knowledge import catalog as kb
from app.knowledge import feedback as fb
from app.knowledge import research
from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import select

router = APIRouter(prefix="/api/projects/{pid}/feedback")


class Mark(Input):
    origin: Literal["chat", "research", "knowledge"]
    answer: str = Field(pattern=r"^[a-zA-Z0-9-]{1,40}$")
    position: str = Field(pattern=r"^([a-z]{1,20}\.)?(0|[1-9][0-9]{0,4})$")
    kind: Literal["expired", "mismatch", "missing", "solved"]


async def originals(s, pid, uid, row):
    if "originals" in row:
        return row["originals"]
    from app.db.models import DevelopmentEvidence, Evidence, SourceBlock, SourceEvidence

    result = []
    items = await s.run_sync(kb.catalog, pid, uid)
    for key in row["refs"]:
        code = await s.get(SourceEvidence, key)
        doc = await s.get(Evidence, key)
        if code:
            spans = [{"key": f"f{code.version_id}", "first": code.first, "last": code.last}]
        elif doc:
            spans = []
            for pos in doc.blocks:
                block = await s.get(SourceBlock, (doc.version_id, pos))
                spans.append(
                    {
                        "key": f"d{doc.version_id}",
                        "first": block.line,
                        "last": block.line + max(0, len(block.body.splitlines()) - 1),
                    }
                )
        elif await s.get(DevelopmentEvidence, key):
            from app.api.jobs import reference
            from app.db.models import User

            data = await reference(key, await s.get(User, uid), s)
            result.append(dict(data, source_id=(await s.get(DevelopmentEvidence, key)).source_id))
            continue
        else:
            raise HTTPException(404)
        for span in spans:
            for start in range(span["first"], span["last"] + 1, 60):
                result.append(
                    await s.run_sync(
                        kb.read,
                        pid,
                        items,
                        dict(span, first=start, last=min(start + 59, span["last"])),
                    )
                )
    return result


async def locate(s, pid, uid, origin, answer, position):
    section, _, index = position.rpartition(".")
    i = int(index)
    try:
        if origin == "chat":
            job = await s.get(Job, answer)
            if (
                section
                or not job
                or job.id != answer
                or job.user_id != uid
                or job.project_id != pid
                or job.state != "succeeded"
                or job.kind != "answer"
                or answer in await hidden_answers(s, pid, uid)
            ):
                raise HTTPException(404)
            row = (await s.get(Answer, answer)).content[i]
            return row, (await s.get(Question, answer)).text, await originals(s, pid, uid, row)
        if not answer.isdecimal() or len(answer) > 10 or answer.startswith("0"):
            raise HTTPException(404)
        if origin == "knowledge":
            entry = await s.get(KnowledgeEntry, int(answer))
            if (
                section
                or not entry
                or entry.action != "inquiry"
                or entry.actor_id != uid
                or entry.project_id != pid
            ):
                raise HTTPException(404)
            row = entry.data["rows"][i]
            # A clarification may summarize alternatives cited only by sibling rows.
            if not row["refs"] and not await s.run_sync(
                fb.visible, pid, uid, [r for part in entry.data["rows"] for r in part["refs"]]
            ):
                raise HTTPException(404)
            return row, entry.data["question"], row["refs"]
        result = await s.run_sync(research.result, int(answer), uid)
        g = next(g for g in result["groups"] if g["project_id"] == pid)
        if section in ("checks", "incidents"):
            row = g[section][i]
        elif section == "suggestion" and i == 0 and result.get("suggestion"):
            row = {"text": result["suggestion"], "refs": []}
        else:
            col = g["comparison"][section]
            row = (col.get("cells") or [col])[i]
        return row, result["question"], [g["refs"][j] for j in row["refs"]]
    except (IndexError, KeyError, StopIteration):
        raise HTTPException(404) from None


async def private(s, pid, uid, e):
    if not e or e.project_id != pid or e.action != "feedback" or e.actor_id != uid:
        raise HTTPException(404)
    d = e.data
    row, q, refs = await locate(s, pid, uid, d["origin"], d["answer"], d["position"])
    items = await s.run_sync(kb.catalog, pid, uid)
    for r in refs:
        if "key" in r:
            kb.require(items, r["key"])
    retry = await s.scalar(
        select(KnowledgeEntry)
        .filter_by(project_id=pid, action="recheck", subject=str(e.id), actor_id=uid)
        .order_by(KnowledgeEntry.id.desc())
        .limit(1)
    )
    current = None
    if retry and await s.run_sync(
        fb.visible, pid, uid, [ref for row in retry.data["rows"] for ref in row["refs"]], items
    ):
        current = kb.describe(retry)
        for pin in current.pop("pins"):
            fresh = (await s.run_sync(research.pin, uid, [pin["project_id"]]))[0]
            allowed = await s.run_sync(kb.catalog, pin["project_id"], uid)
            if (
                not set(pin.get("documents", [])) <= allowed.keys()
                or not pin["sources"].keys() <= fresh["sources"].keys()
            ):
                current = None
                break
    shared = await s.scalar(
        select(KnowledgeEntry).filter_by(project_id=pid, action="shared", subject=str(e.id))
    )
    history = []
    if shared:
        for h in await s.scalars(
            select(KnowledgeEntry)
            .filter_by(project_id=pid, action="handling", subject=str(shared.id))
            .order_by(KnowledgeEntry.id)
        ):
            if not await s.run_sync(fb.visible, pid, uid, h.data.get("links", []), items):
                continue
            history.append(kb.describe(h))
    state = next(
        (h["action"] for h in reversed(history) if h["action"] != "split"),
        "open" if shared else "private",
    )
    return dict(
        kb.describe(e),
        shared=bool(shared),
        state=state,
        history=history,
        retry=current,
        failure=row.get("failure") or fb.failure(row, d["kind"]),
        text=row["text"],
        question=q,
        refs=refs,
    )


@router.post("")
async def mark(pid: int, body: Mark, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    await lock_project(s, pid)
    await authorize(s, pid, user.id, "content")
    key = f"{user.id}:{body.origin}:{body.answer}:{body.position}:{body.kind}"
    e = await s.scalar(
        select(KnowledgeEntry).filter_by(project_id=pid, action="feedback", subject=key)
    )
    if not e:
        e = await s.run_sync(kb.record, pid, user.id, "feedback", key, **body.model_dump())
    view = await private(s, pid, user.id, e)
    await s.commit()
    return view


@router.get("")
async def mine(pid: int, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    result = []
    for e in await s.scalars(
        select(KnowledgeEntry)
        .filter_by(project_id=pid, action="feedback", actor_id=user.id)
        .order_by(KnowledgeEntry.id)
    ):
        try:
            result.append(await private(s, pid, user.id, e))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return result


class Confirmation(Input):
    confirm: Literal[True]
    scope: list[str] | None = Field(default=None, min_length=3, max_length=3)
    preview: str
    note: str = Field(default="", max_length=500)


@router.post("/{fid}/preview")
async def preview(pid: int, fid: int, user: Ready, s: Session):
    import json
    from hashlib import sha256

    from fastapi.encoders import jsonable_encoder

    await authorize(s, pid, user.id, "content")
    item = await private(s, pid, user.id, await s.get(KnowledgeEntry, fid))
    if item["position"].startswith("suggestion.") or item["kind"] == "solved":
        raise HTTPException(422)
    refs = [
        {
            k: r[k]
            for k in ("key", "path", "first", "last", "text", "source_id", "snapshot_id", "record")
            if k in r
        }
        for r in item["refs"]
    ]
    recipients = await s.run_sync(fb.recipients, pid, refs)
    if not recipients:
        raise HTTPException(403)
    scope_text = item["question"]
    if item["origin"] == "research":
        scope_text = item["text"] if refs else ""
    data = jsonable_encoder(
        {
            "project": pid,
            "scope": fb.scope(scope_text),
            "failure": item["failure"],
            "kind": item["kind"],
            "text": item["text"] if refs else "本条未附原文，请根据共享范围核查。",
            "refs": refs,
            "recipients": recipients,
        }
    )
    token = sha256(json.dumps([fid, data], sort_keys=True).encode()).hexdigest()
    return dict(data, preview=token)


@router.post("/{fid}/share")
async def share(pid: int, fid: int, body: Confirmation, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    await lock_project(s, pid)
    data = await preview(pid, fid, user, s)
    if body.preview != data.pop("preview"):
        raise HTTPException(409)
    if body.scope:
        if any(len(x) > 80 for x in body.scope):
            raise HTTPException(422)
        data["scope"] = body.scope
    previous = await s.scalar(
        select(KnowledgeEntry).filter_by(project_id=pid, action="shared", subject=str(fid))
    )
    if previous:
        return {"id": previous.id}
    row = await s.run_sync(kb.record, pid, user.id, "shared", str(fid), note=body.note, **data)
    await s.commit()
    return {"id": row.id}


class Handle(Input):
    version: int = Field(gt=0)
    action: Literal["claim", "working", "review", "unchanged", "absent", "split", "verify"]
    repair: str | None = Field(default=None, pattern=r"^[dfr][1-9][0-9]{0,9}$")
    note: str = Field(min_length=1, max_length=500)


@router.get("/team")
async def team(pid: int, user: Ready, s: Session):
    await authorize(s, pid, user.id, "manage")
    return [r for r in await s.run_sync(fb.team, pid, user.id) if r["state"] != "resolved"]


async def ticket(s, pid, uid, rid):
    rows = await s.run_sync(fb.team, pid, uid)
    for r in rows:
        if r["id"] == rid:
            return r
    raise HTTPException(404)


@router.post("/{rid}/handle")
async def handle(pid: int, rid: int, body: Handle, user: Ready, s: Session):
    await lock_owned_project(s, pid, user.id)
    r = await ticket(s, pid, user.id, rid)
    if (
        r["state"] == "resolved"
        or body.version != r["version"]
        or (body.action == "claim" and r["owner"])
        or (body.action not in ("claim", "split") and r["owner"] != user.id)
    ):
        raise HTTPException(409)
    if body.action == "absent" and r["failure"] != "no_match":
        raise HTTPException(409)
    data = body.model_dump(exclude_none=True)
    if body.action == "verify":
        if not body.repair:
            raise HTTPException(422)
        links = await s.run_sync(fb.repair, pid, user.id, body.repair)
        reporter = (await s.get(KnowledgeEntry, rid)).actor_id
        await authorize(s, pid, reporter, "content")
        if not await s.run_sync(fb.visible, pid, reporter, links):
            raise HTTPException(403)
        data.update(links=links, scope=r["scope"])
    elif body.repair:
        raise HTTPException(422)
    await s.run_sync(fb.record_event, pid, user.id, rid, data)
    view = await ticket(s, pid, user.id, rid)
    await s.commit()
    return view


@router.get("/gaps")
async def gaps(
    pid: int, user: Ready, s: Session, order: Literal["frequency", "waiting"] = "frequency"
):
    return fb.summary(await team(pid, user, s), order)


class Retry(Input):
    confirm: Literal[True]


@router.post("/{fid}/retry")
async def retry(pid: int, fid: int, body: Retry, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    e = await s.get(KnowledgeEntry, fid)
    item = await private(s, pid, user.id, e)
    data = await s.run_sync(fb.rerun, pid, user.id, item)
    await s.run_sync(kb.record, pid, user.id, "recheck", str(fid), **data)
    view = await private(s, pid, user.id, e)
    await s.commit()
    return view


class Decision(Input):
    retry: int = Field(gt=0)
    resolved: bool
    note: str = Field(max_length=500)


@router.post("/{fid}/decision")
async def decide(pid: int, fid: int, body: Decision, user: Ready, s: Session):
    await authorize(s, pid, user.id, "content")
    await lock_project(s, pid)
    await authorize(s, pid, user.id, "content")
    e = await s.get(KnowledgeEntry, fid)
    item = await private(s, pid, user.id, e)
    if not item["shared"] or not item["retry"] or item["retry"]["id"] != body.retry:
        raise HTTPException(409)
    if not body.resolved and not body.note:
        raise HTTPException(422)
    action = "resolved" if body.resolved else "reopened"
    previous = next((h for h in item["history"] if h.get("retry") == body.retry), None)
    if previous:
        if previous["action"] != action or previous["note"] != body.note:
            raise HTTPException(409)
        return item
    rid = await s.scalar(
        select(KnowledgeEntry.id).filter_by(project_id=pid, action="shared", subject=str(fid))
    )
    latest = await s.scalar(
        select(KnowledgeEntry.id)
        .filter_by(project_id=pid, action="handling", subject=str(rid))
        .order_by(KnowledgeEntry.id.desc())
        .limit(1)
    )
    if max(latest or 0, rid) > body.retry:
        raise HTTPException(409)
    await s.run_sync(
        fb.record_event,
        pid,
        user.id,
        rid,
        {"action": action, "retry": body.retry, "note": body.note},
    )
    view = await private(s, pid, user.id, e)
    await s.commit()
    return view
