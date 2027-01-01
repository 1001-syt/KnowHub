import test_knowledge as k
from test_source_agent import begin, finish

api = k.api
sessions = k.sessions
anyio_backend = k.anyio_backend
pytestmark = k.pytestmark


async def post(api, path="", uid=1, status=200, **data):
    r = await api("POST", "feedback" + path, uid, json=data)
    assert r.status_code == status, r.text
    return r.json()


async def get(api, path="", uid=1, status=200):
    r = await api("GET", "feedback" + path, uid)
    assert r.status_code == status, r.text
    return r.json()


async def test_284(api, sessions, monkeypatch):
    await k.qa.setup(api, sessions, monkeypatch)
    await k.state(api, await k.document(api, sessions, "login 采用 SSO"))
    job = await begin(api, sessions, "login 当前方案、为什么选它")
    rows = finish(job, sessions)
    for i, kind in enumerate(["expired", "mismatch"]):
        args = {"origin": "chat", "answer": job.id, "position": str(i), "kind": kind}
        a = await post(api, **args)
        assert a == await post(api, **args)
        await post(api, uid=2, status=404, **args)
    assert [(x["text"], x["kind"]) for x in await get(api)] == [
        (rows[0]["text"], "expired"),
        (rows[1]["text"], "mismatch"),
    ]
    assert await get(api, uid=2) == []


async def test_284_knowledge(api, sessions):
    await k.state(api, await k.document(api, sessions, "login 采用 SSO"))
    row = (
        await k.call(api, "/ask?snapshot=true", {"topic": "login", "question": "login 当前方案"}, 1)
    )[0]
    args = {"origin": "knowledge", "answer": str(row["answer_id"]), "position": "0"}
    for kind in ["missing", "solved"]:
        assert (await post(api, kind=kind, **args))["text"] == row["text"]
    await post(api, kind="expired", uid=2, status=404, **args)
    await post(api, kind="expired", status=404, **dict(args, position="42"))
    assert len(await get(api)) == 2


async def pair(api, sessions):
    from app.db.models import Membership
    from app.jobs.research import execute

    ids = await k.pair(api, sessions)
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
    for pid, sid in enumerate(ids, 1):
        assert (await k.at(api, pid)("PUT", f"sources/{sid}/readers/1")).is_success
    tid = (
        await api(
            "POST",
            "/api/research",
            1,
            json={"question": "私人问题 login 如何实现", "projects": [1, 2]},
        )
    ).json()["id"]
    assert execute(sessions, tid) == "done"
    item = await post(
        api, origin="research", answer=str(tid), position="implementation.0", kind="expired"
    )
    return str(item["id"]), ids


async def test_285(api, sessions):
    from app.db.models import KnowledgeEntry

    fid, ids = await pair(api, sessions)
    root = "/" + fid
    preview = await post(api, root + "/preview")
    assert "return 1" in str(preview)
    assert all(x not in str(preview) for x in ("return 2", "p2", "私人问题", "question"))
    with sessions() as s:
        assert not s.query(KnowledgeEntry).filter_by(action="shared").count()
    body = {"confirm": True, "preview": preview["preview"], "note": "请复查"}
    await post(api, root + "/share", status=422, **dict(body, confirm=False))
    assert (await api("DELETE", f"sources/{ids[0]}/readers/1")).is_success
    await post(api, root + "/share", status=404, **body)


async def share(api, fid):
    root = "/" + str(fid)
    p = await post(api, root + "/preview")
    return await post(api, root + "/share", confirm=True, preview=p["preview"], note="请核对")


async def test_285_delivery(api, sessions):
    from app.db.models import KnowledgeEntry

    fid, _ = await pair(api, sessions)
    await share(api, fid)
    await share(api, fid)
    with sessions() as s:
        data = s.query(KnowledgeEntry).filter_by(action="shared").one().data
        assert "return 1" in str(data) and "请核对" in str(data)
        assert "return 2" not in str(data) and "私人问题" not in str(data)


async def report(api, q="login 当前方案", kind="expired", uid=1):
    row = (
        await k.call(
            api,
            "/ask?snapshot=true",
            {"topic": "login.timeout" if "超时" in q or "timeout" in q else "login", "question": q},
            uid,
        )
    )[0]
    return await post(
        api, uid=uid, origin="knowledge", answer=str(row["answer_id"]), position="0", kind=kind
    )


async def claim(api, id, uid=2, status=200, **more):
    return await post(
        api,
        f"/{id}/handle",
        uid,
        status,
        **({"action": "claim", "version": id, "note": "核对原文"} | more),
    )


async def test_286(api, sessions):
    import asyncio

    from app.db.models import Membership

    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    fid, ids = await pair(api, sessions)
    assert await get(api, "/team", 2) == []
    rid = (await share(api, fid))["id"]
    await claim(api, rid, 1, 403)

    async def race(uid):
        return await api(
            "POST",
            f"feedback/{rid}/handle",
            uid,
            json={"version": rid, "action": "claim", "note": "核查"},
        )

    rows = await asyncio.gather(race(2), race(3))
    assert sorted(r.status_code for r in rows) == [200, 409]
    (item,) = await get(api, "/team", 2)
    actor = item["owner"]
    assert len(item["history"]) == 1 and item["history"][0]["time"]
    for action in ("working", "review", "unchanged"):
        item = await claim(api, rid, actor, action=action, version=item["version"])
    assert len(item["history"]) == 4
    assert (await api("PATCH", f"sources/{ids[0]}", json={"enabled": False})).is_success
    assert await get(api, "/team", 3) == []


def test_287_causes():
    from app.knowledge.feedback import failure

    assert [
        failure(r)
        for r in [
            {"text": "尚未导入", "refs": []},
            {"text": "检索失败", "refs": []},
            {"text": "已达本轮查阅限制", "refs": []},
            {"text": "该项未核实", "refs": []},
            {"text": "存在分歧", "verification": "conflict", "refs": [1]},
        ]
    ] == ["no_match", "no_match", "incomplete", "citation", "conflict"]
    assert failure({"text": "正常", "refs": [1]}, "mismatch") == "citation"


async def test_287(api, sessions):
    item = await report(api, kind="missing")
    assert item["failure"] == "no_match"
    rid = (await share(api, item["id"]))["id"]
    r = await claim(api, rid)
    await claim(api, rid, 1, 403, action="absent", version=r["version"])
    await claim(api, rid, 2, 422, action="absent", version=r["version"], note="")
    r = await claim(
        api, rid, action="absent", version=r["version"], note="已核查项目目录，未导入登录方案"
    )
    assert r["failure"] == "absent"


async def test_288(api, sessions):
    from app.knowledge.feedback import group_key

    for q in [
        "生产 login.timeout 配置",
        "登录超时生产环境是多少",
        "线上登录超时时间",
        "测试 login.timeout 配置",
    ]:
        await share(api, (await report(api, q))["id"])
    rows = await get(api, "/team", 2)
    assert len({r["gap"] for r in rows}) == 2
    assert rows[0]["gap"] == rows[2]["gap"] != rows[3]["gap"]
    assert group_key(2, rows[0]["scope"], [], [2]) != rows[0]["gap"]
    assert group_key(1, rows[0]["scope"], [{"source_id": 5}], [2]) != rows[0]["gap"]
    await claim(api, rows[0]["id"], action="split")
    rows = await get(api, "/team", 2)
    assert len({r["gap"] for r in rows}) == 3 and len(rows) == 4


async def test_289(api, sessions, monkeypatch):
    from app.db.models import Membership, Source
    from app.domain import repository_access

    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    fid, ids = await pair(api, sessions)
    await share(api, fid)
    for q in ["生产登录超时", "生产 login.timeout 配置"]:
        await share(api, (await report(api, q))["id"])
    await report(api, "测试登录超时")
    with sessions.begin() as s:
        s.get(Source, ids[0]).kind = "github"
    blocked = {3}
    monkeypatch.setattr(
        repository_access, "access", lambda db, src, uid: "denied" if uid in blocked else "verified"
    )
    a = await get(api, "/gaps", 2)
    assert a["total"] == 3 and [g["count"] for g in a["groups"]] == [2, 1]
    assert (await get(api, "/gaps?order=waiting", 2))["groups"][0]["count"] == 1
    assert (await get(api, "/gaps", 3))["total"] == 2
    assert "return 1" not in str(await get(api, "/team", 3))
    blocked.add(2)
    assert (await get(api, "/gaps", 2))["total"] == 2
    await get(api, "/gaps", 1, 403)


async def test_290(api, sessions):
    await k.state(api, await k.document(api, sessions, "production login.timeout=30s"))
    ids = [
        (await share(api, (await report(api, q))["id"]))["id"]
        for q in ["生产 login.timeout 配置", "测试 login.timeout 配置"]
    ]
    r = await claim(api, ids[0])
    new = await k.document(api, sessions, "production login.timeout=45s")
    await k.state(api, new, "draft")
    body = {"action": "verify", "version": r["version"], "repair": new}
    await claim(api, ids[0], status=409, **body)
    await k.state(api, new)
    await claim(api, ids[0], **body)
    a, b = await get(api, "/team", 2)
    assert a["state"] == "verify" and a["history"][-1]["repair"] == new
    old, other = await get(api)
    assert b["state"] == "open" and "30s" in old["text"] and "30s" not in other["text"]


async def config(api, sessions):
    await k.state(api, await k.document(api, sessions, "production login.timeout=30s"))
    return await report(api, "生产 login.timeout 配置")


async def test_291(api, sessions):
    item = await config(api, sessions)
    path = f"/{item['id']}/retry"
    await k.state(api, await k.document(api, sessions, "production login.timeout=45s"))
    await post(api, path, confirm=False, status=422)
    await post(api, path, uid=2, confirm=True, status=404)
    r = await post(api, path, confirm=True)
    assert "30s" in r["text"] and "45s" in r["retry"]["rows"][0]["text"]
    assert r["refs"][0]["key"] != r["retry"]["rows"][0]["refs"][0]["key"]
    assert (await get(api))[0]["retry"] == r["retry"]


async def test_291_research(api, sessions, monkeypatch):
    from app.db.models import Membership
    from app.jobs import research_model

    calls = []
    monkeypatch.setattr(research_model, "prioritize", lambda *a: calls.append(1))
    fid, ids = await pair(api, sessions)
    path = "/" + fid + "/retry"
    await k.publish(api, sessions, ids[0], {"login.py": b"def login(): return 88"})
    r = await post(api, path, confirm=True)
    assert "return 88" in str(r["retry"]) and "return 1" in r["text"]
    with sessions.begin() as s:
        s.delete(s.get(Membership, (2, 1)))
    await post(api, path, confirm=True, status=404)
    assert not calls and not await get(api)


async def test_292(api, sessions):
    a = await config(api, sessions)
    b = await report(api, "生产 login.timeout 配置是多少")
    items = [a, b]
    for x in items:
        await share(api, x["id"])
    assert (await get(api, "/gaps", 2))["groups"][0]["count"] == 2
    for i, x in enumerate(items):
        url = f"/{x['id']}"
        r = await post(api, url + "/retry", confirm=True)
        body = {"retry": r["retry"]["id"], "resolved": i == 0, "note": "核对结果"}
        await post(api, url + "/decision", uid=2, status=404, **body)
        for _ in range(2):
            await post(api, url + "/decision", **body)
    assert (await get(api, "/gaps", 2))["total"] == 1
    (row,) = await get(api, "/team", 2)
    assert row["state"] == "reopened" and len(row["history"]) == 1
    await post(api, url + "/decision", status=409, **dict(body, resolved=True))
    fresh = await post(api, url + "/retry", confirm=True)
    await post(api, url + "/decision", retry=fresh["retry"]["id"], resolved=True, note="")
    assert not await get(api, "/team", 2)
    a, b = await get(api)
    assert b["state"] == "resolved" and len(b["history"]) == 2 and b["retry"]["rows"][0]["refs"]


async def test_285_unbound_clarification(api, sessions):
    from test_phase25 import CERT, POOL

    sid = await k.create(api)
    await k.publish(api, sessions, sid, {"pool.md": POOL.encode(), "cert.md": CERT.encode()})
    for row in await k.call(api):
        await k.review(api, await k.propose(api, [k.span(row["key"], 1, 5)]))
    grant = f"sources/{sid}/readers/1"
    assert (await api("PUT", grant)).is_success
    row = (
        await k.call(
            api, "/ask?snapshot=true", {"topic": "登录", "question": "登录超时有什么经验"}, 1
        )
    )[0]
    assert not row["refs"] and "连接池" in row["text"]
    item = await post(
        api, origin="knowledge", answer=str(row["answer_id"]), position="0", kind="missing"
    )
    preview = await post(api, f"/{item['id']}/preview")
    assert "连接池" not in str(preview) and "证书" not in str(preview)
    assert (await api("DELETE", grant)).is_success
    assert not await get(api)
    await post(api, f"/{item['id']}/preview", status=404)
