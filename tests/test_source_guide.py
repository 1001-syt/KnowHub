"""Static evidence only. Nothing from the sample is executed."""

import pytest
import test_phase6 as documents
import test_source_agent as qa
from test_source_release import publish


def test_144_entries():
    from app.knowledge.source_guide import entries

    samples = {
        "web/package.json": '{"scripts":{\n"start":"next start"}}',
        "api/main.py": "# setup\napp = FastAPI()",
        "jobs/Procfile": "worker: celery -A jobs worker",
        "examples/demo.py": "app = FastAPI()",
        "Dockerfile": 'FROM python\nCMD ["uvicorn","api.main:app"]',
    }
    found = {p: entries(p, body)[0] for p, body in samples.items()}
    assert [v["role"] for v in found.values()] == ["前端", "后端", "后台任务", "后端", "后端"]
    assert [v["line"] for v in found.values()] == [2, 2, 1, 1, 2]
    assert all(found[p]["confirmed"] for p in ("web/package.json", "jobs/Procfile", "Dockerfile"))
    assert not found["examples/demo.py"]["confirmed"]
    assert not found["api/main.py"]["confirmed"]
    assert not entries("fake.py", "# app = FastAPI()")


def test_145_module():
    from app.knowledge.source_guide import describe

    path = "payments/mail.py"
    body = "def send():\n    return smtp.send_message(message)"
    symbols = [{"name": "send", "first": 1, "last": 2}]
    info = describe(path, body, symbols, True)
    assert info["module"] == "payments"
    assert any("smtp.send_message" in x["text"] and x["line"] == 2 for x in info["facts"])
    assert "支付" not in str(info)
    local = describe(path, body, symbols, False)
    assert "send" in str(local) and "smtp" not in str(local)
    assert describe("unknown/empty.py", "", [], True)["gaps"]
    assert "推测" in str(describe("a/test_gate.py", "pass", [], True)["hints"])
    assert "发送邮件" in str(describe("payments/README.md", "# 发送邮件", [], True))


api = qa.api
sessions = qa.sessions
anyio_backend = qa.anyio_backend


@pytest.mark.anyio
@qa.pytestmark[0]
async def test_146_route(api, sessions, monkeypatch):
    files = {
        "web/package.json": b'{"scripts":{"start":"next start"},"dependencies":{"next":"15"}}',
        "src/core.py": b"def calc(): return 7",
        "tests/test_calc.py": b"def test_calc(): assert calc()==7",
    }
    await qa.project(api, sessions, monkeypatch, files)
    guide = (await ready(api, sessions, 1))["content"]
    assert len(guide) == 9 and "未说明" in str(guide["背景"] + guide["目标"])
    route = guide["推荐阅读入口"]
    assert len(route) == 3
    for row, path in zip(route, files, strict=True):
        assert row["text"] and len(row["refs"]) == 1
        ref = (await api("GET", "/api/jobs/references/" + row["refs"][0], 1)).json()
        assert ref["path"] == path and ref["text"].encode() == files[path]
    assert "next" in str(guide["技术栈"])


async def ready(api, sessions, uid):
    from app.db.models import Job
    from app.jobs import guides, lifecycle

    data = (await api("GET", "guide", uid)).json()
    if data["state"] == "generating":
        with sessions.begin() as s:
            job = s.get(Job, data["task"])
            aid = lifecycle.claim(s, job.id)
        guides.run(job, aid)
        data = (await api("GET", "guide", uid)).json()
    assert data["state"] == "ready", data
    return data["guide"]


@pytest.mark.anyio
@qa.pytestmark[0]
async def test_147_scope(api, sessions, monkeypatch):
    from app.db.models import ModelConfiguration
    from app.knowledge import guide_cache
    from test_sources import create

    a = await qa.project(api, sessions, monkeypatch, {"restricted.py": b"def secret(): return 9"})
    b = await create(api, "public")
    await publish(api, sessions, b, {"pub.py": b"def common(): return 0"})
    for uid in (1, 3):
        await api("PUT", f"sources/{b}/readers/{uid}")
    initial = (await api("GET", "guide", 2)).json()
    assert initial["task"] == (await api("GET", "guide", 1)).json()["task"]
    first = await ready(api, sessions, 1)
    assert first == await ready(api, sessions, 2)
    key = next(r["refs"][0] for r in first["content"]["项目结构"] if "secret" in r["text"])
    url = "/api/jobs/references/" + key
    assert (await api("GET", url, 1)).status_code == 200
    limited = await ready(api, sessions, 3)
    assert "secret" not in str(limited) and "common" in str(limited)
    assert (await api("GET", url, 3)).status_code == 404
    await api("DELETE", f"sources/{a}/readers/1")
    assert limited == await ready(api, sessions, 1)
    assert (await api("GET", url, 1)).status_code == 404
    for step in ("policy", "prompt", "model"):
        if step == "policy":
            await api("PUT", f"sources/{a}/external-policy", json={"version": 1, "allowed": []})
        elif step == "prompt":
            monkeypatch.setattr(guide_cache, "VERSION", "example-v3")
        else:
            with sessions.begin() as s:
                s.query(ModelConfiguration).one().active = None
        assert (await api("GET", url, 2)).status_code == 404
        new = await ready(api, sessions, 2)
        assert new["scope"] != first["scope"]
        first = new
        key = next(r["refs"][0] for r in first["content"]["项目结构"] if "secret" in r["text"])
        url = "/api/jobs/references/" + key
    await publish(api, sessions, b, {"pub.py": b"def common(): return 1"})
    assert (await api("GET", "guide", 2)).json()["stale"]
    await publish(api, sessions, a, {"new.py": b"pass"}, ["restricted.py"])
    assert (await api("GET", "guide", 2)).json()["guide"] is None
    assert (await api("GET", url, 2)).status_code == 404


def test_147_storage():
    from app.db.models import Base

    table = Base.metadata.tables["source_guides"]
    assert set(table.primary_key.columns.keys()) == {"project_id", "revision", "scope"}


@pytest.mark.anyio
@qa.pytestmark[0]
async def test_147_retry(api, sessions, monkeypatch):
    from app.jobs import lifecycle

    await qa.project(api, sessions, monkeypatch, {"main.py": b"pass"})
    task = (await api("GET", "guide", 2)).json()["task"]
    with sessions.begin() as s:
        aid = lifecycle.claim(s, task)
        lifecycle.fail(s, task, aid, "network")
    assert (await api("POST", "guide/retry", 1)).status_code == 403
    new = await api("POST", "guide/retry", 2)
    assert new.status_code == 202 and new.json()["id"] != task
    assert (await api("POST", "guide/retry", 2)).status_code == 409
    assert await ready(api, sessions, 1)


@pytest.mark.anyio
@qa.pytestmark[0]
async def test_148_resume(api, sessions, monkeypatch):
    from app.db.models import Job
    from app.jobs import guides, lifecycle
    from app.knowledge import guide_cache

    files = {
        "a/b/c/d/e/core.py": b"def deepFact(): return 884",
        "long/code.py": b"\n" * 3000 + b"def endFact(): return 992",
        "bad/partial.py": b"def ok(): pass\ndef bad(",
        "notes/a.md": "目标：蓝色".encode(),
        "notes/b.md": "目标：绿色".encode(),
        "blank/empty.py": b"# empty",
    }
    await qa.project(api, sessions, monkeypatch, files)
    task = (await api("GET", "guide", 1)).json()["task"]
    with sessions.begin() as s:
        aid = lifecycle.claim(s, task)
        job = s.get(Job, task)
    assert guide_cache.collect(sessions, job, limit=2, once=True) is None
    with sessions.begin() as s:
        lifecycle.fail(s, task, aid, "network", retry=True)
        aid = lifecycle.claim(s, task)
        job = s.get(Job, task)
    guides.run(job, aid)
    data = await ready(api, sessions, 1)
    assert data == await ready(api, sessions, 2)
    assert {m["module"] for m in data["coverage"]} == {"a/b/c/d/e", "long", "bad", "notes", "blank"}
    assert all(m["refs"] for m in data["coverage"])
    gaps = str(data["content"]["缺口与冲突"])
    assert all(word in gaps for word in ("未解析", "没有可确认", "冲突", "蓝色", "绿色"))
    for name, line in (("deepFact", 1), ("endFact", 3001)):
        rows = [r for r in data["content"]["项目结构"] if name in r["text"]]
        assert len(rows) == 1
        ref = (await api("GET", "/api/jobs/references/" + rows[0]["refs"][0], 1)).json()
        assert ref["first"] == line and name in ref["text"]


@pytest.mark.anyio
@qa.pytestmark[0]
async def test_147_document_model(api, sessions, monkeypatch):
    import test_phase7 as docs
    from app.db.models import Job, ModelConfiguration
    from app.jobs import lifecycle

    mid = await documents.setup(api, sessions, monkeypatch)
    with sessions.begin() as s:
        docs.save(s, docs.claim(s), mid)
    data = (await api("GET", "guide", 1)).json()
    assert data["guide"]["model_id"] == mid
    ref = data["guide"]["content"]["背景"][0]["refs"][0]
    second = await documents.configure(api, monkeypatch)
    with sessions.begin() as s:
        s.get(ModelConfiguration, mid).active = None
        s.flush()
        cfg = s.get(ModelConfiguration, second)
        cfg.active = cfg.verified = True
    assert (await api("GET", "/api/jobs/references/" + ref, 1)).status_code == 404
    for uid in (1, 2):
        assert (await api("GET", "guide", uid)).json()["guide"] is None
    with sessions.begin() as s:
        job = s.query(Job).filter_by(kind="overview", state="queued").one()
        lifecycle.claim(s, job.id)
        docs.save(s, job, second)
    assert (await api("GET", "guide", 1)).json()["guide"]["model_id"] == second
