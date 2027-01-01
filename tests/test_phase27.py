import test_knowledge as base
from app.jobs.research import execute

runtime = base.runtime
api = base.api
sessions = base.sessions
anyio_backend = base.anyio_backend
pytestmark = base.pytestmark


async def ask(api, sessions, q="登录超时", projects=(1, 2), **options):
    r = await api(
        "POST", "/api/research", 2, json=dict(projects=list(projects), question=q, **options)
    )
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert execute(sessions, tid) == "done"
    return (await api("GET", f"/api/research/{tid}", 2)).json()


async def test_264(api, sessions):
    from app.db.models import KnowledgeEntry

    base.projects(sessions)
    bad = await api(
        "POST", "/api/research", 2, json={"projects": [1, 2], "target": 3, "question": "登录"}
    )
    assert bad.status_code == 422
    with sessions() as s:
        assert not s.query(KnowledgeEntry).filter_by(action="research").count()
    assert (await ask(api, sessions, projects=[1, 2, 3], target=3))["target"] == 3
    assert (await ask(api, sessions))["target"] is None


async def test_272(api, sessions):
    from app.db.models import Membership

    ids = await base.pair(api, sessions)
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
    for pid, sid in enumerate(ids, 1):
        assert (await base.at(api, pid)("PUT", f"sources/{sid}/readers/1")).is_success
    body = {"projects": [1, 2], "question": "login", "target": 2}

    async def run():
        r = await api("POST", "/api/research", 1, json=body)
        tid = r.json()["id"]
        assert execute(sessions, tid) == "done"
        return tid

    body.update(parent=await run(), clue="只看生产高峰期")
    tid = await run()
    url = f"/api/research/{tid}"
    paths = ["", "/cache", "/events", "/export", "/references/0/0"]
    for path in paths:
        assert (await api("GET", url + path, 1)).is_success
        assert (await api("GET", url + path, 2)).status_code == 404
    await base.publish(api, sessions, ids[0], {"login.py": b"def login():return 9"})
    assert (await api("POST", "/api/research", 1, json=body)).status_code == 409
    assert (await api("DELETE", f"sources/{ids[0]}/readers/1")).is_success
    for path in paths:
        assert (await api("GET", url + path, 1)).status_code == 404
    assert (await api("GET", "/api/research", 1)).json() == []


async def test_273(api, sessions):
    base.projects(sessions)
    sid = await base.create(api)
    pool = "类型：故障复盘\n现象：登录超时\n原因：连接池耗尽\n条件：生产环境且连接池耗尽\n处理：扩容连接池\n结果：恢复正常"
    await base.publish(api, sessions, sid, {"case.md": pool.encode()})
    (row,) = await base.call(api)
    await base.review(api, await base.propose(api, [base.span(row["key"], 1, 6)]))
    b = base.at(api, 2)
    key = await base.document(
        b,
        sessions,
        "类型：已解决工单\n现象：登录超时\n经过：证书变更后超时，回滚后恢复\n处理：回滚\n结果：已恢复",
    )
    await base.review(b, await base.propose(b, [base.span(key, 1, 5)]))
    target = base.at(api, 3)

    async def run():
        return await ask(api, sessions, "登录超时有什么经验", projects=[1, 2, 3], target=3)

    await base.state(target, await base.document(target, sessions, "运行记录：生产环境登录超时"))
    r = await run()
    assert "连接池耗尽" in r["suggestion"] and "候选做法" not in r["suggestion"]
    assert "根因：未知" in r["groups"][1]["incidents"][0]["text"]
    await base.state(
        target, await base.document(target, sessions, "运行记录：生产环境登录超时，连接池耗尽")
    )
    r = await run()
    assert (
        r["suggestion"].count("候选做法") == 1
        and "扩容" in r["suggestion"]
        and "回滚" not in r["suggestion"]
    )
    assert (await api("PATCH", f"sources/{sid}", json={"enabled": False})).is_success
    after = await run()
    assert "扩容" not in str(after) and "p1" not in after["suggestion"]
    assert "incidents" not in after["groups"][0] and not after["groups"][0]["refs"]


async def test_266_270_cross_project(api, sessions):
    base.projects(sessions)
    q = "登录超时有什么经验"
    for pid in (1, 2):
        local = base.at(api, pid)
        conf = await base.document(local, sessions, f"生产 login.timeout={pid * 30}s", "config.md")
        await base.state(local, conf, date="2025-01-01")
        if pid == 1:
            text = "问题：登录\n候选：密码、扫码\n决定：扫码\n原因：成本低"
            key = await base.document(local, sessions, text, "adr.md")
            await base.state(local, key)
            await base.call(
                local, "/decisions", {"ref": base.span(key, 1, 4), "stage": "confirmed"}
            )
        for i, env in enumerate(("生产高峰期", "测试高峰期")):
            op = "身份验证" if pid == 1 else "登录"
            text = f"类型：故障复盘\n模块：{op}\n别名：登录\n现象：{op}超时\n条件：{env}"
            key = await base.document(local, sessions, text, f"{i}.md")
            await base.review(local, await base.propose(local, [base.span(key, 1, 5)]))
    config = await ask(api, sessions, "比较生产 login.timeout 配置")
    for pid, g in enumerate(config["groups"], 1):
        assert f"{pid * 30}s" in g["comparison"]["configuration"]["text"]
        assert "2025-01-01" in str(g["comparison"])
    a, b = (await ask(api, sessions, "登录选型"))["groups"]
    assert (
        "成本低" in a["comparison"]["decision"]["text"] and not b["comparison"]["decision"]["refs"]
    )
    first = await ask(api, sessions, q)
    assert all(len(g["incidents"]) == 2 for g in first["groups"])
    follow = await ask(api, sessions, q, parent=first["id"], clue="只看生产高峰期，根因确认是证书")
    for g in follow["groups"]:
        assert len(g["incidents"]) == 1 and "测试高峰" not in str(g) and "证书" not in str(g)


async def test_265_confirm_once(api, sessions):
    base.projects(sessions)
    for i, m in enumerate(("认证网关", "会话建立")):
        text = f"类型：故障复盘\n模块：{m}\n现象：请求超时"
        key = await base.document(api, sessions, text, f"incident{i}.md")
        await base.review(api, await base.propose(api, [base.span(key, 1, 3)]))
    initial = await ask(api, sessions)
    assert len(initial["groups"][0]["choices"]) == 2
    selected = await ask(api, sessions, parent=initial["id"], choices={"1": "会话建立"})
    assert len(selected["groups"][0]["incidents"]) == 1 and "认证网关" not in str(selected)
    assert (await ask(api, sessions))["groups"][0]["choices"] == initial["groups"][0]["choices"]


async def test_270_running_filter(api, sessions):
    base.projects(sessions)
    text = "运行记录：测试登录超时\n运行记录：生产高峰期登录超时\n运行记录：生产高峰期登录成功"
    key = await base.document(api, sessions, text)
    await base.state(api, key)
    first = await ask(api, sessions, target=1)
    result = await ask(api, sessions, parent=first["id"], clue="只看生产高峰期", target=1)
    group = result["groups"][0]
    assert len(group["refs"]) == 1 and group["refs"][0]["first"] == 2
    assert "测试登录" not in str(result) and "登录成功" not in str(result)


async def test_266_expired(api, sessions):
    base.projects(sessions)
    key = await base.document(api, sessions, "production login.timeout=11s")
    await base.state(api, key)
    await base.call(
        api,
        "/facts",
        {
            "ref": base.span(key),
            "topic": "login.timeout",
            "value": "11s",
            "environment": "production",
            "end": "2001-02-03",
        },
    )
    group = (await ask(api, sessions, "生产 login.timeout 配置"))["groups"][0]
    assert "11s" not in str(group) and not group["refs"]
