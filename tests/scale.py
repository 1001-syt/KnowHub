"""Explicit scale run against the isolated service pair."""

import json
import os
import time
from pathlib import Path

import pytest
import test_phase6 as qa
from app.db.models import (
    Document,
    Guide,
    Job,
    JobEvent,
    Membership,
    ModelConfiguration,
    Project,
    User,
)
from app.jobs.outbox import deliver
from app.jobs.worker import app, publish
from local_data import isolated_broker
from test_phase3 import consumer

sessions = qa.sessions
api = qa.api
runtime = qa.runtime
anyio_backend = qa.anyio_backend
pytestmark = qa.pytestmark


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_86(api, sessions, runtime, monkeypatch, tmp_path):
    mid = await qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.active = model.verified = True
        s.add_all(
            User(id=i, email=f"user{i}", hashed_password="unused", must_change=False)
            for i in range(6, 21)
        )
        s.flush()
        for i in range(3, 11):
            s.add(Project(id=i, name=f"bench{i}", creator_id=2))
        s.flush()
        for i in range(2, 11):
            s.add(Membership(project_id=i, user_id=2, role="owner"))
        for i in range(6, 21):
            s.add(Membership(project_id=i % 10 + 1, user_id=i, role="member"))
    now = time.perf_counter
    timings = {}

    def dispatch(kind):
        with sessions.begin() as s:
            return deliver(s, lambda j, k: publish(app, j, k), [kind])

    def wait(jid, worker, begin, delta=False):
        row = {}
        while now() - begin < 300:
            assert worker.poll() is None
            with sessions() as s:
                job = s.get(Job, jid)
                if job.state != "queued":
                    row.setdefault("queue", round(now() - begin, 3))
                if delta and s.query(JobEvent).filter_by(job_id=jid, kind="delta").first():
                    row.setdefault("first", round(now() - begin, 3))
                if job.state == "succeeded":
                    row["total"] = round(now() - begin, 3)
                    if delta:
                        assert "first" in row
                    return row
                assert job.state in ("running", "queued"), (job.state, job.reason)
            time.sleep(0.04)
        pytest.fail("timeout")

    with (
        isolated_broker(),
        consumer("documents", "app.jobs.worker:app") as docs,
        consumer("answers", "app.jobs.worker:app") as answers,
    ):
        for pid in range(1, 11):

            async def call(method, path, uid, pid=pid, **kwargs):
                return await api(method, f"/api/projects/{pid}/" + path, uid, **kwargs)

            files = {
                f"部/{i}.md": f"# 资料{i}\n\n天枢 北岸 {pid} 模拟资料 {i}".encode()
                for i in range(100)
            }
            files["部/0.md"] = "背景：天枢 北岸".encode()
            t = now()
            result = await qa.docs.upload(call, files)
            assert result.status_code == 202, result.text[:80]
            accepted = round(now() - t, 3)
            jid = dispatch("import")
            assert jid == result.json()["job_id"]
            imp = wait(jid, docs, t)
            guide_start = now()
            guide_id = dispatch("overview")
            assert guide_id
            if pid == 2:
                pending = []
                for cid in (1, 2):
                    start = now()
                    reply = await api(
                        "POST",
                        f"conversations/{cid}/questions",
                        1,
                        json={"question": "天枢", "request_id": f"q{cid}"},
                    )
                    assert reply.status_code == 202
                    ack = round(now() - start, 3)
                    question = dispatch("answer")
                    assert question == reply.json()["id"]
                    pending.append((question, start, ack))
                timings["answers"] = [
                    dict(accepted=a, **wait(j, answers, t, True)) for j, t, a in pending
                ]
            guide = wait(guide_id, docs, guide_start)
            timings[pid] = {"accepted": accepted, "upload": imp, "guide": guide}
            print(pid, timings[pid], flush=True)
        with sessions() as s:
            assert [s.query(k).count() for k in (User, Project, Document, Guide)] == [
                20,
                10,
                1000,
                10,
            ]
            assert all(p.revision == 100 for p in s.query(Project))
    timings["bytes"] = sum(
        p.stat().st_size for p in (tmp_path / "versions").rglob("*") if p.is_file()
    )
    timings["cpu_logical"] = os.cpu_count()
    (Path(__file__).parent / "reports/scale.json").write_text(json.dumps(timings, indent=2) + "\n")
    print(timings["answers"])
