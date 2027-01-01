"""Identical site-only probe for the p220 and p241 applications."""

import pytest
import test_knowledge as k

api = k.api
sessions = k.sessions
anyio_backend = k.anyio_backend
pytestmark = k.pytestmark


@pytest.mark.parametrize("restore", [1, 2])
async def test_296(api, sessions, restore):
    doc = await k.document(api, sessions, "标题\nproduction login.timeout=30s")
    sid = await k.create(api)
    await k.publish(api, sessions, sid, {"login.py": b"# test\ndef login(): return 1"})
    grant = f"sources/{sid}/readers/1"
    assert (await api("PUT", grant)).is_success
    rows = await k.call(api, uid=1)
    code = next(r["key"] for r in rows if r["path"] == "login.py")
    for key, text in [(doc, "production login.timeout=30s"), (code, "def login(): return 1")]:
        ref = await k.call(api, "/read", k.span(key, 2, 2), 1)
        assert ref["text"].strip() == text and ref["first"] == ref["last"] == 2
    assert (await api("DELETE", grant)).is_success
    await k.call(api, "/read", k.span(code, 2, 2), 1, 404)
    assert [r["key"] for r in await k.call(api, uid=1)] == [doc]
    print("restore", restore, "same document, source and revocation")


async def test_298_common_route(api, sessions):
    key = await k.document(api, sessions, "生产配置\nproduction login.timeout=30s")
    await k.state(api, key)
    rows = await k.call(
        api, "/ask", {"topic": "login.timeout", "question": "生产 login.timeout 配置"}, 1
    )
    assert isinstance(rows, list)
    refs = [(r["path"], r["first"], r["last"]) for row in rows for r in row["refs"]]
    print("offline first result", [row["text"] for row in rows], refs)
