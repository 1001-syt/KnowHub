"""Phase 24, isolated originals and real project / source grants."""

import pytest
import test_phase6 as qa
import test_snapshots as snapshots
from test_phase4 import imported
from test_source_release import publish
from test_sources import create

runtime = qa.runtime
api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


async def call(api, route="", body=None, uid=2, status=200):
    response = await api("GET" if body is None else "POST", "knowledge" + route, uid, json=body)
    assert response.status_code == status, response.text
    return response.json()


async def test_220_types(api, sessions):
    from app.domain.revisions import versions
    from app.knowledge.catalog import backfill
    from app.knowledge.storage import Storage

    await imported(api, sessions, {"设计/a.md": b"plan", "会议/a.md": b"meeting"})
    sid = await create(api)
    await publish(api, sessions, sid, {"a.py": b"print(1)"})
    with sessions.begin() as s:
        pins = versions(s, 1, 2)
        assert [backfill(s, 1, 2), backfill(s, 1, 2)] == [3, 0]
    rows = await call(api)
    assert len(rows) == 3 and len(await call(api, uid=1)) == 2
    assert (await call(api, "?kind=code"))[0]["source_id"] == sid
    for r in await call(api, "?kind=unknown"):
        kind = "design" if r["path"].startswith("设计") else "development"
        await call(api, "/classify", {"key": r["key"], "kind": kind})
        (hit,) = await call(api, "?kind=" + kind)
        assert hit["path"] == r["path"] and hit["version_id"] == pins[hit["document_id"]]
        assert Storage().read(1, hit["document_id"], hit["version_id"]) in (b"plan", b"meeting")
    with sessions() as s:
        assert versions(s, 1, 2) == pins


async def document(api, sessions, text, path="plan.md"):
    await imported(api, sessions, {path: text.encode()})
    return next(r["key"] for r in await call(api) if r["path"] == path and r["current"])


async def state(api, key, value="active", date=None, **options):
    return await call(api, "/status", {"key": key, "status": value, "effective": date}, **options)


async def test_221_current(api, sessions):
    a = await document(api, sessions, "当前方案")
    await state(api, a, date="2025-03-01")
    draft = await document(api, sessions, "新草稿")
    await state(api, draft, "draft")
    old = await document(api, sessions, "历史方案", "old.md")
    await state(api, old, "retired", "2020-01-01")
    await state(api, draft, uid=1, status=403)
    (r,) = await call(api, "?active=true")
    assert r["key"] == a and r["effective"] == "2025-03-01" and r["uploaded_at"]
    assert next(x for x in await call(api) if x["key"] == draft)["effective"] is None


async def test_222_chain(api, sessions):
    from app.db.models import Document, DocumentVersion

    a, b, c = [await document(api, sessions, str(i)) for i in range(3)]
    await state(api, a)
    for old, new in [(a, b), (b, c)]:
        edge = await call(api, "/replace", {"old": old, "new": new})
        assert edge["actor"] == 2 and edge["time"]
    with sessions.begin() as s:
        doc = Document(project_id=2, path="plan.md")
        s.add(doc)
        s.flush()
        v = s.get(DocumentVersion, int(a[1:]))
        foreign = DocumentVersion(
            document_id=doc.id,
            number=1,
            digest=v.digest,
            user_id=5,
            uploaded_at=v.uploaded_at,
            published_at=v.published_at,
        )
        s.add(foreign)
        s.flush()
    for key, code in [(a, 409), (c, 409), (f"d{foreign.id}", 404)]:
        await call(api, "/replace", {"old": c, "new": key}, status=code)
    assert [r["key"] for r in await call(api, "?active=true")] == [c]
    assert [e["old"] for e in await call(api, "/replacements")] == [a, b]
    assert (await call(api, "/read", {"key": a, "first": 1, "last": 1}))["text"] == "0"


def span(key, first=1, last=1):
    return {"key": key, "first": first, "last": last}


async def test_223_links(api, sessions):
    doc = await document(api, sessions, "# 接口\n\n调用 login")
    sid = await create(api)
    await publish(api, sessions, sid, {"login.py": b"def login(): return 1"})
    (code,) = await call(api, "?kind=code")
    key = code["key"]
    await call(api, "/links", {"document": span(doc, 3, 3), "code": span(key)})
    url = f"sources/{sid}/readers/1"
    await api("PUT", url)
    for anchor in (key, doc):
        (link,) = await call(api, "/links?key=" + anchor, uid=1)
        assert link["document"]["text"] == "调用 login" and "return 1" in link["code"]["text"]
    await publish(api, sessions, sid, {"login.py": b"def login(): return 2"})
    (link,) = await call(api, "/links?key=" + doc, uid=1)
    assert link["changed"] and link["code"]["key"] == key and "return 1" in link["code"]["text"]
    await api("DELETE", url)
    assert await call(api, "/links?key=" + doc, uid=1) == []


async def decision(api, sessions):
    key = await document(api, sessions, "问题：login\n候选：A、B\n决定：B\n原因：延迟低", "adr.md")
    await state(api, key)
    return await call(api, "/decisions", {"ref": span(key, 1, 4), "stage": "confirmed"})


async def test_224_decisions(api, sessions):
    for stage, line in [("hypothesis", "dependency=B"), ("discussion", "待讨论：B，因为延迟低")]:
        key = await document(api, sessions, line, stage + ".md")
        await call(api, "/decisions", {"ref": span(key), "stage": stage})
        await call(api, "/decisions", {"ref": span(key), "stage": "confirmed"}, status=422)
    row = await decision(api, sessions)
    assert row["choice"] == "B" and row["reason"] == "延迟低" and row["date"] is None
    assert len(await call(api, "/decisions?stage=confirmed")) == 1


async def ask(api, q):
    return await call(api, "/ask", {"topic": "login", "question": q})


async def test_225_route(api, sessions):
    sid = await create(api)
    await publish(api, sessions, sid, {"login.py": b"def login(): return 42"})
    q = "如何实现，为什么选型，何时上线"
    first = await ask(api, q)
    assert first[0]["refs"][0]["source_id"] == sid and not any(r["refs"] for r in first[1:])
    adr = await decision(api, sessions)
    log = await document(api, sessions, "login 已上线 2025-04-01", "status.md")
    await call(api, "/classify", {"key": log, "kind": "development"})
    await state(api, log)
    result = await ask(api, q)
    assert [r["refs"][0]["key"] for r in result[1:]] == [adr["ref"]["key"], log]
    assert "日期未知" in result[1]["text"]
    for part, expected in zip(q.split("，"), result, strict=True):
        assert await ask(api, part) == [expected]


async def propose(api, refs, uid=2):
    return await call(api, "/experiences", {"refs": refs}, uid)


async def test_226_extract(api, sessions):
    a = await document(
        api, sessions, "类型：故障复盘\n现象：登录慢\n原因：拥塞\n处理：限流\n条件：高峰"
    )
    b = await document(api, sessions, "类型：已解决工单\n现象：请求超时", "ticket.md")
    x, y = [await propose(api, [span(key, 1, n)], 1) for key, n in [(a, 5), (b, 2)]]
    assert x["cause"] == "拥塞" and y["cause"] is None and y["fix"] is None
    assert (await propose(api, [span(b, 1, 2)]))["id"] == y["id"]
    assert len(await call(api, "/experiences?review=true")) == 2
    assert await call(api, "/experiences") == []


async def review(api, x, action="approved", uid=2, status=200, **changes):
    return await call(api, f"/experiences/{x['id']}", dict(action=action, **changes), uid, status)


async def test_227_review(api, sessions):
    doc = await document(api, sessions, "类型：故障复盘\n现象：登录慢")
    x = await propose(api, [span(doc, 1, 2)])
    await review(api, x, uid=1, status=403)
    edit = await review(api, x, "edit", symptom="登录耗时长")
    approved = await review(api, edit)
    assert approved["actor"] == 2 and approved["time"] and approved["refs"] == x["refs"]
    pending = await review(api, approved, "edit", symptom="慢")
    assert pending["state"] == "pending" and pending["id"] != approved["id"]
    assert await call(api, "/experiences") == [approved]
    await review(api, pending, "returned")
    assert await call(api, "/experiences") == [approved]
    await review(api, x, status=409)


async def test_228_visibility(api, sessions):
    a = await document(api, sessions, "类型：故障复盘\n现象：敏感故障")
    sid = await create(api)
    await publish(api, sessions, sid, {"details.md": "原因：私有原因".encode()})
    b = next(x["key"] for x in await call(api) if x["source_id"] == sid)
    ok = await review(api, await propose(api, [span(a, 1, 2), span(b)]))
    path = "/experiences/" + str(ok["id"])
    assert await call(api, "/experiences?q=敏感", uid=1) == []
    await call(api, path, uid=1, status=404)
    url = f"sources/{sid}/readers/1"
    await api("PUT", url)
    assert (await call(api, path, uid=1))["evidence"][1]["text"] == "原因：私有原因"
    await publish(api, sessions, sid, {"details.md": "原因：已更正".encode()})
    assert (await call(api, path, uid=1))["needs_review"]
    assert await call(api, "/experiences", uid=1) == []
    await api("DELETE", url)
    await call(api, path, uid=1, status=404)
    assert await call(api, "/experiences", uid=1) == []


async def conflict(api, sessions):
    a = await document(api, sessions, "production login.timeout=30s")
    await state(api, a)
    sid = await create(api)
    await publish(
        api,
        sessions,
        sid,
        {"settings.py": b"# production login.timeout=60s\n# test login.timeout=90s"},
    )
    (code,) = await call(api, "?kind=code")
    await state(api, code["key"])
    for key, n, env, value in [
        (a, 1, "production", "30s"),
        (code["key"], 1, "production", "60s"),
        (code["key"], 2, "test", "90s"),
    ]:
        await call(
            api,
            "/facts",
            {"ref": span(key, n, n), "environment": env, "topic": "login.timeout", "value": value},
        )
    return a, sid


async def test_229_conflict(api, sessions):
    a, _sid = await conflict(api, sessions)
    (row,) = await call(api, "/conflicts")
    assert {f["value"] for f in row["facts"]} == {"30s", "60s"}
    assert all(f["evidence"]["status"] == "active" for f in row["facts"])
    assert await call(api, "/conflicts", uid=1) == []
    await state(api, a, "replaced")
    assert await call(api, "/conflicts") == []


async def test_230_resolution(api, sessions):
    _, sid = await conflict(api, sessions)
    await api("PUT", f"sources/{sid}/readers/1")
    body = {"topic": "login.timeout", "question": "生产环境超时"}
    (before,) = await call(api, "/ask", body, 1)
    assert "分歧" in before["text"] and len(before["refs"]) == 2
    (row,) = await call(api, "/conflicts")
    resolution = {"key": row["key"], "chosen": row["facts"][0]["id"], "reason": "以已签发方案为准"}
    await call(api, "/resolve", resolution, 1, 403)
    await call(api, "/resolve", resolution)
    (after,) = await call(api, "/ask", body, 1)
    assert "30s" in after["text"] and "签发" in after["text"]
    link = "/history/" + str(before["history"])
    assert await call(api, link, uid=1) == before
    await call(api, link, uid=2, status=404)
    await call(api, "/resolve", dict(resolution, chosen=None))
    assert "分歧" in (await call(api, "/ask", body))[0]["text"]
    await api("DELETE", f"sources/{sid}/readers/1")
    await call(api, link, uid=1, status=404)


def projects(sessions):
    from app.db.models import Membership, Project

    with sessions.begin() as s:
        s.add(Project(id=3, name="p3", creator_id=4))
        s.flush()
        for pid in [2, 3]:
            s.add(Membership(project_id=pid, user_id=2, role="owner"))


async def research(api, ids, uid=2, status=200):
    r = await api("POST", "/api/research", uid, json={"projects": ids, "question": "login"})
    assert r.status_code == status, r.text
    return r.json()


async def test_231_selection(api, sessions):
    projects(sessions)
    await research(api, [1, 2], 1, 404)
    r = await research(api, [1, 2])
    assert r["projects"] == [1, 2]
    assert len((await api("GET", "/api/projects", 1)).json()) == 1
    assert (await api("GET", "code")).json() == []


async def test_232_pins(api, sessions):
    from app.db.models import KnowledgeEntry, Membership

    projects(sessions)
    sid = await create(api)
    rid = await publish(api, sessions, sid, {"a.py": b"pass"})
    await research(api, [], status=422)
    await research(api, [1, 1], status=422)
    result = await research(api, [2, 1, 2])
    with sessions.begin() as s:
        assert result["projects"] == [1, 2]
        row = s.get(KnowledgeEntry, result["id"])
        assert row.data["pins"][0]["sources"] == {str(sid): rid}
        assert [p["revision"] for p in row.data["pins"]] == [1, 0]
        s.delete(s.get(Membership, (2, 2)))
    assert await research(api, [1, 2], status=404) == await research(api, [1, 999], status=404)
    with sessions() as s:
        assert s.query(KnowledgeEntry).filter_by(action="research").count() == 1


def at(api, pid):
    async def scoped(method, path, uid=2, **kwargs):
        return await api(
            method,
            path if path.startswith("/api/") else f"/api/projects/{pid}/" + path,
            uid,
            **kwargs,
        )

    return scoped


async def pair(api, sessions, noise=0):
    projects(sessions)
    ids = []
    for pid in (1, 2):
        sid = await create(api, pid=pid)
        ids.append(sid)
        files = {"login.py": f"def login(): return {pid}".encode()}
        if pid == 1:
            files.update(
                {f"near{i}.py": f"def login{i}(): return False".encode() for i in range(noise)}
            )
        await publish(at(api, pid), sessions, sid, files)
    return ids


async def test_233_candidates(api, sessions):
    from app.knowledge.research import collect

    ids = await pair(api, sessions, 18)
    sid = await create(api, pid=3)
    await publish(at(api, 3), sessions, sid, {"login.py": b"def login(): return 'EXCLUDED'"})
    tid = (await research(api, [1, 2]))["id"]
    groups = collect(sessions, tid, 2)
    assert [len(g["refs"]) for g in groups] == [5, 1] and "EXCLUDED" not in str(groups)
    for pid, g in enumerate(groups, 1):
        ref = g["refs"][0]
        assert ref["project_id"] == pid and ref["source_id"] == ids[pid - 1]
        assert ref["snapshot_id"] and ref["version_id"] and f"return {pid}" in ref["text"]
    single = (await api("GET", "code/search?q=login")).json()
    assert all(h["source_id"] == ids[0] for h in single["hits"])


async def permit(api, pid, sid, version=0, allowed=("paths_symbols", "code")):
    r = await at(api, pid)(
        "PUT", f"sources/{sid}/external-policy", json={"version": version, "allowed": list(allowed)}
    )
    assert r.is_success
    return r.json()["version"]


async def test_234_policy(api, sessions):
    from app.db.models import Conversation
    from app.jobs.research_model import dispatch
    from app.knowledge.research import collect

    ids = await pair(api, sessions)
    with sessions.begin() as s:
        s.add(Conversation(project_id=1, user_id=2, title="PRIVATE"))
    await publish(
        at(api, 3),
        sessions,
        await create(api, pid=3),
        {"login.py": b"def login(): return 'EXCLUDED'"},
    )
    received = []
    for n in range(3):
        if n:
            await permit(api, n, ids[n - 1])
        tid = (await research(api, [1, 2]))["id"]
        groups = collect(sessions, tid, 2)
        for phase in ("main", "more", "repair"):
            dispatch(sessions, tid, 2, groups, phase, received.append)
        assert len(received) == (3 if n == 2 else 0)
    for msg in received:
        assert {r["source_id"] for r in msg["refs"]} == set(ids)
        assert "PRIVATE" not in str(msg) and "EXCLUDED" not in str(msg)
    await permit(api, 2, ids[1], 1, ["paths_symbols"])
    dispatch(sessions, tid, 2, groups, "repair", received.append)
    assert len(received) == 3


async def test_235_stale(api, sessions, monkeypatch):
    import app.knowledge.research as rs
    from app.db.models import KnowledgeEntry, Membership
    from app.jobs.research import execute, save
    from app.jobs.research_model import dispatch
    from fastapi import HTTPException

    ids = await pair(api, sessions)
    tid = (await research(api, [1, 2]))["id"]
    with sessions.begin() as s:
        s.delete(s.get(Membership, (2, 2)))
    assert execute(sessions, tid) == "stale"
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=2, role="owner"))
    await api("PUT", f"sources/{ids[0]}/readers/1")
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
    tid = (await research(api, [1, 2], 1))["id"]
    seen = []
    orig = rs.candidates

    def revoke(*args):
        from app.db.models import SourceReader

        result = orig(*args)
        seen.append(result["project_id"])
        args[0].delete(args[0].get(SourceReader, (ids[0], 1)))
        return result

    with monkeypatch.context() as m:
        m.setattr(rs, "candidates", revoke)
        assert execute(sessions, tid) == "stale"
    assert seen == [1]
    tid = (await research(api, [1, 2]))["id"]
    groups = rs.collect(sessions, tid, 2)
    await publish(api, sessions, ids[0], {"login.py": b"def login(): return 99"})
    sent = []
    with pytest.raises(HTTPException):
        dispatch(sessions, tid, 2, groups, "main", sent.append)
    with pytest.raises(HTTPException):
        save(sessions, tid, 2, groups)
    with sessions() as s:
        assert not sent and not s.query(KnowledgeEntry).filter_by(action="result").count()
    new = (await research(api, [1, 2]))["id"]
    assert execute(sessions, new) == "done"
    with sessions() as s:
        assert "return 99" in str(s.query(KnowledgeEntry).filter_by(action="result").one().data)


async def test_236_comparison(api, sessions):
    from app.jobs.research import execute, outcome

    await pair(api, sessions)
    key = await document(
        api, sessions, "类型：故障复盘\n现象：login 限流异常\n条件：突发流量\n处理：限制窗口"
    )
    await review(api, await propose(api, [span(key, 1, 4)]))
    tid = (await research(api, [1, 2]))["id"]
    assert execute(sessions, tid) == "done"
    with sessions() as s:
        result = outcome(s, tid).data
    a, b = result["groups"]
    for i, group in enumerate((a, b), 1):
        assert f"return {i}" in group["comparison"]["implementation"]["text"]
        for fact in group["comparison"].values():
            assert all(group["refs"][j]["project_id"] == i for j in fact["refs"])
    assert a["comparison"]["condition"]["text"] == "突发流量"
    assert a["comparison"]["reuse"]["text"] == "限制窗口"
    assert "限流异常" in a["comparison"]["incident"]["text"]
    assert b["comparison"]["incident"] == {"text": "资料未说明", "refs": []}
    assert "建议" in result["suggestion"] and "决策" not in result["suggestion"]


async def test_237_private(api, sessions):
    from app.db.models import Membership
    from app.jobs.research import execute

    ids = await pair(api, sessions)
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
    for pid, sid in enumerate(ids, 1):
        assert (await at(api, pid)("PUT", f"sources/{sid}/readers/1")).is_success
    tid = (await research(api, [1, 2], 1))["id"]
    assert execute(sessions, tid) == "done"
    base = f"/api/research/{tid}"
    links = ["", "/export", "/events", "/cache", "/references/0/0"]
    for path in links:
        r = await api("GET", base + path, 1)
        assert r.is_success and "no-store" in r.headers["cache-control"]
        assert (await api("GET", base + path, 2)).status_code == 404
    assert "return 1" in (await api("GET", base, 1)).text
    await publish(api, sessions, ids[0], {"login.py": b"def login(): return 99"})
    assert "return 1" in (await api("GET", base + "/references/0/0", 1)).text
    await api("DELETE", f"sources/{ids[0]}/readers/1")
    for path in links:
        r = await api("GET", base + path, 1)
        assert r.status_code == 404 and r.json() == {"error": {"code": "not_found"}}
    assert (await api("GET", "/api/research", 1)).json() == []


def test_238_gaps():
    from reading_study import diagnose, replay_gaps

    point = (1, 2, 8)
    for step, expected in enumerate(("未索引", "未召回", "排序靠后", "读取不全", "回答遗漏", None)):
        stages = [[point] if i < step else [] for i in range(5)]
        assert diagnose(point, *stages) == expected
    reports = replay_gaps()
    assert [(r["points"], r["first"], r["single"], r["complete"]) for r in reports] == [
        (20, 7, 16, 20),
        (12, 8, 10, 12),
    ]
    assert all(r["complete"] == r["top5"] == r["cited"] and not r["gaps"] for r in reports)


async def test_239_joint(api, sessions):
    import asyncio

    from app.db.models import Membership
    from app.jobs.worker import app
    from app.jobs.worker import publish as send
    from local_data import isolated_broker
    from test_phase3 import consumer, wait_for
    from test_snapshots import confirmed

    projects(sessions)
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
    originals = {}
    ids = []
    with (
        isolated_broker(),
        consumer("documents", "app.jobs.worker:app") as docs,
        consumer("answers", "app.jobs.worker:app") as answers,
    ):
        for pid in (1, 2):
            sid = await create(api, pid=pid)
            ids.append(sid)
            local = at(api, pid)
            originals[pid] = {
                "login.py": (
                    "def login():\n" + "    # check\n" * 14 + f"    return {pid}"
                ).encode(),
                "App.java": b"class App { int count() { return 1; } }",
                "main.go": b"package app\nfunc run(){}",
            }
            bid, rid = await confirmed(local, sid, originals[pid])
            send(app, rid, "source")
            wait_for(sessions, docs, rid, "succeeded", timeout=90)
            assert (await local("POST", f"sources/{sid}/stages/{bid}/publish")).is_success
            assert (await local("PUT", f"sources/{sid}/readers/1")).is_success
            hit = (await local("GET", "code/search?q=login", 1)).json()["hits"][0]
            assert hit["snapshot_id"] == rid and hit["source_id"] == sid
            assert (
                (
                    await local(
                        "POST",
                        "code/read",
                        1,
                        json={
                            "snapshot_id": rid,
                            "version_id": hit["version_id"],
                            "first": 13,
                            "last": 16,
                        },
                    )
                )
                .json()["text"]
                .endswith(f"return {pid}")
            )
        await decision(api, sessions)
        assert "延迟低" in (await ask(api, "为什么选型"))[0]["text"]
        key = await document(
            api, sessions, "类型：故障复盘\n现象：login 高峰拥塞\n处理：限流", "incident.md"
        )
        await review(api, await propose(api, [span(key, 1, 3)], 1))
        tid = (await research(api, [1, 2], 1))["id"]
        base = f"/api/research/{tid}"
        assert (await api("POST", base + "/run", 1)).status_code == 202
        for _ in range(180):
            assert answers.poll() is None
            data = (await api("GET", base, 1)).json()
            if data["state"] != "queued":
                break
            await asyncio.sleep(0.5)
        assert data["state"] == "done", data
        for pid, g in enumerate(data["groups"], 1):
            assert g["project_id"] == pid
            for j, ref in enumerate(g["refs"]):
                assert ref["project_id"] == pid
                assert ref == (await api("GET", base + f"/references/{pid - 1}/{j}", 1)).json()
                if ref["source_id"]:
                    assert ref["source_id"] == ids[pid - 1]
                    raw = originals[pid][ref["path"]].splitlines(True)
                    assert ref["text"].encode() == b"".join(raw[ref["first"] - 1 : ref["last"]])
                else:
                    assert (
                        pid == 1
                        and ref["text"]
                        == (
                            await call(api, "/read", span(ref["key"], ref["first"], ref["last"]), 1)
                        )["text"]
                    )
        assert "高峰拥塞" not in str(data["groups"][1])
        assert len((await api("GET", "code", 1)).json()) == 1
        await publish(api, sessions, ids[0], {**originals[1], "login.py": b"def login(): return 3"})
        assert (await api("GET", base, 1)).json() == data
        await api("DELETE", f"sources/{ids[0]}/readers/1")
        assert (await api("GET", base, 1)).status_code == 404
        assert (await api("GET", "code", 1)).json() == []


@pytest.mark.parametrize("runtime", ["offline_research"], indirect=True)
async def test_239_pi(api, sessions, runtime, tmp_path, monkeypatch):
    from app.db.models import ModelConfiguration
    from app.jobs.research import execute

    ids = await pair(api, sessions)
    mid = await qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.active = model.verified = True
    for n in range(3):
        if n:
            await permit(api, n, ids[n - 1])
        res = await api(
            "POST",
            "/api/research",
            json={"projects": [1, 2], "question": "login", "external": True},
        )
        tid = res.json()["id"]
        assert execute(sessions, tid) == "done"
        calls = tmp_path / "calls"
        assert (calls.read_bytes() if calls.exists() else b"") == (b"1" if n == 2 else b"")
        result = (await api("GET", f"/api/research/{tid}")).json()
        assert result["state"] == "done" and result["model_used"] is (n == 2)


async def test_239_business_history(api, sessions):
    old = await document(api, sessions, "login 当前方案采用 A")
    await state(api, old)
    new = await document(api, sessions, "login 采用 B")
    await state(api, new, "draft")
    assert (await ask(api, "当前方案"))[0]["refs"][0]["key"] == old
    await call(api, "/replace", {"old": old, "new": new})
    assert (await ask(api, "当前方案"))[0]["refs"][0]["key"] == new
    assert (await ask(api, "历史方案"))[0]["refs"][0]["key"] == old
    await state(api, old, status=409)
