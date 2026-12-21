"""Dedicated stopped test broker, temporary AOF and process-level fault injection."""

import asyncio
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta

import httpx
import pytest
import redis
import test_phase6 as qa
from app.db.models import Answer, Attempt, Outbox
from app.jobs import lifecycle, outbox
from local_data import settings
from phase2_web import ROOT, server
from test_phase3 import consumer, wait_for

sessions = qa.sessions
api = qa.api
anyio_backend = qa.anyio_backend
pytestmark = qa.pytestmark


@contextmanager
def temporary_redis(folder):
    port = settings("test")["redis_port"]
    password = os.environ["KH_TEST_REDIS_PASSWORD"]
    with subprocess.Popen(
        [os.environ["KH_REDIS_TEST_BIN"], "-"],
        cwd=folder,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
    ) as p:
        try:
            p.stdin.write(
                f"bind 127.0.0.1\nport {port}\nappendonly yes\nrequirepass {password}\n".encode()
            )
            p.stdin.close()
            client = redis.Redis(host="127.0.0.1", port=port, db=3, password=password)
            for _ in range(100):
                assert p.poll() is None
                try:
                    if client.ping():
                        break
                except redis.ConnectionError:
                    time.sleep(0.1)
            assert p.poll() is None and client.ping()
            yield client
        finally:
            p.terminate()
            p.wait(timeout=10)


@pytest.mark.skipif(not os.getenv("KH_REDIS_TEST_BIN"), reason="dedicated stopped broker required")
async def test_83_restarts(api, sessions, tmp_path, monkeypatch):
    import secrets

    from app.jobs import bridge, tools
    from app.jobs.worker import app, publish

    await qa.setup(api, sessions, monkeypatch)
    for k in ("KH_SERVICE_KEY", "KH_EXECUTION_KEY"):
        monkeypatch.setenv(k, secrets.token_hex(32))

    def node():
        return subprocess.Popen(
            ["node", "agent-runtime/test/offline.mjs"],
            cwd=ROOT,
            env={k: os.environ[k] for k in ("SystemRoot", "KH_SERVICE_KEY", "KH_EXECUTION_KEY")}
            | {
                "KH_TEST_DIR": str(tmp_path),
                "PORT": os.getenv("KH_RUNTIME_PORT", "0"),
                "KH_WEB_FIXTURE": "1",
            },
            stdout=subprocess.PIPE,
            text=True,
        )

    def service():
        return server(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--port",
                "18383",
                "--app-dir",
                str(ROOT / "backend"),
            ],
            os.environ.copy(),
            "http://127.0.0.1:18383/health/live",
            subprocess.DEVNULL,
        )

    with temporary_redis(tmp_path), node() as first:
        try:
            port = first.stdout.readline().strip().split(":")[-1]
            monkeypatch.setenv("KH_RUNTIME_PORT", port)
            with service():
                jid = (await qa.ask(api, "lost", "天枢等待停止")).json()["id"]
                with consumer("answers", "app.jobs.worker:app") as worker:
                    publish(app, jid, "answer")
                    old = wait_for(sessions, worker, jid, "running")
                    for _ in range(100):
                        if (tmp_path / "calls").exists():
                            break
                        await asyncio.sleep(0.1)
                    assert (tmp_path / "calls").exists()
        finally:
            first.terminate()
    with sessions.begin() as s:
        s.get(Attempt, old.attempt_id).lease_until = lifecycle.now(s) - timedelta(seconds=1)
    with sessions.begin() as s:
        assert lifecycle.reap(s) == 1
        with pytest.raises(lifecycle.Conflict):
            lifecycle.complete(s, jid, old.attempt_id, "late")
    with pytest.raises(httpx.ConnectError):
        bridge.exchange(
            httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False), tools.scope(old), {}
        )
    with temporary_redis(tmp_path) as client, service(), node() as second:
        try:
            assert second.stdout.readline().strip().endswith(":" + port)
            assert (
                await asyncio.to_thread(
                    httpx.get, "http://127.0.0.1:18383/api/jobs/" + jid, trust_env=False
                )
            ).status_code == 401
            new = (await qa.ask(api, "recover")).json()["id"]
            with sessions.begin() as s:
                assert outbox.deliver(s, lambda j, k: publish(app, j, k), ["answer"]) == new
            assert client.lpop("answers")
            with sessions.begin() as s:
                assert outbox.reconcile(s) == 0
                s.get(Outbox, new).sent_at = lifecycle.now(s) - timedelta(hours=1)
            with sessions.begin() as s:
                assert outbox.reconcile(s) == 1
                assert outbox.deliver(s, lambda j, k: publish(app, j, k), ["answer"]) == new
            publish(app, new, "answer")
            with consumer("answers", "app.jobs.worker:app") as worker:
                assert wait_for(sessions, worker, new, "succeeded").attempts == 1
            with sessions.begin() as s:
                assert s.query(Answer).count() == 1 and outbox.reconcile(s) == 0
                missing = lifecycle.submit(s, 1, 2, "import", "missing")
                s.delete(s.get(Outbox, missing))
            with sessions.begin() as s:
                assert outbox.reconcile(s) == 1 and s.get(Outbox, missing).sent_at is None
            await qa.docs.imported(api, sessions, {"a.md": b"replacement"})
            with sessions.begin() as s, pytest.raises(lifecycle.Conflict):
                lifecycle.retry_timeout(s, jid)
        finally:
            second.terminate()
