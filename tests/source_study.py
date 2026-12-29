"""Offline characterization. Explicit isolated acceptance entry only."""

import json
import os
from pathlib import Path
from time import perf_counter

import pytest
import test_source_agent as agent
from app.jobs.worker import app, publish
from local_data import isolated_broker
from self_review import questions
from self_sample import files
from test_phase3 import consumer, wait_for

api = agent.api
sessions = agent.sessions
runtime = agent.runtime
anyio_backend = agent.anyio_backend
pytestmark = agent.pytestmark


def record(name, value):
    data = json.dumps(value, ensure_ascii=False, indent=2)
    if folder := os.getenv("KH_STUDY_DIR"):
        (Path(folder) / (name + ".json")).write_text(data + "\n", encoding="utf8")
    else:
        print(data)


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_173(api, sessions, runtime, monkeypatch, tmp_path):
    from hashlib import sha256

    from app.knowledge.prompt import RULES
    from app.knowledge.source_search import search

    data = files()
    await agent.project(api, sessions, monkeypatch, data)
    rows = []
    log = tmp_path / "source-log"
    with isolated_broker(), consumer("answers", "app.jobs.worker:app") as worker:
        for i, item in enumerate(questions, 1):
            q = item["question"]
            start = perf_counter()
            with sessions() as s:
                hits = search(s, 1, 1, q)["hits"]
            ms = round(1000 * (perf_counter() - start))
            offset = log.stat().st_size if log.exists() else 0
            result = await agent.qa.ask(api, str(i), q)
            assert result.is_success, result.text
            jid = result.json()["id"]
            publish(app, jid, "answer")
            wait_for(sessions, worker, jid, "succeeded")
            snippets = []
            if log.exists():
                for line in log.read_bytes()[offset:].splitlines():
                    for hit in json.loads(line)["rows"]:
                        if "text" in hit:
                            path = hit["path"]
                            raw = b"".join(
                                data[path].splitlines(True)[hit["first"] - 1 : hit["last"]]
                            )
                            assert hit["text"] == raw.decode()
                            snippets.append(hit)

            def spans(items):
                return [[x["path"], x["first"], x["last"]] for x in items]

            coverage = []
            for p, a, b, anchor, _ in item["points"]:

                def found(entries, p=p, a=a, b=b):
                    return any(
                        x["path"] == p and x["first"] <= a and x["last"] >= b for x in entries
                    )

                coverage.append(
                    {
                        "path5": any(x["path"] == p for x in hits),
                        "span5": found(hits),
                        "sent": found(snippets),
                    }
                )
            rows.append(
                {
                    "id": i,
                    "search_ms": ms,
                    "total_ms": round(1000 * (perf_counter() - start)),
                    "top5": spans(hits),
                    "sent": spans(snippets),
                    "coverage": coverage,
                }
            )
    assert len(rows) == 10
    record("source-retrieval", {"prompt": sha256(RULES.encode()).hexdigest(), "rows": rows})


async def test_175(api, sessions, monkeypatch):
    data = files()
    await agent.project(api, sessions, monkeypatch, data)
    jid = (await api("GET", "guide", 1)).json()["task"]
    with isolated_broker(), consumer("documents", "app.jobs.worker:app") as worker:
        publish(app, jid, "overview")
        wait_for(sessions, worker, jid, "succeeded")
    sections = (await api("GET", "guide", 1)).json()["guide"]["content"]
    checked = {}
    for section, items in sections.items():
        checked[section] = []
        for item in items:
            if not item["refs"]:
                assert item["text"] == "现有资料未说明"
            for key in item["refs"]:
                ref = (await api("GET", "/api/jobs/references/" + key, 1)).json()
                p, n = ref["path"], ref["first"]
                assert ref["text"].encode() == data[p].splitlines(True)[n - 1]
                checked[section].append([item["text"], p, n])
    assert {p for _, p, _ in checked["推荐阅读入口"]} == set(data)
    record("guide", checked)


async def test_176(api, sessions, monkeypatch):
    from tracemalloc import get_traced_memory, start, stop

    from app.knowledge.source_search import VOCAB, search

    await agent.project(api, sessions, monkeypatch, files())
    result = {}
    for mode in ("baseline", "vocabulary"):
        if mode == "vocabulary":
            monkeypatch.setitem(VOCAB, "框架", "pyproject toml package json")
            monkeypatch.setitem(VOCAB, "格式", "parse markdown receive files")
        start()
        rows = []
        with sessions() as s:
            for item in questions:
                begin = perf_counter()
                hits = search(s, 1, 1, item["question"])["hits"]
                rows.append(
                    {
                        "ms": round(1000 * (perf_counter() - begin)),
                        "points": [any(x["path"] == p for x in hits) for p, *_ in item["points"]],
                        "top5": [[x["path"], x["first"], x["last"]] for x in hits],
                    }
                )
        result[mode] = {"peak": get_traced_memory()[1], "rows": rows}
        stop()
    record("compare", result)
    assert len(result["baseline"]["rows"]) == len(result["vocabulary"]["rows"]) == 10


def corpus(n):
    result = {}
    for i in range(n):
        suffix = ("py", "ts", "js", "tsx")[i % 4]
        if not i:
            code = "def lighthouse(): return 42"
        elif suffix == "py":
            code = f"def load_{i}(): return {i}"
        else:
            code = f"export function load_{i}() {{return {i}}}"
        if i % 5 == 1:
            code += ("\n" + ("#" if suffix == "py" else "//") + " long source " * 5) * 100
        result[f"modules/{i:04}.{suffix}"] = code.encode()
    return result


def peak(worker):
    if os.name != "nt":
        import resource

        return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    import ctypes

    counters = (ctypes.c_size_t * 12)()
    assert ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(int(worker._handle)), ctypes.byref(counters), ctypes.sizeof(counters)
    )
    return counters[1] // 1024


def batch(sessions, mid, n, worker):
    import time
    from math import ceil
    from statistics import median

    from app.db.models import Answer, Job, JobEvent, Question
    from app.jobs.lifecycle import submit

    with sessions.begin() as s:
        ids = [submit(s, 1, uid, "answer", f"load{n}", uid) for uid in range(10, 10 + n)]
        s.add_all(Question(job_id=jid, text="lighthouse", model_id=mid) for jid in ids)
    begin = perf_counter()
    for jid in ids:
        publish(app, jid, "answer")
    first = {}
    done = {}
    while len(done) < n:
        assert perf_counter() - begin < 120 and worker.poll() is None
        with sessions() as s:
            for (jid,) in s.query(JobEvent.job_id).filter(
                JobEvent.job_id.in_(ids), JobEvent.kind == "delta"
            ):
                first.setdefault(jid, round(1000 * (perf_counter() - begin)))
            for jid, state in s.query(Job.id, Job.state).filter(Job.id.in_(ids)):
                assert state not in ("failed", "cancelled"), (jid, state)
                if state == "succeeded":
                    done.setdefault(jid, round(1000 * (perf_counter() - begin)))
        time.sleep(0.015)
    with sessions() as s:
        assert all("42" in str(s.get(Answer, jid).content) for jid in ids)

    def stats(values):
        items = sorted(values.values())
        return [median(items), items[ceil(len(items) * 0.95) - 1]] if items else None

    return {
        "n": n,
        "first_count": len(first),
        "first": stats(first),
        "complete": stats(done),
        "peak_worker_kib": peak(worker),
        "failed": n - len(done),
    }


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
@pytest.mark.parametrize("size", [5000, 100, 1000])
async def test_177(api, sessions, monkeypatch, runtime, size):
    from app.db.models import (
        Conversation,
        Membership,
        ModelConfiguration,
        SnapshotFile,
        SourceReader,
        User,
    )
    from test_project_import import upload
    from test_snapshots import confirmed
    from test_sources import create

    sid = await create(api)
    data = corpus(size)
    info = {"size": size, "bytes": sum(map(len, data.values())), "each_language": size // 4}
    if size > 1000:
        res = await upload(api, sid, data)
        assert res.status_code == 413 and res.json()["error"]["code"] == "file_count", res.text[
            :200
        ]
        assert (await api("GET", "code")).json() == []
        record("load5000", dict(info, rejected=res.status_code))
        return
    mid = await agent.qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.verified = model.active = True
        users = range(10, 20)
        s.add_all(
            User(id=i, email=f"load{i}", hashed_password="unused", must_change=False) for i in users
        )
        s.flush()
        s.add_all(Membership(project_id=1, user_id=i, role="member") for i in users)
        s.flush()
        s.add_all(Conversation(id=i, project_id=1, user_id=i, title="load") for i in users)
        s.add_all(SourceReader(project_id=1, source_id=sid, user_id=i) for i in users)
    assert (
        await api(
            "PUT",
            f"sources/{sid}/external-policy",
            json={"version": 0, "allowed": ["paths_symbols", "code"]},
        )
    ).is_success
    with isolated_broker(), consumer("documents,answers", "app.jobs.worker:app") as worker:
        for label in ("initial", "update"):
            start = perf_counter()
            if label == "update":
                data["modules/0001.ts"] = b"export function updated(){return 2}"
            bid, rid = await confirmed(api, sid, data)
            publish(app, rid, "source")
            wait_for(sessions, worker, rid, "succeeded", timeout=600)
            res = await api("POST", f"sources/{sid}/stages/{bid}/publish")
            assert res.is_success, res.text
            info[label] = round(perf_counter() - start, 3)
            with sessions() as s:
                reused = sum(
                    r.analysis["reused"] for r in s.query(SnapshotFile).filter_by(request_id=rid)
                )
            assert reused == (size - 1 if label == "update" else 0)
            info["reused"] = reused
            record("load" + str(size), info)
        begin = perf_counter()
        jid = (await api("GET", "guide")).json()["task"]
        publish(app, jid, "overview")
        wait_for(sessions, worker, jid, "succeeded", timeout=180)
        assert (await api("GET", "guide")).json()["state"] == "ready"
        info["guide"] = round(perf_counter() - begin, 3)
        info["batches"] = []
        for n in (2, 5, 10):
            info["batches"].append(batch(sessions, mid, n, worker))
            record("load" + str(size), info)


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_178(api, sessions, monkeypatch, runtime, tmp_path, caplog):
    import asyncio

    from app.db.models import Audit, Job, JobEvent
    from app.jobs import answers, lifecycle
    from app.jobs.failures import Failure
    from test_source_release import publish as release
    from test_sources import create

    sid = await agent.project(
        api, sessions, monkeypatch, {"allowed.py": b"def visibleName(): return 42"}, False
    )
    hidden = await create(api, "KH-REPO-CANARY-149")
    await release(
        api, sessions, hidden, {"blocked.py": b"def hiddenName(): return 'KH-REPO-CANARY-149'"}
    )
    for url in (
        "code",
        "code/search?q=hiddenName",
        "code/definitions?name=hiddenName",
        "code/relations?kind=reference",
    ):
        res = await api("GET", url, 1)
        assert res.is_success and "hiddenName" not in res.text and "blocked.py" not in res.text
    policy = f"sources/{sid}/external-policy"
    version = 0
    for step, allowed in enumerate(([], ["paths_symbols"], ["paths_symbols", "code"])):
        updated = await api("PUT", policy, json={"version": version, "allowed": allowed})
        assert updated.is_success
        version = updated.json()["version"]
        agent.finish(await agent.begin(api, sessions, "visibleName", str(step)), sessions)
        assert (tmp_path / "calls").exists() == (step == 2)
    job = await agent.begin(api, sessions, "天枢等待停止", "running")
    calls = tmp_path / "calls"
    before = calls.stat().st_size
    task = asyncio.create_task(asyncio.to_thread(answers.run, job, job.attempt_id))
    for _ in range(120):
        if calls.stat().st_size > before:
            break
        await asyncio.sleep(0.03)
    assert calls.stat().st_size == before + 1
    assert (await api("PUT", policy, json={"version": version, "allowed": []})).is_success
    with sessions() as s:
        last = s.get(Job, job.id).last_event
    with pytest.raises((Failure, lifecycle.Conflict)):
        await task
    with sessions() as s:
        assert s.get(Job, job.id).state == "cancelled"
        assert (
            not s.query(JobEvent)
            .filter_by(job_id=job.id, kind="delta")
            .filter(JobEvent.seq > last)
            .count()
        )
        assert "KH-REPO-CANARY-149" not in str([vars(a) for a in s.query(Audit)])
    assert calls.stat().st_size == before + 1 and not (tmp_path / "repository-leak").exists()
    assert "KH-REPO-CANARY-149" not in caplog.text
    assert "blocked.py" not in (tmp_path / "source-log").read_text(encoding="utf8")


@pytest.mark.parametrize("trial", [False, True])
async def test_201_compare(api, sessions, monkeypatch, trial):
    from app.db.models import ModelConfiguration
    from reading_study import measure
    from reading_trial import project, prompts
    from test_snapshots import confirmed
    from test_sources import create
    from trial_key import expected

    corpus = project() if trial else files()
    cases = (
        [
            {"question": q, "points": points}
            for (_, q), points in zip(prompts, expected, strict=True)
        ]
        if trial
        else questions
    )
    mid = await agent.qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.active = model.verified = True
    sid = await create(api)
    with isolated_broker(), consumer("documents", "app.jobs.worker:app") as worker:
        bid, rid = await confirmed(api, sid, corpus)
        publish(app, rid, "source")
        wait_for(sessions, worker, rid, "succeeded", timeout=180)
        assert (await api("POST", f"sources/{sid}/stages/{bid}/publish")).is_success
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    assert (
        await api(
            "PUT",
            f"sources/{sid}/external-policy",
            json={"version": 0, "allowed": ["paths_symbols", "code"]},
        )
    ).is_success
    results = []
    for i, item in enumerate(cases, 1):
        result = {}
        modes = ["legacy", "candidate"]
        for mode in modes if i % 2 else reversed(modes):
            job = await agent.begin(api, sessions, item["question"], mode + str(i))
            result[mode] = await measure(api, sessions, job, rid, mode, item, corpus)
        assert result["legacy"]["top5"] == result["candidate"]["top5"]
        results.append(result)
    assert len(results) == 10
    record("depot" if trial else "tuning", results)
