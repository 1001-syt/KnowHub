import json

import pytest
import test_phase6 as qa
from app.db.models import Guide, Job
from app.jobs import lifecycle as jobs
from app.jobs import tools
from app.knowledge import guide
from app.knowledge.citations import Registry

api = qa.api
sessions = qa.sessions
anyio_backend = qa.anyio_backend
runtime = qa.runtime
pytestmark = qa.pytestmark


def claim(s):
    job = (
        s.query(Job)
        .filter_by(kind="overview", state="queued")
        .order_by(Job.revision.desc())
        .first()
    )
    jobs.claim(s, job.id)
    return job


def save(s, job, mid):
    ctx = tools.scope(job)
    reg = Registry(job)
    key = reg.offer(tools.read(s, ctx, "search_project_documents", {"query": "天枢"}))[0]["id"]
    data = {n: [{"text": "现有资料未说明", "refs": []}] for n in guide.SECTIONS}
    data["背景"] = [{"text": "天枢", "refs": [key]}]
    guide.save(s, ctx, reg, mid, json.dumps(data))


async def test_66_structure(api, sessions, monkeypatch):
    with sessions.begin() as s:
        jobs.submit(s, 1, 2, "overview", "empty")
        job = claim(s)
        with pytest.raises(jobs.Conflict):
            guide.save(s, tools.scope(job), Registry(job), 1, "{}")
        jobs.cancel(s, job.id, "empty")
    mid = await qa.setup(api, sessions, monkeypatch)
    with sessions.begin() as s:
        job = claim(s)
        for data in [{}, {k: [{"text": "x", "refs": ["fake"]}] for k in guide.SECTIONS}]:
            with pytest.raises(ValueError):
                guide.save(s, tools.scope(job), Registry(job), mid, json.dumps(data))
        save(s, job, mid)
    with sessions() as s:
        g = s.query(Guide).one()
        assert (
            g.model_id == mid and g.generated_at and g.prompt and g.uploaded_at and g.revision == 1
        )
        assert len(g.content) == 6 and g.content["进展"][0]["text"] == "现有资料未说明"


async def test_67_points(api, sessions):
    from app.db.models import Chunk, Point
    from app.knowledge.points import collect

    await qa.docs.imported(
        api,
        sessions,
        {
            "a.md": ("# 前言\n" + "文" * 4500 + "\n\n# 其他\n罕见结论 海鸥").encode(),
            "b.md": "低频词".encode(),
        },
    )
    with sessions.begin() as s:
        ctx = tools.scope(claim(s))
    assert collect(sessions, ctx, limit=2, once=True) is None
    with sessions() as s:
        assert s.query(Point).count() == 2
    rows = collect(sessions, ctx, limit=2)
    assert "罕见结论" in str(rows) and "低频词" in str(rows)
    assert rows == collect(sessions, ctx)
    with sessions() as s:
        assert s.query(Point).count() == s.query(Chunk).count() == len(rows)
        assert all(r["sources"] for r in rows)


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
@pytest.mark.parametrize(
    "sample",
    [
        "背景：减少排队\n目标：五分钟\n进展：2026-01-01 完成\n决策：分组",
        "背景：天枢",
        "进展：北岸\n进展：南岸",
        "进展：已启动",
    ],
)
async def test_68_summary(api, sessions, monkeypatch, runtime, sample):
    from app.db.models import Chunk, Evidence
    from app.jobs.guides import summarize

    mid = await qa.configure(api, monkeypatch)
    from app.db.models import ModelConfiguration

    with sessions.begin() as s:
        s.get(ModelConfiguration, mid).verified = True
    await qa.docs.imported(api, sessions, {"a.md": sample.encode()})
    with sessions.begin() as s:
        job = claim(s)
    summarize(job, mid)
    with sessions() as s:
        data = s.query(Guide).one().content
        for section, items in data.items():
            for item in items:
                if not item["refs"]:
                    assert "未说明" in item["text"]
                for ref in item["refs"]:
                    evidence = s.get(Evidence, ref)
                    src = s.get(Chunk, (evidence.version_id, evidence.position))
                    assert item["text"] in src.body or section == "阅读顺序"
        for line in sample.splitlines():
            assert line.split("：")[1] in str(data)
        assert "负责人" not in str(data) and "动机" not in str(data)
        if "南岸" in sample:
            assert len(data["缺口与冲突"]) == 2
        if "已启动" in sample:
            assert "未说明业务日期" in str(data)


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_69_cache(api, sessions, monkeypatch, runtime, tmp_path):
    import asyncio

    from app.db.models import ModelConfiguration
    from app.jobs.outbox import deliver
    from app.jobs.worker import HANDLERS, app, publish
    from local_data import isolated_broker
    from test_phase3 import consumer, wait_for

    mid = await qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        m = s.get(ModelConfiguration, mid)
        m.verified = m.active = True
    await qa.docs.imported(
        api, sessions, {"a.md": "背景：北岸".encode(), "b.md": "目标：天枢".encode()}
    )
    with isolated_broker(), consumer("documents", "app.jobs.worker:app") as worker:
        with sessions.begin() as s:
            jid = deliver(s, lambda j, k: publish(app, j, k), HANDLERS)
            assert s.query(Job).filter_by(kind="overview").count() == 1
        wait_for(sessions, worker, jid, "succeeded")
        r = await asyncio.gather(*(api("GET", "guide", u) for u in (1, 2, 3)))
        assert all(x.json()["guide"]["revision"] == 2 for x in r)
        assert (tmp_path / "calls").read_bytes() == b"1"
    await qa.docs.imported(api, sessions, {"b.md": "替换".encode()})
    with sessions.begin() as s:
        job = claim(s)
        jobs.fail(s, job.id, job.attempt_id, "network")
    assert (await api("POST", "guide/retry", 1)).status_code == 403
    assert (await api("POST", "guide/retry", 2)).status_code == 202
    assert (await api("POST", "guide/retry", 2)).status_code == 409


async def test_70_stale(api, sessions, monkeypatch):
    mid = await qa.setup(api, sessions, monkeypatch)
    with sessions.begin() as s:
        save(s, claim(s), mid)
    await qa.docs.imported(api, sessions, {"b.md": "天枢 新址".encode()})
    with sessions.begin() as s:
        slow = claim(s)
    stale = (await api("GET", "guide", 1)).json()
    assert stale["stale"] and stale["state"] == "generating" and stale["guide"]["revision"] == 1
    await qa.docs.imported(api, sessions, {"b.md": "天枢 再次替换".encode()})
    with sessions.begin() as s:
        save(s, claim(s), mid)
    with sessions.begin() as s, pytest.raises(jobs.Conflict):
        save(s, slow, mid)
    now = (await api("GET", "guide", 1)).json()
    assert now["guide"]["revision"] == 3 and not now["stale"]
    await qa.docs.imported(api, sessions, {"b.md": "天枢 更新".encode()})
    with sessions.begin() as s:
        job = claim(s)
        jobs.fail(s, job.id, job.attempt_id, "network")
    status = (await api("GET", "guide", 1)).json()
    assert status["state"] == "failed" and status["stale"]
    did = (await api("GET", "documents")).json()[0]["id"]
    assert (await api("DELETE", f"documents/{did}?version=1")).status_code == 204
    assert (await api("GET", "guide", 1)).json()["guide"] is None
    assert (await api("GET", "guide", 5)).status_code == 403


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_68_reduce(api, sessions, runtime, monkeypatch, tmp_path):
    from app.jobs.guides import summarize

    mid = await qa.setup(api, sessions, monkeypatch)
    await qa.docs.imported(
        api,
        sessions,
        {"long.md": ("背景：长文开始\n\n" + "填" * 65000 + "\n\n# 末章\n目标：海鸥").encode()},
    )
    with sessions.begin() as s:
        job = claim(s)
    summarize(job, mid)
    with sessions() as s:
        guide_data = s.query(Guide).one().content
        assert "海鸥" in str(guide_data["目标"]) and "长文开始" in str(guide_data["背景"])
        assert len((tmp_path / "calls").read_bytes()) >= 3
