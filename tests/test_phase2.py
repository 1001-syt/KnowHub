import os
from datetime import UTC, datetime, timedelta

import pytest
from app.db.connection import database_url
from app.db.models import Base, LoginToken, User
from app.main import create_app
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(
        os.getenv("KNOWHUB_INTEGRATION") != "test", reason="requires isolated test MySQL"
    ),
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def api(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("KH_ORIGIN", "https://test")
    url = database_url()
    assert (url.host, url.database) == ("127.0.0.1", "knowhub_test") and url.port in (
        13316,
        13326,
        13336,
    )
    app = create_app()
    async with app.router.lifespan_context(app):
        async with app.state.engine.connect() as c:
            for t in Base.metadata.sorted_tables:
                assert (await c.execute(t.select().limit(1))).first() is None, (
                    "use empty test database"
                )
        try:
            yield app
        finally:
            async with app.state.engine.begin() as c:
                for t in reversed(Base.metadata.sorted_tables):
                    await c.execute(t.delete())


async def test_11_restart_unique_expiry_and_rollback(api):
    async with AsyncSession(api.state.engine) as session:
        session.add(User(email="rolled", hashed_password="x"))
        await session.flush()
        await session.rollback()
        assert await session.scalar(select(User)) is None
        user = User(email="alice", hashed_password="x")
        session.add(user)
        await session.flush()
        assert user.must_change and user.is_active and not user.is_superuser
        session.add(
            LoginToken(
                token="A" * 43, user_id=user.id, created_at=datetime.now(UTC) - timedelta(days=1)
            )
        )
        await session.commit()
    other = create_app()
    async with other.router.lifespan_context(other), AsyncSession(other.state.engine) as session:
        assert (await session.scalar(select(User))).email == "alice"
        tokens = SQLAlchemyAccessTokenDatabase(session, LoginToken)
        assert await tokens.get_by_token("A" * 43)
        assert not await tokens.get_by_token("a" * 43)
        assert not await tokens.get_by_token("A" * 43, datetime.now(UTC) - timedelta(hours=8))
        session.add(User(email="ALICE", hashed_password="y"))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
        assert len((await session.scalars(select(User))).all()) == 1


async def test_12_bootstrap_once(api):
    import asyncio

    import httpx
    from app.bootstrap import bootstrap
    from app.domain.accounts import passwords

    async def init(name):
        async with AsyncSession(api.state.engine) as s:
            return await bootstrap(s, name, "temporary-123456")

    assert sum(await asyncio.gather(init("first"), init("other"))) == 1
    async with AsyncSession(api.state.engine, expire_on_commit=False) as s:
        u = (await s.scalars(select(User))).one()
        assert u.must_change and u.is_superuser
        assert not await bootstrap(s, u.email, "replacement-9876")
        await s.refresh(u)
        assert passwords.verify_and_update("temporary-123456", u.hashed_password)[0]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api), base_url="https://test"
    ) as c:
        assert (await c.post("/api/auth/register")).status_code == 404


TEMP = "temporary-123456"
NEW = "new-password-789"


async def seed(api, name="admin", admin=True, must_change=True):
    from app.domain.accounts import passwords

    async with AsyncSession(api.state.engine, expire_on_commit=False) as s:
        u = User(
            email=name,
            hashed_password=passwords.hash(TEMP),
            is_superuser=admin,
            must_change=must_change,
        )
        s.add(u)
        await s.commit()
        return u.id


def browser(api):
    import httpx

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="https://test")


async def login(c, name="admin", password=TEMP):
    c.headers.update(
        {"Origin": "https://test", "X-CSRF-Token": (await c.get("/api/auth/csrf")).json()["csrf"]}
    )
    return await c.post("/api/auth/login", json={"account": name, "password": password})


async def test_13_login_logout(api):
    await seed(api)
    async with browser(api) as c:
        assert (await c.get("/api/auth/me")).status_code == 401
        a, b = await login(c, "nobody"), await login(c, password="wrong")
        assert a.status_code == b.status_code == 401 and a.content == b.content
        assert (await login(c)).status_code == 204
        me = (await c.get("/api/auth/me")).json()
        assert me["account"] == "admin" and me["must_change"] and "hashed_password" not in me
        assert (await login(c, "ádmin")).status_code == 401
        old = dict(c.cookies)
        assert (await c.post("/api/auth/logout")).status_code == 204
        c.cookies.update(old)
        assert (await c.get("/api/auth/me")).status_code == 401


async def test_14_protect(api, monkeypatch):
    await seed(api)
    monkeypatch.setenv("APP_ENV", "production")
    async with browser(api) as c:
        r = await login(c)
        assert r.status_code == 204
        cookie = r.headers["set-cookie"].lower()
        assert all(
            x in cookie for x in ["secure", "httponly", "samesite=strict", "path=/", "__host-"]
        )
        for bad in [{"origin": "https://evil.invalid"}, {"x-csrf-token": "bad"}, {"origin": ""}]:
            assert (await c.post("/api/auth/logout", headers=bad)).status_code == 403
        assert (await c.post("/api/auth/logout")).status_code == 204
        for _ in range(5):
            assert (await login(c, password="bad")).status_code == 401
        assert (await login(c)).status_code == 429


async def test_15_password_gate(api):
    await seed(api)
    async with browser(api) as c, browser(api) as other:
        assert (await login(c)).status_code == 204
        assert (await login(other)).status_code == 204
        assert (await c.get("/api/projects")).status_code == 403
        for old, new, expected in [("wrong", NEW, 403), (TEMP, TEMP, 403), (TEMP, NEW, 204)]:
            r = await c.post("/api/auth/password", json={"old_password": old, "new_password": new})
            assert r.status_code == expected
        assert (await c.get("/api/projects")).status_code == 200
        assert (await other.get("/api/auth/me")).status_code == 401
        assert (await login(other)).status_code == 401
        assert (await login(other, password=NEW)).status_code == 204


async def signed(api, name="admin", admin=True):
    uid = await seed(api, name, admin, False)
    c = browser(api)
    assert (await login(c, name)).status_code == 204
    return c, uid


async def test_16_create(api):
    from app.db.models import Audit

    a, aid = await signed(api)
    m, _ = await signed(api, "member", False)
    body = {"account": "Bob", "password": TEMP}
    path = "/api/admin/users"
    assert (await m.post(path, json=body)).status_code == 403
    assert (await a.post(path, json={**body, "is_superuser": True})).status_code == 422
    r = await a.post(path, json=body)
    assert r.status_code == 201 and TEMP not in r.text
    assert (await a.post(path, json=body)).status_code == 409
    async with browser(api) as c:
        assert (await login(c, "bob")).status_code == 204
        me = (await c.get("/api/auth/me")).json()
        assert me["must_change"] and not me["admin"]
    async with AsyncSession(api.state.engine) as s:
        event = (await s.scalars(select(Audit))).one()
        assert (event.actor_id, event.target_id, event.action) == (
            aid,
            r.json()["id"],
            "user.create",
        )
        assert len((await s.scalars(select(User))).all()) == 3


async def test_17_revoke(api):
    a, _ = await signed(api)
    m, uid = await signed(api, "member", False)
    path = f"/api/admin/users/{uid}"
    async with browser(api) as other:
        assert (await login(other, "member")).status_code == 204
        for client, status in [(m, 403), (a, 204)]:
            if client == m:
                assert (await m.post(path + "/disable")).status_code == 403
            assert (
                await client.post(path + "/reset", json={"password": NEW})
            ).status_code == status
        for c in [m, other]:
            assert (await c.get("/api/auth/me")).status_code == 401
        assert (await login(m, "member")).status_code == 401
        assert (await login(m, "member", NEW)).status_code == 204
        assert (await m.get("/api/auth/me")).json()["must_change"]
        assert (await a.post(path + "/disable")).status_code == 204
        assert (await m.get("/api/auth/me")).status_code == 401
        assert (await login(m, "member", NEW)).status_code == 401
        async with AsyncSession(api.state.engine) as s:
            assert not await s.scalar(select(LoginToken).where(LoginToken.user_id == uid))


async def project(a, uid, title="研发"):
    r = await a.post("/api/admin/projects", json={"owner_id": uid, "name": title})
    assert r.status_code == 201
    return r.json()["id"]


async def test_18_project(api):
    from app.db.models import Membership

    a, aid = await signed(api)
    m, uid = await signed(api, "owner", False)
    path = "/api/admin/projects"
    assert (await m.post(path, json={"owner_id": uid, "name": "bad"})).status_code == 403
    assert (await a.post(path, json={"owner_id": 999999, "name": "bad"})).status_code == 404
    p = await project(a, uid)
    q = await project(a, aid, "测试")
    async with AsyncSession(api.state.engine) as s:
        assert (await s.get(Membership, (p, uid))).role == "owner"
        s.add(Membership(project_id=q, user_id=uid, role="member"))
        await s.commit()
        s.add(Membership(project_id=q, user_id=uid, role="owner"))
        with pytest.raises(IntegrityError):
            await s.commit()
        await s.rollback()
        assert (await s.get(Membership, (q, uid))).role == "member"


async def test_19_members(api):
    import asyncio

    a, aid = await signed(api)
    o, oid = await signed(api, "owner", False)
    m, mid = await signed(api, "member", False)
    inactive = await seed(api, "inactive", False)
    p = await project(a, oid)
    q = await project(a, aid)
    path = f"/api/projects/{p}/members"
    owners = f"/api/admin/projects/{p}/owners"
    assert (await a.post(f"/api/admin/users/{inactive}/disable")).status_code == 204
    assert (await o.put(f"{path}/{inactive}")).status_code == 404
    assert (await o.put(f"/api/projects/{q}/members/{mid}")).status_code == 403
    assert (await o.put(f"{path}/{mid}")).status_code == 204
    assert (await m.delete(f"{path}/{mid}")).status_code == 403
    assert (await o.delete(f"{path}/{mid}")).status_code == 204
    assert (await o.delete(f"{path}/{oid}")).status_code == 409
    assert (await a.delete(f"{owners}/{oid}")).status_code == 409
    assert (await a.post(f"/api/admin/users/{oid}/disable")).status_code == 409
    assert (await o.put(f"{owners}/{mid}")).status_code == 403
    assert (await a.put(f"{owners}/{mid}")).status_code == 204
    assert len((await m.get(path)).json()) == 2
    results = await asyncio.gather(
        a.delete(f"{owners}/{oid}"), a.post(f"/api/admin/users/{mid}/disable")
    )
    assert sorted(r.status_code for r in results) == [204, 409]
    remaining = o if results[1].status_code == 204 else m
    assert (
        sum(row["role"] == "owner" and row["active"] for row in (await remaining.get(path)).json())
        == 1
    )


async def test_20_matrix(api):
    from app.domain.access import authorize
    from fastapi import HTTPException

    a, aid = await signed(api)
    o, oid = await signed(api, "owner", False)
    _m, mid = await signed(api, "member", False)
    outsider = await seed(api, "outsider", False, False)
    temporary = await seed(api, "temp", False, True)
    inactive = await seed(api, "inactive", False, False)
    p = await project(a, oid)
    for uid in [mid, temporary, inactive]:
        assert (await o.put(f"/api/projects/{p}/members/{uid}")).status_code == 204
    assert (await a.post(f"/api/admin/users/{inactive}/disable")).status_code == 204
    async with AsyncSession(api.state.engine) as s:

        async def matrix(uid, allowed):
            for action, owner, key in [
                ("content", None, "read"),
                ("manage", None, "manage"),
                ("private", uid, "self"),
                ("private", 999999, "other"),
                ("private", None, "missing"),
                ("unknown", None, "unknown"),
            ]:
                if key in allowed:
                    assert await authorize(s, p, uid, action, owner)
                else:
                    with pytest.raises(HTTPException) as exc:
                        await authorize(s, p, uid, action, owner)
                    assert exc.value.status_code == 403

        for uid in [aid, outsider, temporary, inactive]:
            await matrix(uid, set())
        await matrix(oid, {"read", "manage", "self"})
        await matrix(mid, {"read", "self"})
        assert (await o.put(f"/api/projects/{p}/members/{aid}")).status_code == 204
        await matrix(aid, {"read", "self"})
        with pytest.raises(HTTPException):
            await authorize(s, p, oid, "private", mid)


async def test_21_projects(api):
    a, _ = await signed(api)
    o, oid = await signed(api, "owner", False)
    m, mid = await signed(api, "member", False)
    p = await project(a, oid, "公开给成员")
    await project(a, oid, "私密项目")
    path = "/api/projects"
    assert (await a.get(path)).json() == []
    assert (await m.get(path)).json() == []
    assert (await o.put(f"{path}/{p}/members/{mid}")).status_code == 204
    r = await m.get(path)
    assert r.json() == [
        {
            "id": p,
            "name": "公开给成员",
            "description": "",
            "role": "member",
            "status": "no_documents",
        }
    ]
    assert "no-store" in r.headers["cache-control"]
    assert [x["role"] for x in (await o.get(path)).json()] == ["owner", "owner"]
    assert (await o.delete(f"{path}/{p}/members/{mid}")).status_code == 204
    assert (await m.get(path)).json() == []


async def test_22_private(api):
    a, aid = await signed(api)
    o, oid = await signed(api, "owner", False)
    m, mid = await signed(api, "member", False)
    b, bid = await signed(api, "second", False)
    p = await project(a, oid)
    q = await project(a, mid, "另一个项目")
    path = f"/api/projects/{p}"
    for uid in (mid, bid):
        assert (await o.put(f"{path}/members/{uid}")).status_code == 204
    chats = path + "/conversations"
    created = await m.post(chats, json={"title": "私人记录"})
    assert created.status_code == 201
    item = created.json()
    url = f"{chats}/{item['id']}"
    assert (await m.get(chats)).json() == [item]
    assert (await m.get(url)).json() == item
    assert (await m.get(url.replace(f"/{p}/", f"/{q}/"))).status_code == 404
    assert (await a.get(url)).status_code == 403
    assert (await o.put(f"{path}/members/{aid}")).status_code == 204
    for c in (a, o, b):
        assert (await c.get(chats)).json() == []
        r = await c.get(url)
        assert r.status_code == 404 and "私人记录" not in r.text
    assert (await b.post(chats, json={"user_id": mid})).status_code == 422
    assert (await o.delete(f"{path}/members/{mid}")).status_code == 204
    assert (await m.get(url)).status_code == 403
    assert (await m.get(chats)).status_code == 403
    assert (await m.post(chats, json={})).status_code == 403
