import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from app.db.connection import database_url
from app.db.models import Base, Conversation, Membership, Project, User
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(
    os.getenv("KNOWHUB_INTEGRATION") != "test", reason="isolated MySQL required"
)


@pytest.fixture
def sessions(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    url = database_url(sync=True)
    assert (url.host, url.port, url.database) == (
        "127.0.0.1",
        int(os.getenv("KH_TEST_MYSQL_PORT", "13316")),
        "knowhub_test",
    )
    engine = create_engine(url, isolation_level="READ COMMITTED", hide_parameters=True)
    factory = sessionmaker(engine, expire_on_commit=False)
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            assert conn.execute(table.select().limit(1)).first() is None, "use empty test database"
    try:
        with factory.begin() as s:
            s.add_all(
                User(
                    id=i,
                    email=f"u{i}",
                    hashed_password="unused",
                    must_change=False,
                    is_superuser=i == 4,
                )
                for i in range(1, 6)
            )
            s.flush()
            s.add_all(Project(id=i, name=f"p{i}", creator_id=4) for i in (1, 2))
            s.flush()
            s.add_all(
                Membership(project_id=p, user_id=u, role=r)
                for p, u, r in [
                    (1, 1, "member"),
                    (1, 2, "owner"),
                    (1, 3, "member"),
                    (2, 5, "owner"),
                ]
            )
            s.add_all(Conversation(id=i, project_id=1, user_id=1, title="private") for i in (1, 2))
        yield factory
    finally:
        with engine.begin() as conn:
            for table in reversed(Base.metadata.sorted_tables):
                conn.execute(table.delete())
        engine.dispose()


def test_24_lifecycle(sessions):
    from app.db.models import Attempt, Job
    from app.jobs import lifecycle as jobs

    with sessions.begin() as s:
        jid = jobs.submit(s, 1, 2, "import", "first")
        assert jobs.submit(s, 1, 2, "import", "first") == jid
        with pytest.raises(jobs.Conflict):
            jobs.complete(s, jid, "wrong", "ref")
        first = jobs.claim(s, jid)
        with pytest.raises(jobs.Conflict):
            jobs.claim(s, jid)
        jobs.fail(s, jid, first, "transient", retry=True)
        second = jobs.claim(s, jid)
        assert second != first
        with pytest.raises(jobs.Conflict):
            jobs.complete(s, jid, first, "stale")
        jobs.complete(s, jid, second, "valid")
        with pytest.raises(jobs.Conflict):
            jobs.cancel(s, jid, "late")
        other = jobs.submit(s, 1, 2, "import", "second")
        jobs.cancel(s, other, "requested")
        with pytest.raises(jobs.Conflict):
            jobs.claim(s, other)
    with sessions() as s:
        assert s.get(Job, jid).result_ref == "valid"
        assert s.get(Job, other).reason == "requested"
        assert s.get(Attempt, first).state == "failed"
        assert s.get(Attempt, second).state == "succeeded"


@contextmanager
def consumer(queue, module="phase3_worker:app"):
    root = Path(__file__).resolve().parents[1]
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(
            [
                str(root / "backend"),
                str(root / "tests"),
                str(Path(pytest.__file__).resolve().parents[1]),
            ]
        ),
    )
    args = [
        sys._base_executable if os.name == "nt" else sys.executable,
        "-m",
        "celery",
        "-A",
        module,
        "worker",
        "-P",
        "solo",
        "-Q",
        queue,
        "--without-gossip",
        "--without-mingle",
        "--without-heartbeat",
    ]
    with subprocess.Popen(args, cwd=root, env=env) as process:
        try:
            yield process
        finally:
            process.terminate()
            process.wait(timeout=10)


def wait_for(sessions, worker, jid, state):
    from app.db.models import Job

    for _ in range(250):
        assert worker.poll() is None
        with sessions() as s:
            job = s.get(Job, jid)
            if job.state == state:
                return job
        time.sleep(0.1)
    pytest.fail(f"expected {state}, got {job.state}")


def test_25_worker(sessions, clean_queue):
    from app.db.models import Job
    from app.jobs.lifecycle import submit
    from app.jobs.worker import publish
    from phase3_worker import app

    with sessions.begin() as s:
        one = submit(s, 1, 1, "answer", "first", 1)
        two = submit(s, 1, 2, "import", "second")
        fail = submit(s, 1, 2, "import", "forced")
    publish(app, one, "answer")
    publish(app, two, "import")
    with consumer("answers") as process:
        done = wait_for(sessions, process, one, "succeeded")
        assert done.result_ref == f"probe-{process.pid}" and process.pid != os.getpid()
        with sessions() as s:
            assert s.get(Job, two).state == "queued"
    publish(app, fail, "import")
    with consumer("documents") as process:
        wait_for(sessions, process, two, "succeeded")
        failed = wait_for(sessions, process, fail, "failed")
        assert (failed.attempts, failed.reason) == (3, "handler_error")
    with sessions.begin() as s:
        again = submit(s, 1, 2, "import", "after-stop")
    publish(app, again, "import")
    with consumer("documents") as process:
        assert wait_for(sessions, process, again, "succeeded").attempts == 1


def test_26_outbox(sessions, clean_queue):
    from app.db.models import Job
    from app.jobs.lifecycle import submit
    from app.jobs.outbox import deliver
    from app.jobs.worker import publish
    from phase3_worker import app

    def send(jid, kind):
        publish(app, jid, kind)

    with sessions() as s:
        submit(s, 1, 2, "import", "rollback")
        s.rollback()
    with sessions.begin() as s:
        assert not deliver(s, send, {"import"})
    with sessions.begin() as s:
        jid = submit(s, 1, 2, "import", "commit")
        submit(s, 1, 2, "overview", "no-handler")
    # Crash after Redis accepts the message but before MySQL records delivery.
    with sessions() as s:
        assert deliver(s, send, {"import"}) == jid
        s.rollback()
    with sessions.begin() as s:
        assert deliver(s, send, {"import"}) == jid
    with sessions.begin() as s:
        assert not deliver(s, send, {"import"})
        fence = submit(s, 1, 2, "import", "end")
    with sessions.begin() as s:
        assert deliver(s, send, {"import"}) == fence
    with consumer("documents") as process:
        wait_for(sessions, process, fence, "succeeded")
    with sessions() as s:
        result = s.get(Job, jid)
        assert result.state == "succeeded" and result.attempts == 1


def test_27_exclusion(sessions):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.jobs import lifecycle as jobs

    barrier = Barrier(2)

    def submit(key):
        with sessions.begin() as s:
            barrier.wait(timeout=10)
            try:
                return jobs.submit(s, 1, 1, "answer", key, 1)
            except jobs.Conflict:
                return None

    with ThreadPoolExecutor(2) as pool:
        winners = [i for i in pool.map(submit, ["a", "b"]) if i]
    assert len(winners) == 1
    with sessions.begin() as s:
        jid = winners[0]
        jobs.submit(s, 1, 1, "answer", "independent", 2)
        attempt = jobs.claim(s, jid)
        jobs.fail(s, jid, attempt, "error")
        new = jobs.submit(s, 1, 1, "answer", "new", 1)
        assert jobs.submit(s, 1, 1, "answer", "new", 1) == new
        jobs.cancel(s, new, "user")
        last = jobs.submit(s, 1, 1, "answer", "last", 1)
        jobs.complete(s, last, jobs.claim(s, last), "done")
        jobs.submit(s, 1, 1, "answer", "more", 1)
        with pytest.raises(jobs.Conflict):
            jobs.submit(s, 1, 3, "answer", "foreign", 1)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def request_job(sessions, monkeypatch):
    import secrets

    import httpx
    from app.api.protection import name
    from app.db.models import LoginToken
    from app.main import create_app

    monkeypatch.setenv("KH_ORIGIN", "https://test")
    tokens = {i: secrets.token_urlsafe(32) for i in range(1, 6)}
    with sessions.begin() as s:
        s.add_all(LoginToken(token=token, user_id=i) for i, token in tokens.items())
    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as client,
    ):

        def get(uid, jid, suffix=""):
            client.cookies.clear()
            if uid:
                client.cookies.set(name("session"), tokens[uid])
            return client.get(f"/api/jobs/{jid}{suffix}")

        yield get


@pytest.mark.anyio
async def test_28_access(sessions, request_job):
    from app.jobs.lifecycle import submit

    with sessions.begin() as s:
        private = submit(s, 1, 1, "answer", "sensitive", 1)
        shared = submit(s, 1, 2, "overview", "shared")
        upload = submit(s, 1, 2, "import", "upload")
    assert (await request_job(1, private)).json() == {
        "id": private,
        "kind": "answer",
        "state": "queued",
    }
    assert (await request_job(0, private)).status_code == 401
    missing = await request_job(1, "0" * 32)
    assert missing.status_code == 404
    for uid, jid in [
        (2, private),
        (3, private),
        (4, private),
        (5, private),
        (1, upload),
        (3, upload),
        (5, shared),
        (4, shared),
    ]:
        denied = await request_job(uid, jid)
        assert denied.status_code == 404 and denied.content == missing.content
    assert (await request_job(2, upload)).status_code == 200
    assert (await request_job(3, shared)).status_code == 200
    with sessions.begin() as s:
        s.delete(s.get(Membership, (1, 1)))
    assert (await request_job(1, private)).status_code == 404


def test_29_snapshots(sessions):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db.models import Job, RevisionEntry
    from app.domain.revisions import revise, versions
    from app.jobs.lifecycle import submit

    with sessions.begin() as s:
        assert revise(s, 1, [(4, 40), (5, 50)]) == 1
        job = submit(s, 1, 1, "answer", "snapshot", 1)
        guide = submit(s, 1, 2, "overview", "snapshot")
    with pytest.raises(ValueError), sessions.begin() as s:
        revise(s, 1, [(4, 41), (4, 42)])
    with pytest.raises(TypeError, match="immutable revision"), sessions.begin() as s:
        s.get(RevisionEntry, (1, 1, 4)).version_id = 99
    barrier = Barrier(2)

    def advance(pair):
        with sessions.begin() as s:
            barrier.wait(timeout=10)
            return revise(s, 1, [pair])

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(advance, [(4, 41), (5, 51)])) == [2, 3]
    with sessions() as s:
        assert versions(s, 1, 1) == {4: 40, 5: 50}
        assert versions(s, 1, 3) == {4: 41, 5: 51}
        assert s.get(Job, job).revision == s.get(Job, guide).revision == 1
        with pytest.raises(LookupError):
            versions(s, 2, 1)


@pytest.mark.anyio
async def test_30_replay(sessions, request_job):
    from app.jobs.events import append
    from app.jobs.lifecycle import Conflict, claim, complete, submit

    with sessions.begin() as s:
        jid = submit(s, 1, 1, "answer", "events", 1)
        aid = claim(s, jid)
        append(s, jid, aid, "status", "searching")
        append(s, jid, aid, "delta", "甲")

    def read(uid=1, after=0):
        return request_job(uid, jid, f"/events?after={after}")

    first = (await read()).json()
    assert [e["seq"] for e in first] == [1, 2]
    with sessions() as s:
        append(s, jid, aid, "delta", "rolled back")
        s.rollback()
    with sessions.begin() as s:
        append(s, jid, aid, "delta", "乙")
        complete(s, jid, aid, "private-result")
        with pytest.raises(Conflict):
            append(s, jid, aid, "delta", "late")
    assert (await read(after=2)).json() == [
        {"seq": 3, "attempt_id": aid, "kind": "delta", "text": "乙"}
    ]
    assert (await read(after=3)).json() == []
    assert (await read()).json()[:2] == first
    assert (await read(3)).status_code == (await read(2)).status_code == 404
    assert "private-result" not in (await read()).text
    with sessions.begin() as s:
        s.delete(s.get(Membership, (1, 1)))
    assert (await read()).status_code == 404


def test_31_lost_worker(sessions, clean_queue):
    from datetime import timedelta

    from app.db.models import Attempt, Job, Outbox
    from app.jobs import lifecycle as jobs
    from app.jobs.events import append
    from app.jobs.worker import publish
    from phase3_worker import app
    from sqlalchemy import func

    with sessions.begin() as s:
        jid = jobs.submit(s, 1, 1, "answer", "lost", 1)
        s.get(Outbox, jid).sent_at = func.now()
    publish(app, jid, "answer")
    with consumer("answers") as process:
        old = wait_for(sessions, process, jid, "running").attempt_id
    with sessions.begin() as s:
        now = s.scalar(select(func.utc_timestamp()))
        attempt = s.get(Attempt, old)
        attempt.lease_until = now + timedelta(seconds=8)
        jobs.renew(s, jid, old)
        assert attempt.lease_until > now + timedelta(seconds=8)
        attempt.lease_until = now - timedelta(seconds=1)
    with sessions.begin() as s:
        with pytest.raises(jobs.Conflict):
            jobs.complete(s, jid, old, "late")
        with pytest.raises(jobs.Conflict):
            jobs.renew(s, jid, old)
        assert jobs.reap(s) == 1
        assert s.get(Conversation, 1).active_job_id is None
        assert s.get(Attempt, old).reason == "lease_expired"
    with sessions.begin() as s:
        jobs.retry_timeout(s, jid)
        assert s.get(Outbox, jid).sent_at is None
        new = jobs.claim(s, jid)
        assert new != old
        with pytest.raises(jobs.Conflict):
            append(s, jid, old, "delta", "late")
        with pytest.raises(jobs.Conflict):
            jobs.complete(s, jid, old, "late")
        jobs.complete(s, jid, new, "final")
    with sessions.begin() as s:
        assert jobs.reap(s) == 0
        with pytest.raises(jobs.Conflict):
            jobs.retry_timeout(s, jid)
        with pytest.raises(jobs.Conflict):
            jobs.claim(s, jid)
        assert s.get(Job, jid).result_ref == "final"
        hard = jobs.submit(s, 1, 1, "answer", "hard", 1)
        aid = jobs.claim(s, hard)
        s.get(Attempt, aid).deadline = now - timedelta(seconds=1)
        with pytest.raises(jobs.Conflict):
            jobs.renew(s, hard, aid)
        assert jobs.reap(s) == 1
        assert s.get(Job, hard).reason == "hard_timeout"


def test_26_retry_after_worker_exit(sessions):
    from app.jobs.lifecycle import claim, fail, submit
    from app.jobs.outbox import deliver

    sent = []

    def enqueue(jid, kind):
        sent.append(jid)

    with sessions.begin() as s:
        jid = submit(s, 1, 2, "import", "retry")
        assert deliver(s, enqueue, {"import"}) == jid
    with sessions.begin() as s:
        fail(s, jid, claim(s, jid), "transient", retry=True)
    # A new dispatcher must be able to recover even if the worker never sent its retry.
    with sessions.begin() as s:
        assert deliver(s, enqueue, {"import"}) == jid
    assert sent == [jid, jid]


def test_29_sealed_entries(sessions):
    from app.db.models import RevisionEntry
    from app.domain.revisions import revise

    with sessions.begin() as s:
        revise(s, 1, [(4, 40)])
    with pytest.raises(ValueError, match="closed revision"), sessions.begin() as s:
        s.add(RevisionEntry(project_id=1, number=1, document_id=5, version_id=50))


def test_30_purge(sessions):
    from datetime import datetime

    from app.db.models import JobEvent
    from app.jobs.events import append, purge
    from app.jobs.lifecycle import claim, complete, submit

    with sessions.begin() as s:
        jid = submit(s, 1, 1, "answer", "purge", 1)
        aid = claim(s, jid)
        append(s, jid, aid, "status", "working")
        s.flush()
        s.get(JobEvent, (jid, 1)).created_at = datetime(2020, 1, 1)
        assert purge(s) == 0
        complete(s, jid, aid, "done")
        assert purge(s) == 1
