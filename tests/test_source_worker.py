"""Run the real documents consumer against disposable MySQL, Redis and private files."""

import asyncio
import json
import time
from base64 import b64decode
from datetime import timedelta

import pytest
import test_snapshots as snapshots
from app.db.models import (
    Attempt,
    FileVersion,
    Job,
    Outbox,
    Project,
    SnapshotFile,
    Source,
    SourceReader,
    SourceRequest,
    SourceStage,
)
from app.jobs import lifecycle
from app.jobs.outbox import deliver
from app.jobs.stage_cleanup import collect
from app.knowledge.snapshots import manifest
from app.knowledge.source_versions import read_version
from redis import Redis
from sqlalchemy import select
from test_phase3 import consumer, wait_for
from test_project_import import url
from test_snapshots import confirmed
from test_sources import create

api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


def checkpoints(s, jid):
    return dict(
        s.execute(
            select(SnapshotFile.path, SnapshotFile.version_id).where(
                SnapshotFile.request_id == jid, SnapshotFile.version_id.is_not(None)
            )
        ).all()
    )


async def test_111_worker_resume(api, sessions, clean_queue):
    from app.jobs.worker import HANDLERS, app, broker, publish

    sid = await create(api)
    files = {f"src/{i:03}.py": f"# KH_PRIVATE_111_{i}".encode() for i in range(96)}
    bid, jid = await confirmed(api, sid, files)
    progress = f"{url(sid)}/{bid}/progress"

    def send(job_id, kind):
        publish(app, job_id, kind)

    with sessions.begin() as s:
        s.add(SourceReader(project_id=1, source_id=sid, user_id=1))
        job = s.get(Job, jid)
        assert job.kind == "source" and job.state == "queued"
        assert deliver(s, send, HANDLERS) == jid
    assert (await api("GET", progress, 1)).status_code in (403, 404)
    with Redis.from_url(broker()) as queue:
        assert queue.llen("documents") == 1 and not queue.llen("answers")
        raw = queue.lindex("documents", 0)
        message = json.loads(raw)
        assert message["headers"]["task"] == "knowhub.execute"
        args, kwargs, _ = json.loads(b64decode(message["body"]))
        assert (args, kwargs) == ([jid], {})
        assert b"KH_PRIVATE_111" not in raw

    # Terminate the child as soon as we observe a committed file, before the batch ends.
    with consumer("documents", "app.jobs.worker:app") as child:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            assert child.poll() is None
            with sessions() as s:
                if checkpoints(s, jid):
                    break
            await asyncio.sleep(0.01)
        else:
            pytest.fail("no file completed before worker interruption")

    with sessions.begin() as s:
        saved = checkpoints(s, jid)
        assert 0 < len(saved) < len(files)
        job = s.get(Job, jid)
        assert job.state == "running"
        first = job.attempt_id
        s.get(Attempt, first).lease_until = lifecycle.now(s) - timedelta(seconds=1)
    status = (await api("GET", progress)).json()
    assert status["done"] == len(saved) and status["total"] == len(files)
    with sessions.begin() as s:
        assert lifecycle.reap(s) == 1
        assert s.get(Attempt, first).reason == "lease_expired"
        assert s.get(Job, jid).state == "queued" and s.get(Outbox, jid).sent_at is None
        assert collect(s, bid) == 0
        assert deliver(s, send, HANDLERS) == jid

    # A later job on the same single-consumer queue proves the duplicate was drained.
    send(jid, "source")
    _, fence = await confirmed(api, sid, {"last.py": b"# fence"})
    with sessions.begin() as s:
        assert deliver(s, send, HANDLERS) == fence
    with consumer("documents", "app.jobs.worker:app") as child:
        # The preceding 96 isolated parser processes must finish before this fence.
        wait_for(sessions, child, fence, "succeeded", timeout=90)
        result = wait_for(sessions, child, jid, "succeeded")
        assert result.attempts == 2 and result.attempt_id != first

    with sessions.begin() as s:
        assert s.get(SourceRequest, jid).state == "candidate"
        assert saved.items() <= checkpoints(s, jid).items()
        assert s.query(FileVersion).filter_by(stage_id=bid).count() == len(files)
        assert all(
            row.analysis_id and row.analysis["status"] == "ok"
            for row in s.scalars(select(SnapshotFile).filter_by(request_id=jid))
        )
        assert collect(s, bid) == 1
        assert s.get(Project, 1).revision == 0 and s.get(Source, sid).comparison is None
    with sessions() as s:
        assert s.get(SourceStage, bid).state == "cleared"
        assert {p: read_version(v) for p, v in manifest(s, jid).items()} == files
    status = (await api("GET", progress)).json()
    assert status["task_id"] == jid and status["state"] == "candidate"
    assert status["done"] == status["total"] == len(files)
    assert (await api("GET", progress, 1)).status_code in (403, 404)
    assert (await api("GET", "documents", 1)).json() == []
