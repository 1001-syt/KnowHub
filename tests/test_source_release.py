"""Phase 15, disposable MySQL and independent private originals."""

import pytest
import test_snapshots as snapshots
from app.db.models import SourceRequest
from test_snapshots import build, confirmed
from test_sources import create

api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


async def test_126_index(api, sessions, monkeypatch):
    from app.db.models import SourceHit
    from app.knowledge import source_index
    from sqlalchemy import select

    sid = await create(api)
    files = {
        "src/gate.py": "# 用户登录\ndef createLogin_token(): return 77".encode(),
        "README.md": b"# Welcome\nHello",
    }
    _, rid = await confirmed(api, sid, files)
    build(sessions, rid)
    with sessions() as s:
        from sqlalchemy.dialects.mysql import match

        full = match(
            SourceHit.path,
            SourceHit.name,
            SourceHit.terms,
            SourceHit.notes,
            SourceHit.body,
            against="用户登录",
        ).in_natural_language_mode()
        assert (
            s.scalar(select(SourceHit.path).where(SourceHit.snapshot_id == rid, full).limit(1))
            == "src/gate.py"
        )
        for field, word in [
            ("name", "createLogin_token"),
            ("terms", "login"),
            ("terms", "token"),
            ("notes", "用户登录"),
            ("path", "gate.py"),
            ("body", "77"),
            ("body", "Welcome"),
        ]:
            row = s.scalar(
                select(SourceHit).where(
                    SourceHit.snapshot_id == rid, getattr(SourceHit, field).contains(word)
                )
            )
            assert row and row.path == ("README.md" if word == "Welcome" else "src/gate.py")
    _, broken = await confirmed(api, sid, files)

    def fail(*args):
        raise RuntimeError("index failure")

    monkeypatch.setattr(source_index, "index_file", fail)
    with pytest.raises(RuntimeError):
        build(sessions, broken)
    with sessions() as s:
        assert s.get(SourceRequest, broken).state != "candidate"


async def candidate(api, sessions, sid, files, remove=()):
    from app.db.models import Job
    from app.jobs import lifecycle
    from app.jobs.source_import import process

    bid, rid = await confirmed(api, sid, files, remove)
    with sessions.begin() as s:
        aid = lifecycle.claim(s, rid)
        job = s.get(Job, rid)
    process(job, aid, sessions)
    return f"sources/{sid}/stages/{bid}/publish", rid


async def publish(api, sessions, sid, files, remove=()):
    url, rid = await candidate(api, sessions, sid, files, remove)
    response = await api("POST", url)
    assert response.status_code == 200, response.text
    return rid


async def test_127_atomic(api, sessions, monkeypatch):
    from app.db.models import Job, Project, Revision, Source, SourceHit
    from app.jobs.stage_cleanup import collect
    from app.knowledge import source_release

    sid = await create(api)
    old = await publish(api, sessions, sid, {"a.py": b"old"})
    files = {"a.py": b"new", "b.py": b"second"}
    url, new = await candidate(api, sessions, sid, files)
    stale, _ = await candidate(api, sessions, sid, {"a.py": b"later"})
    with sessions.begin() as s:
        collect(s)
    assert (await api("POST", url, 1)).status_code == 403
    for point in ("revise", "register"):

        def fail(*args, **kw):
            with sessions() as other:
                assert other.get(Source, sid).comparison["ref"] == old
            raise ValueError("fault")

        with monkeypatch.context() as m:
            m.setattr(source_release, point, fail)
            assert (await api("POST", url)).status_code == 409
        with sessions() as s:
            assert s.get(Project, 1).revision == 1
            assert s.get(Source, sid).comparison["ref"] == old
    assert (await api("POST", url)).status_code == 200
    assert (await api("POST", stale)).status_code == 409
    await publish(api, sessions, sid, files)
    with sessions() as s:
        assert s.get(Project, 1).revision == 2
        assert s.get(Revision, (1, 2)).snapshots == {str(sid): new}
        assert s.get(Revision, (1, 2)).source_pending
        assert not s.query(Job).filter_by(kind="overview").count()
        assert s.get(Source, sid).comparison["ref"] == new
    bad, rid = await candidate(api, sessions, sid, {"a.py": b"bad"})
    with sessions.begin() as s:
        s.query(SourceHit).filter_by(snapshot_id=rid).delete()
    assert (await api("POST", bad)).status_code == 409


async def test_128_removal(api, sessions):
    from app.db.models import Project, Revision, SourceHit
    from app.knowledge.snapshots import manifest
    from app.knowledge.source_query import visible_hits
    from app.knowledge.source_versions import read_version
    from test_phase4 import imported

    first, second = await create(api), await create(api, "另一来源")
    await imported(api, sessions, {"keep.md": b"manual", "change.md": b"before"})
    original = {"old.py": b"def removed(): pass", "keep.py": b"pass"}
    old = await publish(api, sessions, first, original)
    other = await publish(api, sessions, second, {"old.py": b"def other(): pass"})
    url, new = await candidate(api, sessions, first, {"new.py": b"pass"}, ["old.py"])
    await imported(api, sessions, {"change.md": b"after"})
    assert (await api("POST", url)).status_code == 200
    await imported(api, sessions, {"change.md": b"again"})
    assert {r["path"] for r in (await api("GET", "documents")).json()} == {"keep.md", "change.md"}
    with sessions() as s:
        assert s.get(Revision, (1, s.get(Project, 1).revision)).snapshots == {
            str(first): new,
            str(second): other,
        }
        hits = s.scalars(visible_hits(s, 1, 2).where(SourceHit.kind == "definition")).all()
        assert [(h.name, h.path) for h in hits] == [("other", "old.py")]
        assert "keep.py" in manifest(s, new)
        assert read_version(manifest(s, old)["old.py"]) == original["old.py"]


async def test_129_visibility(api, sessions):
    sid = await create(api)
    assert (await api("GET", "guide", 1)).json()["state"] == "empty"
    await publish(api, sessions, sid, {"private.py": b"def ok(): pass\ndef bad("})
    assert (await api("PUT", f"sources/{sid}/readers/1")).status_code == 204
    for uid, allowed in [(1, True), (2, True), (3, False)]:
        data = (await api("GET", "code", uid)).json()
        status = (await api("GET", "/api/projects", uid)).json()[0]["status"]
        assert status == ("ready" if allowed else "no_documents")
        assert (await api("GET", "guide", uid)).json()["state"] == (
            "generating" if allowed else "empty"
        )
        if allowed:
            assert data[0]["tree"]["languages"] == {"python": 1}
            assert data[0]["tree"]["entries"][0]["analysis"]["status"] == "partial"
        else:
            assert data == []
    body = {"request_id": "test", "question": "who"}
    assert (await api("POST", "conversations/1/questions", 1, json=body)).status_code == 503
    assert (await api("DELETE", f"sources/{sid}/readers/1")).status_code == 204
    assert (await api("POST", "conversations/1/questions", 1, json=body)).status_code == 409
    from test_phase4 import imported

    await imported(api, sessions, {"manual.md": b"hello"})
    assert (await api("GET", "guide", 1)).json()["state"] == "generating"


async def test_130_definitions(api, sessions):
    first, second = await create(api), await create(api, "另一来源")
    files = {
        "auth.py": b"class A:\n def login(self): pass\nclass B:\n def login(self): return 1",
        "other.py": b"def login(): pass",
    }
    await publish(api, sessions, first, files)
    await publish(api, sessions, second, {"auth.py": b"def login(): return 2"})

    async def other_project(method, path, uid=5, **kwargs):
        path = path if path.startswith("/api/") else "/api/projects/2/" + path
        return await api(method, path, 5, **kwargs)

    foreign = await create(api, "异项目", pid=2, uid=5)
    await publish(other_project, sessions, foreign, {"auth.py": b"def login(): return 999"})

    async def locate(**kw):
        return (await api("GET", "code/definitions", params=dict(name="login", **kw))).json()

    assert len(await locate()) == 4
    assert len(await locate(source_id=second)) == 1
    assert len(await locate(path="auth.py")) == 3
    found = await locate(owner="B")
    assert [(r["path"], r["first"], r["last"]) for r in found] == [("auth.py", 4, 4)]
    assert (await api("GET", "code/definitions?name=login", 1)).json() == []
    assert (await api("GET", "code/definitions?name=LOGIN")).json() == []
    other = (await api("GET", "/api/projects/2/code/definitions?name=login", 5)).json()
    assert len(other) == 1 and other[0]["source_id"] == foreign
    assert await locate(source_id=foreign) == []
    await publish(api, sessions, second, {"auth.py": b"def logout(): pass"})
    assert await locate(source_id=second) == []


async def test_131_ranking(api, sessions):
    sid = await create(api)
    data = {
        "auth.py": "# 用户登录\ndef loginUser(): return True",
        "documents.py": "# 文档替换\ndef replace_document(): return True",
        "jobs.py": "# 终止任务\ndef cancelTask(): return True",
        "notes.py": "# 用户登录和任务取消，文档替换\npass",
        "test.py": "loginUser()\ncancelTask()\nreplace_document()",
    }
    await publish(api, sessions, sid, {k: v.encode() for k, v in data.items()})
    for query, target in [
        ("用户在哪里登录", "auth.py"),
        ("如何替换文档", "documents.py"),
        ("怎么取消任务", "jobs.py"),
    ]:
        result = (await api("GET", "code/search", params={"q": query})).json()
        hits = result["hits"]
        print(query, [(r["path"], r["first"], r["last"]) for r in hits])
        assert hits[0]["path"] == target and hits[0]["first"] == 2 and len(hits) <= 5
    assert (await api("GET", "code/search?q=cancelTask")).json()["hits"][0][
        "symbol"
    ] == "cancelTask"
    assert (await api("GET", "code/search?q=火星移民")).json() == {"hits": [], "reason": "no_match"}
    assert (await api("GET", "code/search?q=login", 1)).json() == {"hits": [], "reason": "no_match"}


async def test_132_ranges(api, sessions):
    sid = await create(api)
    data = "".join(f"# 中文 {n}\r\n" for n in range(1, 71)) + "pass"
    rid = await publish(api, sessions, sid, {"a.py": data.encode(), "huge.py": b"#" + b"x" * 17000})
    entries = (await api("GET", "code")).json()[0]["tree"]["entries"]
    body = {"snapshot_id": rid, "version_id": entries[0]["version_id"], "first": 1, "last": 1}
    for first, last in [(1, 1), (71, 71), (58, 65)]:
        r = await api("POST", "code/read", json=dict(body, first=first, last=last))
        assert r.json()["text"] == "".join(data.splitlines(True)[first - 1 : last])
    for changes in [
        {"first": 0},
        {"first": 2},
        {"last": 100},
        {"first": 72, "last": 72},
        {"version_id": entries[1]["version_id"]},
        {"path": "C:/file"},
        {"first": True},
    ]:
        assert (await api("POST", "code/read", json={**body, **changes})).status_code == 422
    assert (await api("POST", "code/read", 1, json=body)).status_code == 404
    assert (await api("POST", "/api/projects/2/code/read", 5, json=body)).status_code == 404
    await publish(api, sessions, sid, {"a.py": b"changed"})
    assert (await api("POST", "code/read", json=body)).status_code == 404


async def test_133_evidence(api, sessions):
    import json

    from app.db.models import Answer, FileVersion, SourceEvidence
    from app.jobs import answers, tools
    from app.knowledge.citations import Registry
    from app.knowledge.source_read import excerpt
    from test_phase6 import start

    sid = await create(api)
    data = "def login():\r\n    return '中文🙂'\r\n".encode()
    rid = await publish(api, sessions, sid, {"a.py": data})
    await api("PUT", f"sources/{sid}/readers/1")
    version = (await api("GET", "code", 1)).json()[0]["tree"]["entries"][0]["version_id"]
    with sessions.begin() as s:
        ctx = start(s)
        registry = Registry(tools.guard(s, ctx))
        result = registry.offer_source(s, rid, version, 1, 2)
        key = result["id"]
        assert result["text"].encode() == data
        assert result["symbol"] == "login"
    raw = json.dumps([{"text": "中文", "refs": [key]}])
    for field, bad in [
        ("version_id", version + 1),
        ("last", 1),
        ("source_id", sid + 1),
        ("attempt_id", "0" * 32),
        ("path", "other.py"),
        ("snapshot_id", "0" * 32),
        ("commit_sha", "a" * 40),
        ("end", 0),
    ]:
        original = registry.items[key][field]
        registry.items[key][field] = bad
        with pytest.raises(ValueError), sessions.begin() as s:
            answers.publish(s, ctx, registry, raw)
        registry.items[key][field] = original
        with sessions() as s:
            assert not s.get(Answer, ctx["run_id"])
    with sessions.begin() as s:
        answers.publish(s, ctx, registry, raw)
    with sessions() as s:
        ref = s.get(SourceEvidence, key)
        assert ref.attempt_id == ctx["attempt_id"]
        assert (
            excerpt(s.get(FileVersion, ref.version_id), ref.first, ref.last)["text"].encode()
            == data
        )


async def test_134_history(api, sessions):
    import json

    from app.jobs import answers, tools
    from app.knowledge.citations import Registry
    from test_phase6 import start

    sid = await create(api)
    data = "def login(): return '旧版'".encode()
    rid = await publish(api, sessions, sid, {"a.py": data})
    await api("PUT", f"sources/{sid}/readers/1")
    version = (await api("GET", "code", 1)).json()[0]["tree"]["entries"][0]["version_id"]
    with sessions.begin() as s:
        ctx = start(s)
        reg = Registry(tools.guard(s, ctx))
        ref = reg.offer_source(s, rid, version, 1, 1)["id"]
        answers.publish(s, ctx, reg, json.dumps([{"text": "旧版", "refs": [ref]}]))
    path = "/api/jobs/references/" + ref
    assert (await api("GET", path, 2)).status_code == 404
    for status, files, removed in [
        ("current", {}, []),
        ("updated", {"a.py": b"new"}, []),
        ("moved", {"b.py": b"new"}, ["a.py"]),
        ("moved", {"b.py": b"new", "other.py": b"extra"}, []),
        ("deleted", {"c.py": b"different"}, ["b.py"]),
    ]:
        if files:
            await publish(api, sessions, sid, files, removed)
        result = (await api("GET", path, 1)).json()
        assert result["status"] == status and result["text"].encode() == data
        assert result["path"] == "a.py" and result["snapshot_id"] == rid
    await api("DELETE", f"sources/{sid}/readers/1")
    assert (await api("GET", path, 1)).status_code == 404
    assert (await api("GET", "/api/jobs/" + ctx["run_id"] + "/events", 1)).status_code == 404


@pytest.mark.parametrize("change", ["publish", "project", "reader", "policy", "disable"])
async def test_135_invalidation(api, sessions, change):
    from app.api.jobs import stream
    from app.api.protection import name
    from app.db.connection import database_url
    from app.db.models import Answer, Job, LoginToken, Project, User
    from app.domain.sources import can_send
    from app.jobs import answers, events, lifecycle, tools
    from app.knowledge.citations import Registry
    from app.knowledge.source_query import visible
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from starlette.requests import Request
    from test_phase4 import imported

    sid = await create(api)
    await imported(api, sessions, {"manual.md": b"retained"})
    rid = await publish(api, sessions, sid, {"a.py": b"original"})
    base = f"sources/{sid}"
    grant = base + "/readers/1"
    policy = base + "/external-policy"
    await api("PUT", grant)
    engine = create_async_engine(database_url(), isolation_level="READ COMMITTED")
    try:
        for i, phase in enumerate(["queued", "tool", "stream"]):
            if change == "policy":
                assert (
                    await api("PUT", policy, json={"version": 2 * i, "allowed": ["code"]})
                ).status_code == 200
            version = (await api("GET", "code", 1)).json()[0]["tree"]["entries"][0]["version_id"]
            with sessions.begin() as s:
                jid = lifecycle.submit(s, 1, 1, "answer", phase, 1)
                if phase != "queued":
                    aid = lifecycle.claim(s, jid)
                    job = s.get(Job, jid)
                    ctx = tools.scope(job)
                    reg = Registry(job)
                    reg.offer_source(s, rid, version, 1, 1)
                    events.append(s, jid, aid, "delta", "draft")
                token = s.query(LoginToken).filter_by(user_id=1).one().token
            async with AsyncSession(engine, expire_on_commit=False) as session:
                if phase == "stream":
                    req = Request(
                        {
                            "type": "http",
                            "headers": [(b"cookie", f"{name('session')}={token}".encode())],
                        }
                    )
                    response = await stream(jid, req, await session.get(User, 1), session, 0)
                    assert "draft" in await anext(response.body_iterator)
                if change == "publish":
                    rid = await publish(api, sessions, sid, {"a.py": phase.encode()})
                if change == "project":
                    assert (await api("DELETE", "members/1")).status_code == 204
                if change == "reader":
                    assert (await api("DELETE", grant)).status_code == 204
                if change == "disable":
                    assert (await api("PATCH", base, json={"enabled": False})).status_code == 200
                if change == "policy":
                    assert (
                        await api("PUT", policy, json={"version": 2 * i + 1, "allowed": []})
                    ).status_code == 200
                if phase == "stream":
                    final = await anext(response.body_iterator)
                    assert "draft" not in final and ("cancelled" in final or "revoked" in final)
                    with pytest.raises(StopAsyncIteration):
                        await anext(response.body_iterator)
            with sessions.begin() as s:
                assert s.get(Job, jid).state == "cancelled" and not s.get(Answer, jid)
                with pytest.raises(lifecycle.Conflict):
                    lifecycle.claim(s, jid)
                if phase != "queued":
                    with pytest.raises(lifecycle.Conflict):
                        reg.offer_source(s, rid, version, 1, 1)
                    with pytest.raises(lifecycle.Conflict):
                        answers.publish(s, ctx, reg, "[]")
                    with pytest.raises(lifecycle.Conflict):
                        events.append(s, jid, aid, "delta", "late")
                assert not can_send(s, 1, sid, 1, 2 * i + 1, "code")
            if change == "project":
                assert (await api("GET", "/api/jobs/" + jid, 1)).status_code == 404
                assert (await api("PUT", "members/1")).status_code == 204
            with sessions.begin() as s:
                retry = lifecycle.submit(s, 1, 1, "answer", "retry" + phase, 1)
                lifecycle.claim(s, retry)
                job = s.get(Job, retry)
                assert job.revision == s.get(Project, 1).revision
                assert list(visible(s, 1, 1)) == ([rid] if change in ("policy", "publish") else [])
                lifecycle.cancel(s, retry, "requested")
            if change in ("project", "reader"):
                await api("PUT", grant)
            if change == "disable":
                await api("PATCH", base, json={"enabled": True})
    finally:
        await engine.dispose()
