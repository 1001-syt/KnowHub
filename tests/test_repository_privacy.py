"""Follow the same private connection through broker delivery and real offline pi."""

import httpx
import pytest
import test_phase6 as qa
import test_remote as remote
from app.db.models import ModelConfiguration
from app.jobs.repository_schedule import dispatch
from app.jobs.repository_sync import approve, sync
from redis import Redis
from test_source_agent import begin, finish

anyio_backend = remote.anyio_backend
api = remote.api
sessions = remote.sessions
host = remote.host
sample = remote.sample
runtime = qa.runtime
pytestmark = remote.pytestmark
ORIGINAL = httpx.HTTPTransport.handle_request


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_149_transport(
    api, sessions, clean_queue, sample, monkeypatch, runtime, tmp_path, caplog
):
    from app.jobs.worker import app, broker

    mid = await qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        s.get(ModelConfiguration, mid).verified = True
        s.get(ModelConfiguration, mid).active = True
    mocked = httpx.HTTPTransport.handle_request

    def route(self, req):
        if req.url.host == "127.0.0.1":
            return ORIGINAL(self, req)
        assert req.url.host == "api.github.com"
        if "/blobs/" in req.url.path:
            return httpx.Response(200, content=b"class Gate:\n    def nested(self): return 9")
        return mocked(self, req)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", route)
    sample["files"] = {"src/core.py": "1"}
    canary = "KH-REPO-CANARY-149"
    url = await remote.connect(api, token=canary)
    sid = int(url.split("/")[1])
    assert (await api("POST", url + "/sync")).is_success
    with sessions.begin() as s:
        dispatch(s, lambda key: app.send_task("knowhub.fetch", args=[key], queue="documents"))
    with Redis.from_url(broker()) as queue:
        raw = queue.lpop("documents")
        assert raw and canary.encode() not in raw
        import json
        from base64 import b64decode

        args, kwargs, _ = json.loads(b64decode(json.loads(raw)["body"]))
        assert (args, kwargs) == ([sid], {})
    first = sync(sessions, sid)
    with sessions.begin() as s:
        jid = approve(s, sid, first["id"], first["token"], 2)
    remote.consume(sessions, jid)
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    assert (await api("PUT", url + "/access", 1, json={"token": canary})).is_success
    assert (
        await api(
            "PUT",
            f"sources/{sid}/external-policy",
            json={"version": 0, "allowed": ["paths_symbols", "code"]},
        )
    ).is_success
    finish(await begin(api, sessions, "定位 nested"), sessions)
    assert (tmp_path / "calls").exists()
    assert not (tmp_path / "repository-leak").exists()
    assert canary not in caplog.text
