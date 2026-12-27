"""Fetch without project locks. Install only a complete, current remote preview."""

from contextlib import ExitStack
from datetime import timedelta

from app.db.models import (
    Audit,
    Membership,
    Project,
    Repository,
    Source,
    SourceRequest,
    SourceStage,
)
from app.domain.access import memberships
from app.jobs import lifecycle
from app.knowledge.confirmation import verify
from app.knowledge.project_diff import review
from app.knowledge.snapshots import manifest
from app.knowledge.staging import Staging
from app.repositories import Provider, RemoteError
from sqlalchemy import select


def owned(s, sid):
    pid = s.scalar(select(Source.project_id).filter_by(id=sid))
    s.get(Project, pid, with_for_update=True)
    source = s.get(Source, sid, with_for_update=True)
    row = s.get(Repository, sid, with_for_update=True)
    if (
        not row
        or row.status == "disconnected"
        or not source.enabled
        or not s.scalar(
            memberships(row.owner_id).where(
                Membership.project_id == pid, Membership.role == "owner"
            )
        )
    ):
        raise RemoteError("denied")
    return source, row


def check(s, stage):
    source, row = owned(s, stage.source_id)
    if row.stage != stage.id or row.owner_id != stage.user_id:
        raise RemoteError("stale")
    return source


def approve(s, sid, bid, token, uid):
    stage = s.get(SourceStage, bid)
    if not stage or stage.source_id != sid or stage.user_id != uid or not stage.remote:
        raise RemoteError("denied")
    source = check(s, stage)
    if stage.state != "preview" or stage.expires_at <= lifecycle.now(s):
        raise RemoteError("stale")
    decisions = dict.fromkeys(stage.review["missing"], "remove")
    verify(stage, source.comparison, token, decisions)
    pid = source.project_id
    jid = lifecycle.submit(s, pid, uid, "source", bid)
    s.add(
        SourceRequest(
            id=jid,
            stage_id=bid,
            token=token,
            decisions=decisions,
            state="pending",
            created_at=lifecycle.now(s),
        )
    )
    s.add(Audit(actor_id=uid, project_id=pid, target_id=sid, action="repository.mirror"))
    s.get(Repository, sid).status = "importing"
    stage.state = "confirmed"
    return jid


def sync(factory, sid, generation=None):
    with factory.begin() as s:
        source, row = owned(s, sid)
        if generation is not None and row.generation != generation:
            raise RemoteError("stale")
        base = source.comparison
        prior = manifest(s, base["ref"]) if base else {}
        provider = Provider(source.kind, row)
        s.expunge_all()

    def still_current():
        with factory() as session:
            live = session.get(Repository, sid)
            if (
                not live
                or live.generation != row.generation
                or not session.get(Source, sid).enabled
            ):
                raise RemoteError("stale")

    provider.before_request = still_current
    pin = provider.pin()
    scope = [row.remote_id, row.branch, pin.branch, row.scope]
    if row.since:
        scope.extend([row.since, row.until])
    previous = (base or {}).get("remote", {})
    same = scope == previous.get("scope")
    cache = {}
    if same:
        for path, blob in previous["blobs"].items():
            if path in prior:
                cache[blob] = prior[path]
    store = Staging()
    with ExitStack() as cleanup:
        items = provider.stage(pin, store, cleanup, cache)
        meta = {
            "scope": scope,
            "sha": pin.sha,
            "blobs": {i["path"]: i["blob"] for i in items if i["digest"]},
        }
        records = None
        if row.since:
            from app.knowledge.development import fetch

            records, meta["development"] = fetch(provider, pin)
        with factory.begin() as s:
            current, live = owned(s, sid)
            if (
                current.comparison != base
                or live.generation != row.generation
                or live.stage != row.stage
            ):
                raise RemoteError("stale")
            now = lifecycle.now(s)
            stage = SourceStage(
                id=store.key(),
                project_id=current.project_id,
                source_id=sid,
                user_id=live.owner_id,
                items=items,
                remote=meta,
                records=records,
                state="preview",
                created_at=now,
                expires_at=now + timedelta(hours=24),
            )
            review(stage, base)
            live.stage = stage.id
            live.status, live.next_at = "preview", None
            s.add(stage)
            s.flush()
            if same:
                jid = approve(s, sid, stage.id, stage.review["token"], stage.user_id)
                result = {"state": "pending", "task_id": jid}
            else:
                result = {"state": "preview", "id": stage.id, "token": stage.review["token"]}
        cleanup.pop_all()
        return result


def published(s, job):
    from app.knowledge.source_release import release

    stage = s.get(SourceStage, job.request_key)
    if stage.remote:
        source = check(s, stage)
        from app.domain.repository_access import access

        if access(s, source, stage.user_id) != "verified":
            raise RemoteError("denied")
        release(s, source, stage)
        row = s.get(Repository, source.id)
        row.status, row.attempts, row.success_at = "ready", 0, lifecycle.now(s)
        row.next_at = row.success_at + timedelta(minutes=row.minutes) if row.minutes else None
