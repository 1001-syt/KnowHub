"""Phase 11 integration tests against an empty, migrated MySQL database."""

import pytest
import test_phase4 as docs
from sqlalchemy.exc import IntegrityError

api = docs.api
sessions = docs.sessions
anyio_backend = docs.anyio_backend
pytestmark = [docs.pytestmark, pytest.mark.anyio]


async def create(api, name="港口", kind="directory", pid=1, uid=2):
    response = await api(
        "POST", f"/api/projects/{pid}/sources", uid, json={"name": name, "kind": kind}
    )
    assert response.status_code == 201, response.text
    row = response.json()
    assert row == {"id": row["id"], "name": name.strip(), "kind": kind, "enabled": True}
    return row["id"]


async def test_95_ownership(api, sessions):
    await docs.imported(api, sessions, {"说明.md": b"manual"})
    first = await create(api, " 港口 ")
    second = await create(api, "资料包", "zip")
    other = await create(api, "书库", pid=2, uid=5)
    assert [r["id"] for r in (await api("GET", "sources")).json()] == [first, second]
    assert [r["path"] for r in (await api("GET", "documents", 1)).json()] == ["说明.md"]
    from app.domain.sources import find_path, register_path

    path = "src/auth/session.py"
    scopes = [(1, first), (1, second), (2, other)]
    with sessions.begin() as s:
        keys = [register_path(s, pid, sid, path) for pid, sid in scopes]
        register_path(s, 1, first, "说明.md")
    assert len(set(keys)) == 3
    with sessions.begin() as s:
        for (pid, sid), key in zip(scopes, keys, strict=True):
            assert find_path(s, pid, sid, path) == key
        assert find_path(s, 1, other, path) is None
        assert register_path(s, 1, first, "src/auth/Session.py") not in keys
    with pytest.raises(IntegrityError), sessions.begin() as s:
        register_path(s, 1, first, r"src\auth\session.py")
    with pytest.raises(LookupError), sessions.begin() as s:
        register_path(s, 1, other, "new.py")


async def test_95_management(api, sessions):
    source = await create(api)
    body = {"enabled": False}
    url = f"sources/{source}"
    for uid in (1, 3, 4, 5):
        assert (await api("GET", "sources", uid)).status_code == 403
        assert (
            await api("POST", "sources", uid, json={"name": "x", "kind": "zip"})
        ).status_code == 403
        assert (await api("PATCH", url, uid, json=body)).status_code == 403
    assert (await api("PATCH", "/api/projects/2/" + url, 5, json=body)).status_code == 404
    for bad in (
        {"name": " ", "kind": "zip"},
        {"name": "x", "kind": "unknown"},
        {"name": "x", "kind": "zip", "project_id": 2},
    ):
        assert (await api("POST", "sources", json=bad)).status_code == 422
    assert (await api("PATCH", url, json=body)).json()["enabled"] is False
    from app.domain.sources import register_path

    with pytest.raises(LookupError), sessions.begin() as s:
        register_path(s, 1, source, "blocked.py")
    assert (await api("PATCH", url, json={"enabled": True})).json()["enabled"] is True


async def test_96_read_matrix(api, sessions):
    from pathlib import Path

    sid = await create(api)
    other = await create(api, "另一个来源")
    url = f"sources/{sid}"
    readers = url + "/readers"
    assert (await api("GET", readers)).json() == []
    for uid in (1, 3, 4, 5):
        assert (await api("PUT", readers + "/1", uid)).status_code == 403
        assert (await api("GET", readers, uid)).status_code == 403
    for uid in (2, 4, 5):
        assert (await api("PUT", readers + f"/{uid}")).status_code == 404
    for _ in range(2):
        assert (await api("PUT", readers + "/1")).status_code == 204
    assert (await api("GET", readers)).json() == [1]
    from app.domain.sources import read_source, register_path

    path = "src/auth/session.py"
    with sessions.begin() as s:
        key = register_path(s, 1, sid, path)
        other_key = register_path(s, 1, other, path)
    root = Path(__file__).parent / "fixtures" / "source-projects"
    originals = {key: root / "harbor/v1" / path, other_key: root / "library/v1" / path}
    reads = []

    def load(file_id):
        reads.append(file_id)
        return originals[file_id].read_bytes()

    for uid, expected in [(2, 200), (1, 200), (3, 404), (5, 404), (4, 404)]:
        response = await api("GET", url, uid)
        assert response.status_code == expected
        assert "no-store" in response.headers["cache-control"]
        with sessions.begin() as s:
            if expected == 200:
                data = read_source(s, 1, sid, uid, key, load)
                assert data == originals[key].read_bytes()
            else:
                assert "港口" not in response.text
                with pytest.raises(LookupError):
                    read_source(s, 1, sid, uid, key, load)
    for pid, source, file_id in [(1, sid, other_key), (1, other, other_key), (2, sid, key)]:
        with pytest.raises(LookupError), sessions.begin() as s:
            read_source(s, pid, source, 1, file_id, load)
    assert reads == [key, key]


async def test_96_revocation(api, sessions):
    sid = await create(api)
    url = f"sources/{sid}"
    grant = url + "/readers/1"
    assert (await api("PUT", grant)).status_code == 204
    from app.domain.sources import read_source, register_path

    with sessions.begin() as s:
        key = register_path(s, 1, sid, "src/auth/session.py")

    async def denied():
        assert (await api("GET", url, 1)).status_code == 404
        with pytest.raises(LookupError), sessions.begin() as s:
            read_source(s, 1, sid, 1, key, lambda _: pytest.fail("unauthorized file read"))

    assert (await api("GET", url, 1)).status_code == 200
    assert (await api("DELETE", grant)).status_code == 204
    await denied()
    assert (await api("PUT", grant)).status_code == 204
    assert (await api("PATCH", url, json={"enabled": False})).status_code == 200
    await denied()
    assert (await api("GET", url, 2)).status_code == 404
    assert (await api("PATCH", url, json={"enabled": True})).status_code == 200
    assert (await api("GET", url, 1)).status_code == 200
    assert (await api("DELETE", "members/1")).status_code == 204
    await denied()
    assert (await api("PUT", "members/1")).status_code == 204
    await denied()
    assert (await api("GET", url + "/readers")).json() == []


CATEGORIES = ("paths_symbols", "documents", "code", "development")


async def test_97_policy(api, sessions):
    sid = await create(api)
    url = f"sources/{sid}/external-policy"
    assert (await api("GET", url)).json() == {"version": 0, "allowed": []}
    assert (await api("GET", url + "/history")).json() == []
    assert (await api("PUT", f"sources/{sid}/readers/1")).status_code == 204
    from app.domain.sources import can_send

    def permits(version, uid=1):
        with sessions.begin() as s:
            return [kind for kind in CATEGORIES if can_send(s, 1, sid, uid, version, kind)]

    assert permits(0) == []
    doc = {"version": 0, "allowed": ["documents"]}
    for uid in (1, 3, 4, 5):
        assert (await api("GET", url, uid)).status_code == 403
        assert (await api("PUT", url, uid, json=doc)).status_code == 403
        assert (await api("GET", url + "/history", uid)).status_code == 403
    for invalid in (["all"], ["code", "code"], [True]):
        assert (await api("PUT", url, json=dict(doc, allowed=invalid))).status_code == 422
    assert (await api("PUT", url, json=doc)).json() == dict(doc, version=1)
    assert permits(0) == []
    assert permits(1) == permits(1, 2) == ["documents"]
    for uid in (3, 4, 5):
        assert permits(1, uid) == []
    with sessions.begin() as s:
        assert not can_send(s, 1, sid, 1, 1, "unknown")
        assert not can_send(s, 2, sid, 5, 1, "documents")
    assert (await api("PUT", url, json=doc)).status_code == 409
    assert (await api("PUT", url, json=dict(doc, version=1))).json()["version"] == 1
    off = {"version": 1, "allowed": []}
    assert (await api("PUT", url, json=off)).json() == dict(off, version=2)
    assert permits(1) == permits(2) == []
    assert (await api("PUT", url, json=dict(doc, version=2))).json()["version"] == 3
    assert permits(1) == [] and permits(3) == ["documents"]
    history = (await api("GET", url + "/history")).json()
    assert [(r["version"], r["actor_id"], r["allowed"]) for r in history] == [
        (3, 2, ["documents"]),
        (2, 2, []),
        (1, 2, ["documents"]),
    ]
    assert all(r["created_at"].endswith(("Z", "+00:00")) for r in history)
    assert (await api("DELETE", f"sources/{sid}/readers/1")).status_code == 204
    assert permits(3) == []
    assert (await api("PATCH", f"sources/{sid}", json={"enabled": False})).status_code == 200
    assert permits(3, 2) == []


async def test_97_independent_categories(api, sessions):
    sid = await create(api)
    other = await create(api, "独立来源")
    url = f"sources/{sid}/external-policy"
    from app.domain.sources import can_send

    for current, kind in enumerate(CATEGORIES):
        response = await api("PUT", url, json={"version": current, "allowed": [kind]})
        assert response.json() == {"version": current + 1, "allowed": [kind]}
        with sessions.begin() as s:
            for category in CATEGORIES:
                assert can_send(s, 1, sid, 2, current + 1, category) is (category == kind)
                assert not can_send(s, 1, other, 2, current + 1, category)
    assert (await api("GET", f"sources/{other}/external-policy")).json() == {
        "version": 0,
        "allowed": [],
    }


@pytest.mark.parametrize("state", ["must_change", "disabled"])
async def test_96_account_access(api, sessions, state):
    from app.db.models import User
    from app.domain.sources import can_send, read_source, register_path

    sid = await create(api)
    url = f"sources/{sid}"
    assert (await api("PUT", url + "/readers/1")).status_code == 204
    response = await api("PUT", url + "/external-policy", json={"version": 0, "allowed": ["code"]})
    assert response.status_code == 200
    with sessions.begin() as s:
        key = register_path(s, 1, sid, "src/auth/session.py")
        assert can_send(s, 1, sid, 1, 1, "code")
        member = s.get(User, 1)
        if state == "disabled":
            member.is_active = False
        else:
            member.must_change = True
    assert (await api("GET", url, 1)).status_code in (401, 403)
    with sessions.begin() as s:
        assert not can_send(s, 1, sid, 1, 1, "code")
        with pytest.raises(LookupError):
            read_source(s, 1, sid, 1, key, lambda _: pytest.fail("inactive account"))


async def test_97_concurrent_edit(api, sessions):
    import asyncio

    from app.db.models import SourcePolicy

    sid = await create(api)
    url = f"sources/{sid}/external-policy"
    changes = await asyncio.gather(
        *[api("PUT", url, json={"version": 0, "allowed": [kind]}) for kind in ("documents", "code")]
    )
    assert sorted(r.status_code for r in changes) == [200, 409]
    winner = next(r.json() for r in changes if r.status_code == 200)
    assert (await api("GET", url)).json() == winner
    assert len((await api("GET", url + "/history")).json()) == 1
    with pytest.raises(TypeError), sessions.begin() as s:
        s.get(SourcePolicy, (sid, 1)).development = True
    assert (await api("GET", url)).json() == winner
