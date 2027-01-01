import asyncio

import pytest
import test_knowledge as base
from app.jobs import extract
from app.knowledge import catalog as kb

runtime = base.runtime
api = base.api
sessions = base.sessions
anyio_backend = base.anyio_backend
pytestmark = base.pytestmark
call = base.call


def run_all(sessions):
    with sessions() as s:
        ids = [x.id for x in kb.entries(s, 1, "extract")]
    for eid in ids:
        extract.run(sessions, eid)
    with sessions() as s:
        return list(kb.latest(s, 1, "candidate").values())


async def test_278(api, sessions):

    from app.jobs.worker import app
    from local_data import isolated_broker
    from test_phase3 import consumer

    files = {f"{i}.md": f"工单{i} 用户反馈登录超时。".encode() for i in range(3)}
    await base.imported(api, sessions, files)
    with isolated_broker():
        with consumer("documents", "app.jobs.worker:app"), sessions.begin() as s:
            assert extract.dispatch(s, app) == 3
        with consumer("documents", "app.jobs.worker:app") as proc:
            with sessions.begin() as s:
                extract.dispatch(s, app, delay=0)
            for _ in range(160):
                assert proc.poll() is None
                with sessions() as s:
                    if len(kb.latest(s, 1, "candidate")) == 3:
                        break
                await asyncio.sleep(0.15)
            else:
                raise AssertionError("worker did not finish")
    files["1.md"] = "用户反馈上传失败。".encode()
    await base.imported(api, sessions, files)
    with sessions() as s:
        assert len(kb.latest(s, 1, "extract")) == 4
    assert len(run_all(sessions)) == len(run_all(sessions)) == 4
    sid = await base.create(api)
    await base.publish(api, sessions, sid, {"case.md": "用户反馈登录失败。".encode()})
    assert (await api("PATCH", f"sources/{sid}", json={"enabled": False})).is_success
    assert len(run_all(sessions)) == 4


async def test_279(api, sessions):
    from app.db.models import Membership

    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    await base.document(api, sessions, "用户反馈登录超时。")
    (row,) = run_all(sessions)
    path = f"/candidates/{row.id}"
    body = {
        "action": "approved",
        "reason": "核对",
        "values": {"symptom": "登录超时", "cause": "拥塞"},
        "lines": {"symptom": 1},
    }
    await call(api, path, body, 1, 403)
    await call(api, path, body, 2, 422)
    body["values"].pop("cause")
    saved = await call(api, path, dict(body, action="hold"))
    await call(api, path, body, 3, 409)
    assert saved["actor"] == 2 and saved["time"] and saved["reason"] == "核对"


async def submit(api, row, action="approved"):
    data = row.data if hasattr(row, "data") else row
    eid = row.id if hasattr(row, "data") else row["id"]
    body = {
        "action": action,
        "reason": "逐项核对",
        "values": data["values"],
        "lines": {k: r["first"] for k, r in data["proof"].items()},
    }
    return await call(api, f"/candidates/{eid}", body)


async def ask(api, q):
    return await call(api, "/ask", {"topic": "登录", "question": q}, 1)


async def test_280(api, sessions):
    key = await base.document(
        api, sessions, "## 议题一：登录\n提出密码和单点认证，最终决定采用单点认证。"
    )
    (row,) = run_all(sessions)
    q = "为什么选型"
    before = await ask(api, q)
    assert not before[0]["refs"]
    returned = await submit(api, row, "returned")
    assert await ask(api, q) == before
    await submit(api, returned)
    await base.state(api, key, date="2099-01-01")
    assert await ask(api, q) == before
    await base.state(api, key)
    answer = await ask(api, q)
    assert "单点认证" in answer[0]["text"] and "未说明" in answer[0]["text"]
    for i, (text, q, expected) in enumerate(
        [
            ("用户反馈登录超时。排查确认根因是拥塞。", "登录超时有什么经验", "拥塞"),
            ("登录模块于2026-01-09实际发布。", "何时上线", "2026-01-09"),
        ]
    ):
        k = await base.document(api, sessions, text, f"{i}.md")
        await base.state(api, k)
        row = next(e for e in run_all(sessions) if e.data["ref"]["key"] == k)
        assert not (await ask(api, q))[0]["refs"]
        await submit(api, row)
        assert expected in (await ask(api, q))[0]["text"]


async def test_281(api, sessions):
    sid = await base.create(api)
    await base.publish(api, sessions, sid, {"design.md": b"design login"})
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    other = await base.create(api, "src")
    await base.publish(
        api, sessions, other, {"a.py": b"def login():return 1", "b.py": b"def login():return 2"}
    )
    assert (await api("PUT", f"sources/{other}/readers/1")).is_success
    await base.imported(
        api,
        sessions,
        {"req.md": b"req login", "incident.md": b"fault login", "fix.md": b"fix login"},
    )
    keys = {r["path"]: r["key"] for r in await call(api)}
    names = ["req.md", "design.md", "a.py", "incident.md", "fix.md"]
    kinds = ["需求", "设计", "源码", "故障", "解决方案"]
    for i, relation in enumerate(["设计依据", "实现", "涉及", "解决"]):
        body = {
            "left": base.span(keys[names[i]]),
            "right": base.span(keys[names[i + 1]]),
            "relation": relation,
            "left_kind": kinds[i],
            "right_kind": kinds[i + 1],
        }
        await call(api, "/connections", body, 1, 403)
        await call(api, "/connections", body)
    rows = await call(api, "/connections", uid=1)
    assert [r["right"]["path"] for r in rows] == names[1:] and "b.py" not in str(rows)
    assert (await api("DELETE", f"sources/{sid}/readers/1")).is_success
    visible = await call(api, "/connections", uid=1)
    assert len(visible) == 2 and "design" not in str(visible) and "设计" not in str(visible)


async def test_282(api, sessions):
    text = "## 工单 A-1\n用户反馈登录超时。确认根因是拥塞。\n## 工单 B-2\n用户反馈上传超时。确认根因是拥塞。"
    key = await base.document(api, sessions, text)
    other = await base.document(api, sessions, "用户反馈检索超时。", "other.md")
    for k in (key, other):
        await base.state(api, k)
    for r in run_all(sessions):
        await submit(api, r)
    original = await call(api, "/experiences", uid=1)
    assert len(original) == 3
    old = await call(api, "/read", original[0]["refs"][0], 1)
    new = await base.document(api, sessions, text.replace("拥塞", "连接池耗尽"))
    await base.state(api, new)
    run_all(sessions)
    rows = await call(api, "/candidates")
    again = [r for r in rows if r["state"] == "recheck"]
    assert len(again) == 2 and all("拥塞" in r["diff"] and "连接池耗尽" in r["diff"] for r in again)
    assert len(await call(api, "/experiences", uid=1)) == 1
    await submit(api, again[0])
    assert {r["symptom"] for r in await call(api, "/experiences", uid=1)} == {
        "登录超时",
        "检索超时",
    }
    assert await call(api, "/read", original[0]["refs"][0], 1) == dict(old, current=False)
    await base.state(api, new, "retired")
    await base.state(api, new)
    assert len(await call(api, "/experiences", uid=1)) == 1
    await submit(
        api,
        next(r for r in await call(api, "/candidates") if r["values"].get("symptom") == "登录超时"),
    )
    assert len(await call(api, "/experiences", uid=1)) == 2


@pytest.mark.parametrize("runtime", ["offline_research"], indirect=True)
async def test_283(api, sessions, runtime, tmp_path, monkeypatch):
    import time

    import test_phase6 as qa
    from app.db.models import ModelConfiguration
    from app.jobs.worker import app
    from local_data import isolated_broker
    from test_phase3 import consumer
    from test_phase27 import ask as research

    base.projects(sessions)
    mid = await qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.active = model.verified = True
    sid = await base.create(api)
    docs = {
        "minutes.md": "会议日期：2026-10-01\n## 议题一：登录\n提出密码和单点认证，最终决定采用单点认证。",
        "ticket.md": "## 工单 T-9\n用户反馈上传超时。工程师改用分片上传。",
        "report.md": "## 工单 R-7\n生产高峰期出现登录超时。确认根因是连接池耗尽。\n采取扩容连接池，随后恢复正常。",
    }
    expected = {
        "minutes.md": {
            "question": "登录",
            "options": "密码和单点认证",
            "choice": "单点认证",
            "date": "2026-10-01",
        },
        "ticket.md": {"symptom": "上传超时"},
        "report.md": {
            "symptom": "登录超时",
            "cause": "连接池耗尽",
            "fix": "扩容连接池",
            "condition": "生产高峰期",
            "result": "恢复正常",
        },
    }

    async def publish(n):
        await base.publish(api, sessions, sid, {k: v.encode() for k, v in docs.items()})
        with isolated_broker(), consumer("documents", "app.jobs.worker:app") as worker:
            with sessions.begin() as s:
                assert extract.dispatch(s, app) == n
            for _ in range(200):
                assert worker.poll() is None
                with sessions() as s:
                    if len(kb.latest(s, 1, "extract")) == len(kb.latest(s, 1, "extracted")):
                        break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("missing receipts")
        return await call(api, "/candidates")

    rows = await publish(3)
    assert len(rows) == len(run_all(sessions)) == 3
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    for r in rows:
        start = time.perf_counter()
        path = r["original"]["path"]
        assert r["values"] == expected[path]
        for field, value in r["values"].items():
            p = r["proof"][field]
            assert p["key"] == r["ref"]["key"] and value in (await call(api, "/read", p))["text"]
        await base.state(api, r["ref"]["key"])
        if path == "ticket.md":
            r = await submit(api, r, "returned")
            r["values"]["fix"] = "分片上传"
            r["proof"]["fix"] = dict(r["ref"], first=2, last=2)
        await submit(api, r)
        print("REVIEW", path, round(1000 * (time.perf_counter() - start)), "ms")
    assert "单点认证" in (await ask(api, "为什么选型"))[0]["text"]
    assert "扩容连接池" in (await ask(api, "登录超时有什么经验"))[0]["text"]
    result = await research(api, sessions, "登录超时有什么经验")
    link = f"/api/research/{result['id']}/references/0/0"
    old = (await api("GET", link, 2)).json()
    assert "扩容连接池" in old["text"]
    docs["report.md"] = docs["report.md"].replace("扩容连接池", "降低并发")
    changed = [x for x in await publish(1) if x["state"] == "recheck"]
    assert len(changed) == 1 and "降低并发" in changed[0]["diff"]
    start = time.perf_counter()
    await base.state(api, changed[0]["ref"]["key"])
    assert not (await ask(api, "登录超时有什么经验"))[0]["refs"]
    await submit(api, changed[0])
    print("REVIEW report-v2", round(1000 * (time.perf_counter() - start)), "ms")
    assert "降低并发" in (await ask(api, "登录超时有什么经验"))[0]["text"]
    assert (await api("GET", link, 2)).json() == old
    assert len(run_all(sessions)) == 4
    assert not (tmp_path / "calls").exists()
    print("RECEIVER 0")


async def test_278_failed_parse(api, sessions, monkeypatch):
    key = await base.document(api, sessions, "用户反馈登录超时。")

    def fail(*args):
        raise ValueError("parser failed")

    with monkeypatch.context() as scoped:
        scoped.setattr(extract.extraction, "extract", fail)
        with pytest.raises(ValueError, match="parser failed"):
            run_all(sessions)
    assert (await call(api, "/read", base.span(key), 1))["text"] == "用户反馈登录超时。"
    assert len(run_all(sessions)) == 1


async def test_282_replacement(api, sessions):
    for path, reason in [("one.md", "拥塞"), ("two.md", "资源不足")]:
        key = await base.document(
            api, sessions, "## 工单 T-1\n用户反馈登录超时。确认根因是" + reason + "。", path
        )
        run_all(sessions)
        if path == "one.md":
            old = key
            await base.state(api, old)
            await submit(api, (await call(api, "/candidates"))[0])
    await call(api, "/replace", {"old": old, "new": key})
    (row,) = await call(api, "/candidates")
    assert row["state"] == "recheck" and "资源不足" in row["diff"]
    assert not await call(api, "/experiences", uid=1)
    await submit(api, row)
    assert (await call(api, "/experiences", uid=1))[0]["cause"] == "资源不足"
