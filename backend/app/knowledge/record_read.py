"""Resolve only published records. A historical read stays pinned to the answer revision."""

import json
from datetime import datetime

from app.db.models import Answer, Revision, Source, SourceRequest, SourceStage
from app.domain.repository_access import verified
from app.knowledge.development import checked_records
from app.knowledge.project_diff import fingerprint
from app.knowledge.source_query import visible


def stage_for(s, rid):
    request = s.get(SourceRequest, rid)
    if not request or request.state != "published":
        raise LookupError
    stage = s.get(SourceStage, request.stage_id)
    if (
        stage.remote
        and stage.remote.get("development")
        and request.seal["remote"] != fingerprint(stage.remote)
    ):
        raise ValueError("snapshot")
    return stage


def current(s, pid, uid, sid=0):
    for rid, source in visible(s, pid, uid).items():
        if sid and source["source_id"] != sid:
            continue
        stage = stage_for(s, rid)
        for pos, record in enumerate(checked_records(stage)):
            yield stage.source_id, rid, pos, record


def evidence(s, job, ref):
    sid, rid = ref.source_id, ref.snapshot_id
    pins = s.get(Revision, (job.project_id, job.revision)).snapshots or {}
    if pins.get(str(sid)) != rid or not s.scalar(
        verified(s, job.project_id, job.user_id).where(Source.id == sid)
    ):
        raise LookupError
    stage = stage_for(s, rid)
    rows = checked_records(stage)
    if stage.source_id != sid or not 0 <= ref.position < len(rows):
        raise LookupError
    row = rows[ref.position]
    if fingerprint(row) != ref.digest:
        raise ValueError("record")
    return row


def history(s, job, ref):
    answer = s.get(Answer, job.id)
    if job.kind != "answer" or not answer or not any(ref.id in p["refs"] for p in answer.content):
        raise LookupError
    return {"kind": "development", "snapshot_id": ref.snapshot_id, "record": evidence(s, job, ref)}


def query(s, job, args, registry):
    matches = []
    for sid, rid, pos, row in current(s, job.project_id, job.user_id, args.source_id):
        at = row.get("merged_at") or row["at"]
        if (
            args.kind in ("all", row["kind"])
            and args.state in ("all", row["state"])
            and args.since <= at[:10]
            and (not args.until or args.until >= at[:10])
        ):
            matches.append((datetime.fromisoformat(at), sid, rid, pos, row))
    for _, sid, rid, pos, row in sorted(matches, reverse=True)[:8]:
        text = json.dumps(row, ensure_ascii=False, sort_keys=True)
        if len(text) > 3500:
            text = text[:3499] + "…"
        yield {"id": registry.offer_record(sid, rid, pos, row), "source_id": sid, "text": text}
