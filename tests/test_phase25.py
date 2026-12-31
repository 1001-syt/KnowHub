"""Phase 25 replay. Each case starts with fresh projects and reads the original lines."""

import pytest
import test_knowledge as k
from app.jobs.research import execute
from test_knowledge import (
    at,
    call,
    create,
    document,
    projects,
    propose,
    publish,
    review,
    span,
    state,
)

runtime = k.runtime
api = k.api
sessions = k.sessions
anyio_backend = k.anyio_backend
pytestmark = k.pytestmark

POOL = "类型：故障复盘\n现象：登录超时\n原因：连接池耗尽\n处理：扩容连接池\n条件：高峰"
CERT = "类型：已解决工单\n现象：登录超时\n原因：证书变更\n处理：更新信任链\n条件：换证后"
UPLOAD = "类型：故障复盘\n现象：上传超时\n处理：分片上传"
TWO = "类型：故障复盘\n现象：登录超时" + "\n" * 18 + "类型：已解决工单\n现象：上传超时"
GUIDE = "接入指南\n登录配置采用单点认证"
RATE = {
    "table.py": "def rate_limit(table):\n    return reserve(table)",
    "empty.py": "def rate_limit():\n    # 限流\n    pass",
    "call.py": "def show():\n    return rate_limit()",
    "real.py": "def rate_limit(requests_per_minute):\n    if requests_per_minute > 60:\n        return 429\n    return 200",
}


async def checked(api, key, text, a=1, b=None):
    ref = span(key, a, b or len(text.splitlines()))
    assert (await call(api, "/read", ref))["text"] == "".join(
        text.splitlines(keepends=True)[a - 1 : b]
    )
    return ref


async def approved(api, sessions, text, path):
    key = await document(api, sessions, text, path)
    return await review(api, await propose(api, [await checked(api, key, text)]))


async def compare(api, sessions, q):
    r = await api("POST", "/api/research", 2, json={"question": q, "projects": [1, 2]})
    tid = r.json()["id"]
    assert execute(sessions, tid) == "done"
    result = await api("GET", f"/api/research/{tid}", 2)
    assert result.status_code == 200
    return result.json()["groups"]


async def ask(api, topic, q, uid=2):
    return await call(api, "/ask", {"topic": topic, "question": q}, uid)


async def configs(api, sessions, extra=""):
    projects(sessions)
    for pid, value in enumerate((30, 60), 1):
        scope = at(api, pid)
        text = f"生产配置\nproduction login.timeout={value}s" + extra
        sid = await create(api, pid=pid)
        await publish(scope, sessions, sid, {"config.md": text.encode()})
        (row,) = await call(scope)
        await state(scope, row["key"])
        await checked(scope, row["key"], text)


async def mixed(api, sessions):
    topic = "login.timeout"
    for v in ("30s", "60s"):
        text = f"production {topic}={v}"
        key = await document(api, sessions, text, v + ".md")
        await state(api, key)
        await call(
            api,
            "/facts",
            {
                "ref": await checked(api, key, text),
                "topic": topic,
                "environment": "production",
                "value": v,
            },
        )
    adr = "问题：login.timeout\n候选：A、B\n决定：B\n原因：延迟低"
    key = await document(api, sessions, adr, "adr.md")
    await state(api, key)
    await call(api, "/decisions", {"ref": await checked(api, key, adr), "stage": "confirmed"})
    log = "login.timeout 已上线 2025-04-01"
    key = await document(api, sessions, log, "status.md")
    await checked(api, key, log)
    await call(api, "/classify", {"key": key, "kind": "development"})
    await state(api, key)
    return key


MIX = "生产超时值是多少，为什么选型，何时上线"
CONFIG = "比较生产 login.timeout 配置"
PLAN = ("当前方案", "现行方案", "现在用什么方案")


async def code(api, sessions, files):
    sid = await create(api)
    await publish(api, sessions, sid, {p: v.encode() for p, v in files.items()})
    for row in await call(api):
        await checked(api, row["key"], files[row["path"]])
    return await ask(api, "rate_limit", "是否实现限流")


@pytest.mark.parametrize("group", range(1, 8))
async def test_240_replay(api, sessions, group):
    if group in (1, 2, 4):
        if group == 4:
            await configs(api, sessions)
            q = CONFIG
        else:
            projects(sessions)
            cases = [UPLOAD] if group == 1 else [POOL, CERT]
            for i, text in enumerate(cases):
                await approved(api, sessions, text, f"{i}.md")
            q = "登录超时有什么经验"
        groups = await compare(api, sessions, q)
        if group == 1:
            assert "分片上传" not in str(groups) and "未找到相关经验" in str(groups[0])
        elif group == 2:
            one, two = groups[0]["incidents"]
            assert "连接池耗尽" in one["text"] and "信任链" not in one["text"]
            assert "证书变更" in two["text"] and "扩容" not in two["text"]
            assert "哪种" in groups[0]["comparison"]["incident"]["text"]
            for incident, source in [(one, POOL), (two, CERT)]:
                assert groups[0]["refs"][incident["refs"][0]]["text"] == source
        else:
            for pid, g in enumerate(groups, 1):
                fact = g["comparison"]["configuration"]
                assert f"{pid * 30}s" in fact["text"] and "运行值未核实" in fact["text"]
                assert g["refs"][fact["refs"][0]]["first"] == 2
    elif group == 3:
        key = await document(api, sessions, TWO)
        rows = [await propose(api, [await checked(api, key, TWO, n, n + 1)]) for n in (1, 20)]
        assert rows[0]["event_id"] != rows[1]["event_id"]
        assert [x["symptom"] for x in rows] == ["登录超时", "上传超时"]
    else:
        if group == 5:
            key = await document(api, sessions, GUIDE, "登录.md")
            await checked(api, key, GUIDE)
            await state(api, key)
            rows = [(await ask(api, "登录", q))[0] for q in PLAN]
        elif group == 6:
            await mixed(api, sessions)
            rows = await ask(api, "login.timeout", MIX)
        else:
            rows = await code(api, sessions, RATE)
        if group == 5:
            assert all(
                r["refs"][0]["first"] == 2 and r["text"] == "登录配置采用单点认证" for r in rows
            )
        elif group == 6:
            assert [r["kind"] for r in rows] == ["conflict", "decision", "development"]
            assert "30s / 60s" in rows[0]["text"] and "延迟低" in rows[1]["text"]
            assert "2025-04-01" in rows[2]["text"]
        else:
            assert len(rows) == 4
            for row in rows:
                ref = row["refs"][0]
                assert ref["text"] == RATE[ref["path"]]
                assert ("已核实限流" in row["text"]) == (ref["path"] == "real.py")
                assert ("未核实" in row["text"]) == (ref["path"] != "real.py")


async def test_241_migrate(api, sessions):
    from runpy import run_path

    from app.knowledge import catalog as kb

    migrate = run_path("backend/alembic/versions/p241_events.py")["migrate"]
    key = await document(api, sessions, POOL)
    refs = [span(key, 1, 5)]
    with sessions.begin() as s:
        original = []
        data = {"refs": refs, "symptom": "登录超时", "cause": None, "fix": None, "condition": None}
        for status in ("approved", "pending", "approved"):
            x = kb.record(s, 1, 2, "experience", "old", state=status, **data)
            original.append(kb.describe(x))
            data["previous"] = x.id
        other = kb.record(
            s, 2, 5, "experience", "old", state="approved", refs=refs, symptom="登录超时"
        )
        for _ in range(2):
            kb.record(
                s, 1, 2, "experience", "ambiguous", state="approved", refs=refs, symptom="登录超时"
            )
        assert [migrate(s.connection()), migrate(s.connection())] == [6, 0]
        s.expire_all()
        rows = list(kb.entries(s, 1, "experience"))
        assert len(rows) == 5
        events = {r.data["event_id"] for r in rows[:3]}
        assert len(events) == 1 and other.data["event_id"] not in events
        assert all(r.data["identity_review"] for r in rows[3:])
        for row, before in zip(rows[:3], original, strict=True):
            after = kb.describe(row)
            after.pop("event_id")
            assert after == before
    assert len(await call(api, "/experiences")) == 1
    for row in original:
        url = f"/experiences/{row['id']}"
        result = await call(api, url)
        assert result["id"] == row["id"] and result["evidence"][0]["text"] == POOL
        if row["state"] == "pending":
            await call(api, url, uid=1, status=404)


async def test_242_events(api, sessions):
    import asyncio

    key = await document(api, sessions, TWO)
    refs = [span(key, 1, 1), span(key, 2, 2)]
    a, b = await asyncio.gather(propose(api, refs), propose(api, refs[::-1] + refs))
    assert a == b and len(a["refs"]) == 2
    c = await propose(api, [span(key, 20, 21)])
    assert a["event_id"] != c["event_id"] and c["symptom"] == "上传超时"
    assert len(await call(api, "/experiences?review=true")) == 2
    await review(api, a)
    await review(api, c, "returned")
    assert len(await call(api, "/experiences")) == 1
    for label in ("工单号：K1", "小节标识：anchor"):
        versions = []
        for n in range(2):
            text = POOL + "\n" + label + "\n备注：" + str(n)
            key = await document(api, sessions, text)
            versions.append(await propose(api, [span(key, 1, 7)]))
        assert versions[0] == versions[1]


async def test_243_supplement(api, sessions):
    before = await approved(api, sessions, POOL, "login.md")
    path = "/events/" + before["event_id"] + "/evidence"
    detail = "/experiences/" + str(before["id"])
    copy = await call(api, detail, uid=1)
    extra = await document(api, sessions, CERT, "review.md")
    body = {"refs": [span(extra, 1, 5)]}
    await call(api, path, body, uid=1, status=403)
    pending = await call(api, path, body)
    assert pending["state"] == "pending" and len(pending["refs"]) == 2
    assert await call(api, "/experiences", uid=1) == [before]
    after = await review(api, pending)
    assert len((await call(api, "/experiences", uid=1))[0]["refs"]) == 2
    rejected = await document(api, sessions, "其他工单", "extra.md")
    await review(api, await call(api, path, {"refs": [span(rejected)]}), "returned")
    assert await call(api, "/experiences", uid=1) == [after]
    assert await call(api, detail, uid=1) == copy
    (fact,) = await ask(api, "登录", "登录超时有什么经验", uid=1)
    assert [r["text"] for r in fact["refs"]] == [POOL, CERT]


async def test_244_scope(api, sessions):
    projects(sessions)
    await approved(api, sessions, UPLOAD, "upload.md")
    q = "登录超时有什么经验"
    url = "/experiences?q=" + q
    assert await call(api, url, uid=1) == []
    first = (await compare(api, sessions, q))[0]
    assert "分片上传" not in str(first)
    sid = await create(api)
    await publish(api, sessions, sid, {"login.md": POOL.encode()})
    key = next(x["key"] for x in await call(api) if x["source_id"] == sid)
    pending = await propose(api, [span(key, 1, 5)])
    path = f"sources/{sid}/readers/1"
    await api("PUT", path)
    assert await call(api, url, uid=1) == []
    ok = await review(api, pending)
    assert await call(api, url, uid=1) == [ok]
    assert "分片上传" not in str(await compare(api, sessions, q))
    await api("DELETE", path)
    assert await call(api, url, uid=1) == []
    await state(api, key, "retired")
    assert await call(api, url) == []


async def test_245_cases(api, sessions):
    projects(sessions)
    for i, text in enumerate([POOL, CERT]):
        await approved(api, sessions, text, str(i) + ".md")
    q = "登录超时有什么经验"
    group = (await compare(api, sessions, q))[0]
    assert "哪种" in group["comparison"]["incident"]["text"]
    first, second = group["incidents"]
    for i, (case, source) in enumerate([(first, POOL), (second, CERT)]):
        assert group["refs"][case["refs"][0]]["text"] == source
        assert all(line.split("：")[1] in case["text"] for line in source.splitlines()[1:])
        assert ("证书" if i == 0 else "连接池") not in case["text"]
    assert len(await ask(api, "登录", q)) == 3
    assert len(await ask(api, "登录", "登录超时")) == 3
    (only,) = await ask(api, "登录", q + "，只查连接池耗尽")
    assert "扩容" in only["text"] and "信任链" not in str(only)
    assert "未找到" in (await ask(api, "上传", "上传超时有什么经验"))[0]["text"]


@pytest.mark.parametrize("extra", ["", "\ntest login.timeout=90s\nproduction upload.timeout=80s"])
async def test_246_config(api, sessions, extra):
    await configs(api, sessions, extra)
    for pid, group in enumerate(await compare(api, sessions, CONFIG), 1):
        fact = group["comparison"]["configuration"]
        assert f"{pid * 30}s" in fact["text"] and "实际运行值未核实" in fact["text"]
        assert "90s" not in str(group) and "80s" not in str(group)
        (ref,) = group["refs"]
        assert fact["refs"] == [0] and ref["project_id"] == pid and ref["first"] == ref["last"] == 2
        assert ref["text"].strip() == f"production login.timeout={pid * 30}s"


async def test_247_body(api, sessions):
    key = await document(api, sessions, GUIDE, "登录.md")
    await state(api, key)
    for q in PLAN:
        (row,) = await ask(api, "登录", q)
        assert row["text"] == GUIDE.splitlines()[1] and row["refs"][0]["first"] == 2
    for text in ("接入指南", "# 登录采用单点认证\n登录配置指南"):
        next_key = await document(api, sessions, text, "登录.md")
        await call(api, "/replace", {"old": key, "new": next_key})
        key = next_key
        for q in PLAN:
            (row,) = await ask(api, "登录", q)
            assert not row["refs"] and "未说明" in row["text"]
    await k.test_239_business_history(api, sessions)


async def test_248_mix(api, sessions):
    log = await mixed(api, sessions)
    topic = "login.timeout"
    conflict, decision, status = await ask(api, topic, MIX)
    assert "30s / 60s" in conflict["text"] and len(conflict["refs"]) == 2
    assert "延迟低" in decision["text"] and "2025-04-01" in status["text"]
    assert await ask(api, topic, "为什么选型") == [decision]
    await state(api, log, "retired")
    second, reason, missing = await ask(api, topic, MIX)
    assert second["refs"] == conflict["refs"] and second["text"] == conflict["text"]
    assert reason == decision and not missing["refs"] and "缺少" in missing["text"]
    assert await call(api, "/history/" + str(conflict["history"])) == conflict


async def test_248_history(api, sessions):
    await k.test_230_resolution(api, sessions)


@pytest.mark.parametrize("path", ["table.py", "empty.py", "call.py"])
async def test_249_locations(api, sessions, path):
    (row,) = await code(api, sessions, {path: RATE[path]})
    assert row["kind"] == "location" and "未核实" in row["text"]
    assert row["refs"][0]["text"] == RATE[path]


async def test_250_paths(api, sessions):
    files = dict(RATE)
    files["real.py"] = files["real.py"].replace("    if", "    # window\n" * 14 + "    if")
    rows = await code(api, sessions, files)
    (proof,) = [r for r in rows if r["kind"] == "rate_limit"]
    ref = proof["refs"][0]
    assert ref["path"] == "real.py" and ref["last"] >= 17 and "return 429" in ref["text"]
    assert {r["refs"][0]["path"] for r in rows if r["kind"] == "location"} == set(RATE) - {
        "real.py"
    }


async def test_250_split(api, sessions):
    text = "def rate_limit(requests_per_minute):\n    if requests_per_minute > 60:\n        log()\n\ndef reject():\n    return 429"
    rows = await code(api, sessions, {"split.py": text})
    assert all(r["kind"] == "location" for r in rows) and "处理动作" in rows[0]["text"]


async def test_250_chat(api, sessions, monkeypatch):
    import test_source_agent as agent

    await agent.project(
        api, sessions, monkeypatch, {"real.py": RATE["real.py"].encode()}, allowed=False
    )
    result = agent.finish(await agent.begin(api, sessions, "rate_limit 是否实现限流"), sessions)
    assert "已核实限流" in result[0]["text"] and result[0]["refs"]


async def test_251_legacy(api, sessions):
    from runpy import run_path

    from app.db.models import Membership
    from app.knowledge import catalog, research

    projects(sessions)
    sid = await create(api)
    await publish(api, sessions, sid, {"case.md": POOL.encode()})
    grant = f"sources/{sid}/readers/1"
    await api("PUT", grant)
    with sessions.begin() as s:
        s.add(Membership(project_id=2, user_id=1, role="member"))
        s.flush()
        pins = research.pin(s, 1, [1, 2])
        items = catalog.catalog(s, 1, 1)
        loc = span(next(iter(items)), 1, 5)
        case = catalog.record(
            s,
            1,
            2,
            "experience",
            "legacy",
            state="approved",
            symptom="登录超时",
            cause="连接池耗尽",
            fix="扩容连接池",
            condition="高峰",
            refs=[loc],
        )
        task = catalog.record(
            s, 1, 1, "research", "private", projects=[1, 2], pins=pins, question="历史问题"
        )
        source = catalog.read(s, 1, items, loc)
        source.pop("uploaded_at")
        groups = [
            {
                "project_id": 1,
                "refs": [source],
                "comparison": {"incident": {"text": "旧回答", "refs": [0]}},
            },
            {"project_id": 2, "refs": []},
        ]
        catalog.record(
            s, 1, 1, "result", str(task.id), groups=groups, suggestion="历史建议", model_used=False
        )
    url = f"/api/research/{task.id}"
    old = (await api("GET", url, 1)).json()
    assert old["groups"] == groups
    with sessions.begin() as s:
        assert run_path("backend/alembic/versions/p241_events.py")["migrate"](s.connection()) == 1
    link = f"/experiences/{case.id}"
    before = await call(api, link, uid=1)
    assert before["evidence"][0]["text"] == POOL
    await review(api, await review(api, before, "edit", fix="修改后"))
    assert await call(api, link, uid=1) == before
    assert (await api("GET", url, 1)).json() == old
    await api("DELETE", grant)
    await call(api, link, uid=1, status=404)
    for suffix in ("", "/export", "/references/0/0", "/events", "/cache"):
        assert (await api("GET", url + suffix, 1)).status_code == 404
