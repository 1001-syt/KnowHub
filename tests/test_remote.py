import httpx
import pytest
import test_sources as sources
from cryptography.fernet import Fernet

api = sources.api
sessions = sources.sessions
anyio_backend = sources.anyio_backend
pytestmark = sources.pytestmark

GH = "https://api.github.com"
GL = "https://gitlab.com/api/v4"


@pytest.fixture
def host(monkeypatch):
    monkeypatch.setenv("KH_MODEL_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("KH_REPOSITORY_APIS", GH + "," + GL)
    calls = []

    def handle(_, req):
        assert req.method == "GET"
        calls.append(req)
        return httpx.Response(200, json={"id": 81, "default_branch": "main"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return calls


async def connect(api, kind="github", **options):
    sid = await sources.create(api, kind=kind)
    url = f"sources/{sid}/repository"
    data = {"address": GH if kind == "github" else GL, "repository": "org/demo"} | options
    result = await api("PUT", url, json=data)
    assert result.status_code == 200, result.text
    return url


async def test_149(api, sessions, host, caplog):
    url = await connect(api, token="first-canary")
    body = {
        "address": GH,
        "repository": "org/demo",
        "token": "second-canary",
        "branch": "work/x",
        "scope": "src",
    }
    assert (await api("PUT", url, 1, json=body)).status_code == 403
    for address in ["http://localhost", GH + "@other.org", GL, GH + "/.."]:
        assert (await api("PUT", url, json=body | {"address": address})).status_code == 422
    result = await api("PUT", url, json=body)
    assert result.status_code == 200
    assert result.json()["credential"] is True
    assert (await api("GET", url)).json()["scope"] == "src"
    assert (await api("GET", url, 1)).status_code == 403
    assert [r.headers["authorization"] for r in host] == [
        "Bearer first-canary",
        "Bearer second-canary",
    ]
    assert "canary" not in result.text + caplog.text
    from app.db.models import Repository
    from app.repositories import token_for

    with sessions() as s:
        row = s.get(Repository, int(url.split("/")[1]))
        assert "canary" not in row.encrypted
        assert token_for(row) == "second-canary"


from app.db.models import Job, Repository, Source
from app.jobs import lifecycle, source_import
from app.knowledge.snapshots import manifest
from app.knowledge.source_versions import read_version


@pytest.fixture
def sample(host, monkeypatch):
    state = {
        "sha": "a" * 40,
        "files": {"old.py": "1", "drop.py": "2", "keep.py": "3", "edit.py": "4"},
        "reads": [],
    }

    def respond(_, req):
        path = req.url.path
        sha = state["sha"]
        if "/branches/" in path:
            return httpx.Response(
                200, json={"commit": {"id": sha, "sha": sha, "commit": {"tree": {"sha": sha}}}}
            )
        if "/trees/" in path or path.endswith("/tree"):
            if state.get("broken"):
                return httpx.Response(503)
            rows = [
                {"mode": "100644", "type": "blob", "path": k, "sha": v * 40, "id": v * 40}
                for k, v in state["files"].items()
            ]
            return httpx.Response(
                200,
                json=rows
                if path.endswith("/tree")
                else {"sha": sha, "tree": rows, "truncated": False},
            )
        if "/blobs/" in path:
            blob = path.split("/blobs/")[1][0]
            state["reads"].append(blob)
            return httpx.Response(200, content=f"x={blob}".encode())
        return httpx.Response(200, json={"id": 81, "default_branch": "main"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    return state


def consume(factory, jid):
    with factory.begin() as s:
        job = s.get(Job, jid)
        aid = lifecycle.claim(s, jid)
    source_import.process(job, aid, factory)


@pytest.mark.parametrize("kind", ["github", "gitlab"])
async def test_153(api, sessions, sample, kind):
    from app.jobs.repository_sync import approve, sync
    from app.repositories import RemoteError

    url = await connect(api, kind)
    sid = int(url.split("/")[1])
    first = sync(sessions, sid)
    assert first["state"] == "preview"
    with sessions.begin() as s:
        assert not s.get(Source, sid).comparison
        jid = approve(s, sid, first["id"], first["token"], 2)
    consume(sessions, jid)
    with sessions() as s:
        old = manifest(s, jid)
        assert old["keep.py"].commit_sha == "a" * 40
        assert s.get(Source, sid).comparison["ref"] == jid
    sample.update(
        sha="b" * 40,
        files={"new.py": "5", "moved.py": "1", "keep.py": "3", "edit.py": "6"},
        reads=[],
        broken=True,
    )
    with pytest.raises(RemoteError):
        sync(sessions, sid)
    with sessions() as s:
        assert s.get(Source, sid).comparison["ref"] == jid
    sample["broken"] = False
    updated = sync(sessions, sid)
    assert sorted(sample["reads"]) == ["5", "6"]
    consume(sessions, updated["task_id"])
    with sessions() as s:
        files = manifest(s, updated["task_id"])
        assert {k: read_version(v) for k, v in files.items()} == {
            k: f"x={v}".encode() for k, v in sample["files"].items()
        }
        assert files["keep.py"].id == old["keep.py"].id
        assert files["edit.py"].commit_sha == "b" * 40
        assert s.get(Source, sid).comparison["ref"] == updated["task_id"]
    sample["reads"] = []
    replay = sync(sessions, sid)
    consume(sessions, replay["task_id"])
    assert sample["reads"] == []
    with sessions() as s:
        assert s.get(Source, sid).comparison["ref"] == updated["task_id"]
    body = {"address": GH if kind == "github" else GL, "repository": "org/demo", "branch": "next"}
    assert (await api("PUT", url, json=body)).status_code == 200
    assert sync(sessions, sid)["state"] == "preview"


async def test_154(api, sessions, sample, monkeypatch):
    from datetime import timedelta

    from app.jobs.repository_schedule import dispatch, fetch

    url = await connect(api)
    sid = int(url.split("/")[1])
    assert (await api("PUT", url + "/schedule", json={"minutes": 15})).is_success
    with sessions.begin() as s:
        s.get(Repository, sid).next_at = lifecycle.now(s)
    sent = []

    def send(key):
        sent.append(key)

    def tick():
        with sessions.begin() as s:
            dispatch(s, send)

    tick()
    assert (await api("POST", url + "/sync")).is_success
    tick()
    assert sent == [sid]
    remote = httpx.HTTPTransport.handle_request

    def limit(self, req):
        return httpx.Response(429, headers={"Retry-After": "70"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", limit)
    fetch(sessions, sid)
    with sessions.begin() as s:
        row = s.get(Repository, sid)
        assert row.status == "limited" and row.next_at >= lifecycle.now(s) + timedelta(seconds=65)
        row.next_at = lifecycle.now(s)

    def offline(self, req):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    for _ in range(2):
        tick()
        fetch(sessions, sid)
        with sessions.begin() as s:
            s.get(Repository, sid).next_at = lifecycle.now(s)
    tick()
    assert len(sent) == 3
    assert (await api("GET", url)).json()["status"] == "failed"
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", remote)
    await api("POST", url + "/sync")
    tick()
    fetch(sessions, sid)
    fetch(sessions, sid)
    assert len(sample["reads"]) == 4
    state = (await api("GET", url)).json()
    assert state["status"] == "preview"
    preview = state["preview"]
    result = await api(
        "POST",
        url + "/confirm",
        json={"id": preview["id"], "token": preview["token"], "mirror": True},
    )
    assert result.is_success
    consume(sessions, result.json()["task_id"])
    assert (await api("GET", url)).json()["success_at"]
    await api("POST", url + "/pause")
    tick()
    assert len(sent) == 4
    assert (await api("GET", url)).json()["status"] == "paused"
    # A delayed first worker must not overwrite a later retry after lease expiry.
    with sessions.begin() as s:
        row = s.get(Repository, sid)
        row.status = "fetching"
        row.next_at = lifecycle.now(s)
        old_generation = row.generation
    tick()
    with sessions() as s:
        assert s.get(Repository, sid).generation != old_generation


async def test_155(api, sessions, sample, monkeypatch):
    from app.jobs.repository_sync import approve, sync

    url = await connect(api, token="owner-canary")
    sid = int(url.split("/")[1])
    first = sync(sessions, sid)
    with sessions.begin() as s:
        jid = approve(s, sid, first["id"], first["token"], 2)
    consume(sessions, jid)
    remote = httpx.HTTPTransport.handle_request
    blocked = set()

    def permissions(self, req):
        token = req.headers.get("authorization", "")
        if "offline" in blocked:
            raise httpx.ConnectError("down")
        if not token or token in blocked:
            return httpx.Response(401)
        return remote(self, req)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", permissions)
    assert (
        await api("PUT", url + "/access", 1, json={"token": "member-canary"})
    ).status_code == 404
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    assert (await api("GET", "code", 1)).json() == []
    assert (await api("PUT", url + "/access", 1, json={"token": "member-canary"})).is_success
    assert len((await api("GET", "code", 1)).json()) == 1
    from app.knowledge import guide_cache

    guide = (await api("GET", "guide", 1)).json()
    with sessions.begin() as s:
        lifecycle.claim(s, guide["task"])
        job = s.get(Job, guide["task"])
    guide_cache.build(sessions, job)
    assert (await api("GET", "guide", 1)).json()["state"] == "ready"
    for reason, expected in [
        ("Bearer member-canary", "denied"),
        ("offline", "unavailable"),
        ("Bearer owner-canary", "denied"),
    ]:
        blocked.add(reason)
        assert (await api("GET", url + "/access", 1)).json()["access"] == expected
        assert (await api("GET", "code", 1)).json() == []
        assert (await api("GET", "guide", 1)).json()["state"] == "empty"
        assert bool((await api("GET", "code")).json()) == (reason == "Bearer member-canary")
        blocked.clear()
        assert (await api("GET", "code", 1)).json()[0]["snapshot_id"] == jid
    from app.db.models import User

    with sessions.begin() as s:
        s.get(User, 2).is_active = False
    assert (await api("GET", "code", 1)).json() == []
    with sessions.begin() as s:
        s.get(User, 2).is_active = True
    assert (await api("DELETE", url)).is_success
    assert (await api("GET", "code", 1)).json() == []
    assert (await api("POST", url + "/sync")).status_code == 409
