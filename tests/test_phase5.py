import json
import time

import pytest
import test_phase4 as docs
from sqlalchemy import event
from sqlalchemy.engine import Engine

api = docs.api
anyio_backend = docs.anyio_backend
sessions = docs.sessions
pytestmark = [docs.pytestmark, pytest.mark.anyio]


async def test_46_search(api, sessions):
    async def other(method, path, uid=5, **kwargs):
        return await api(method, "/api/projects/2/" + path, 5, **kwargs)

    await docs.imported(other, sessions, {"a.md": "天枢 南岸".encode()})
    await docs.imported(api, sessions, {"a.md": "天枢 旧址".encode(), "b.md": "天枢 废弃".encode()})
    await docs.imported(api, sessions, {"a.md": "# 会合点\n天枢 北岸 X v2.3.4".encode()})
    did = (await api("GET", "documents")).json()[1]["id"]
    assert (await api("DELETE", f"documents/{did}?version=1")).status_code == 204

    def search(q, **extra):
        return api("POST", "search", 1, json={"query": q, **extra})

    statements = []

    def capture(conn, cursor, sql, params, *args):
        if "MATCH" in sql.upper():
            statements.append((sql, params))

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        start = time.perf_counter()
        res = await search("天枢")
        print("search ms", round((time.perf_counter() - start) * 1000, 2))
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    assert res.status_code == 200, res.text
    assert res.json()["revision"] == 4
    with sessions() as s:
        sql, params = statements[0]
        plan = s.connection().exec_driver_sql("EXPLAIN ANALYZE " + sql, params).scalar()
        print(plan)
        # With few current versions MySQL may prefer a keyed version lookup plus MATCH.
        assert "match document_chunks." in plan.lower()
        assert "ft_chunks" in plan or "document_chunks using PRIMARY" in plan
        assert "revision_entries" in plan and "actual time=" in plan
    for q in ["天枢", "北岸", "会合点", "X", "v2.3.4", "天枢' OR 1=1 -- %_"]:
        hits = (await search(q, limit=1)).json()["hits"]
        assert len(hits) == 1 and "北岸" in hits[0]["body"]
    assert len(res.json()["hits"]) == 1
    b = await other("POST", "search", json={"query": "天枢"})
    assert "南岸" in b.text and "北岸" not in b.text
    for uid in (4, 5):
        assert (await api("POST", "search", uid, json={"query": "天枢"})).status_code == 403
    assert (await search("天枢", revision=3)).status_code == 409
    assert (await search("天枢", limit=21)).status_code == 422
    assert (await search("天枢", project_id=2)).status_code == 422
    assert not (await search("旧址")).json()["hits"]


async def test_47_evidence(api, sessions):
    from app.knowledge.evidence import retrieve

    data = "相邻段落" + "云" * 995 + "\n\n星标 甲🙂\n\n" + "南" * 995 + "\n\n星标 乙\n\n尾段"
    await docs.imported(api, sessions, {"a.md": data.encode(), "b.md": "星标 乙".encode()})
    with sessions() as s:
        items = retrieve(s, 1, 1, 2, "星标", budget=16000)
        assert len({(e["version_id"], e["position"]) for e in items}) == len(items)
        assert (
            "尾段" in str(items)
            and "相邻段落" in str(items)
            and any(e["body"].startswith("南") for e in items)
        )
        assert {e["path"] for e in items if "星标 乙" in e["body"]} == {"a.md", "b.md"}
        small = retrieve(s, 1, 1, 2, "星标", budget=450)
        assert small and all(e in items for e in small)
        assert len(json.dumps(small, ensure_ascii=False).encode()) <= 450
        assert retrieve(s, 1, 1, 2, "星标", budget=2) == []


async def test_47_pilot(api, sessions, tmp_path):
    import os
    from pathlib import Path

    from app.db.models import SourceBlock
    from app.knowledge.evidence import retrieve
    from sqlalchemy import select

    root = Path(__file__).parent / "fixtures"
    folder = root / "pilot"
    files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.md")}
    await docs.imported(api, sessions, files)
    questions = json.loads((root / "questions.draft.json").read_text(encoding="utf8"))["questions"]
    report = []
    with sessions() as s:
        for n, q in enumerate(questions, 1):
            items = retrieve(s, 1, 1, 8, q["question"])

            def matches(e, q=q):
                if q["source"] != e["path"] or q["anchor"] not in e["body"]:
                    return False
                blocks = s.scalars(
                    select(SourceBlock)
                    .filter_by(version_id=e["version_id"])
                    .where(SourceBlock.position.in_(e["sources"]))
                )
                return any(
                    q["start"] <= b.line + i <= q["end"] and q["anchor"] in line
                    for b in blocks
                    for i, line in enumerate(b.body.splitlines())
                )

            rank = next((i for i, e in enumerate(items, 1) if matches(e)), None)
            report.append(
                {
                    "id": n,
                    "question": q["question"],
                    "source": q["source"],
                    "lines": [q["start"], q["end"]],
                    "anchor": q["anchor"],
                    "rank": rank,
                    "retrieved": [f"{e['path']}#{e['position']}" for e in items],
                }
            )
    print("draft source ranks", [r["rank"] for r in report])

    target = (
        root.parent / "reports" if os.getenv("KH_RECORD_RECALL") == "1" else tmp_path
    ) / "retrieval.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")

    assert len(report) == 12 and all(r["rank"] for r in report)


MODELS = "/api/admin/models"


def config(key):
    return {
        "provider": "deepseek",
        "address": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "key": key,
    }


async def test_48_models(api, sessions, monkeypatch, caplog):
    from cryptography.fernet import Fernet
    from sqlalchemy import text

    key = "sk-only-in-test-never-log"
    for uid in (1, 2):
        assert (await api("GET", MODELS, uid)).status_code == 403
        assert (await api("POST", MODELS, uid, json=config(key))).status_code == 403
    monkeypatch.delenv("KH_MODEL_MASTER_KEY", raising=False)
    missing = await api("POST", MODELS, 4, json=config(key))
    assert missing.status_code == 503 and "master_key" in missing.text
    monkeypatch.setenv("KH_MODEL_MASTER_KEY", Fernet.generate_key().decode())
    for secret in (key, key + "2"):
        result = await api("POST", MODELS, 4, json=config(secret))
        assert result.status_code == 201 and key not in result.text
    listing = await api("GET", MODELS, 4)
    assert listing.status_code == 200 and key not in listing.text
    latest, older = listing.json()
    assert latest["version"] > older["version"] and latest["key"] == "********"
    assert not latest["enabled"]
    with sessions() as s:
        rows = s.execute(text("SELECT * FROM model_configurations")).all()
        assert len(rows) == 2 and key not in str(rows)
        assert key not in str(s.execute(text("SELECT * FROM audit_events")).all())
    assert key not in caplog.text
    assert (await api("POST", MODELS, 4, json=config(""))).status_code == 422


@pytest.fixture
def runtime(monkeypatch, request, tmp_path):
    import os
    import secrets
    import subprocess
    from pathlib import Path

    env = {"SystemRoot": os.environ["SystemRoot"], "PORT": "0"}
    for name in ("KH_SERVICE_KEY", "KH_EXECUTION_KEY"):
        env[name] = secrets.token_hex(32)
        monkeypatch.setenv(name, env[name])
    root = Path(__file__).parents[1]
    script = "agent-runtime/dist/main.js"
    if getattr(request, "param", None) in ("offline", "offline_research"):
        if request.param == "offline_research":
            # Keep the normal pi lease for multi-project permission checks.
            env["KH_WEB_FIXTURE"] = "1"
        script = "agent-runtime/test/offline.mjs"
        env["KH_TEST_DIR"] = str(tmp_path)
    with subprocess.Popen(
        ["node", script], env=env, cwd=root, stdout=subprocess.PIPE, text=True
    ) as child:
        try:
            url = child.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            monkeypatch.setenv("KH_RUNTIME_PORT", url.rsplit(":", 1)[1])
            yield url
        finally:
            child.terminate()


async def test_49_internal(runtime):
    import httpx
    from app.internal import issue, seal, unseal

    path = "/internal/check"
    scope = {
        "run_id": "run",
        "attempt_id": "try",
        "user_id": "1",
        "project_id": "2",
        "revision": "4",
    }
    token = issue(scope, path)
    async with httpx.AsyncClient(base_url=runtime, trust_env=False) as client:

        async def send(t=token, ctx=scope):
            return await client.post(path, content=seal(t, path, ctx, {}))

        assert (
            await client.post(path, headers={"Cookie": "kh_session=browser"}, json=scope)
        ).status_code == 401
        assert (await send(token + "x")).status_code == 401
        assert (await send(issue(scope, path, now=int(time.time()) - 120))).status_code == 401
        for field in scope:
            assert (await send(ctx={**scope, field: "99"})).status_code == 401
        assert (await send(issue(scope, "/internal/other"))).status_code == 401
        valid = await send()
        assert valid.status_code == 200
        assert unseal(valid.content, token, path) == {"ok": True}
        assert (await send()).status_code == 401


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_50_probe(api, runtime, monkeypatch, tmp_path):
    import httpx
    from cryptography.fernet import Fernet

    master = Fernet.generate_key().decode()
    monkeypatch.setenv("KH_MODEL_MASTER_KEY", master)
    calls = tmp_path / "calls"

    async def create(key, **changes):
        res = await api("POST", MODELS, 4, json={**config(key), **changes})
        return MODELS + "/" + str(res.json()["version"])

    async def check(path, code):
        response = await api("POST", path + "/test", 4)
        assert response.status_code >= 400 and response.json()["error"]["code"] == code, (
            response.text
        )

    path = await create("good")
    assert (await api("POST", path + "/enable", 4)).status_code == 409
    assert (await api("POST", path + "/test", 2)).status_code == 403
    assert (await api("POST", path + "/enable", 1)).status_code == 403
    await check(await create("bad", address="https://invalid.example"), "address")
    await check(await create("bad", model="other"), "model")
    with monkeypatch.context() as mp:
        mp.delenv("KH_MODEL_MASTER_KEY")
        await check(path, "master_key_unavailable")
    with monkeypatch.context() as mp:
        mp.delenv("KH_SERVICE_KEY")
        await check(path, "service_auth")
    with monkeypatch.context() as mp:
        mp.setenv("KH_SERVICE_KEY", "00" * 32)
        await check(path, "service_auth")
    async with httpx.AsyncClient(trust_env=False) as client:
        assert (
            await client.post(runtime + "/internal/probe", json=config("good"))
        ).status_code == 401
    assert not calls.exists()
    await check(await create("bad"), "auth")
    await check(await create("no-tool"), "tool")
    success = await api("POST", path + "/test", 4)
    assert success.status_code == 200 and success.json()["verified"], success.text
    assert not success.json()["enabled"]
    assert (await api("POST", path + "/enable", 4)).json()["enabled"]
    fresh = await create("next")
    assert (await api("POST", fresh + "/enable", 4)).status_code == 409
    assert (await api("POST", fresh + "/test", 4)).json()["verified"]
    assert (await api("POST", fresh + "/enable", 4)).json()["enabled"]
    assert (await api("POST", path + "/enable", 4)).json()["enabled"]
    before = calls.read_bytes()
    (tmp_path / "budget.json").write_text('[{"hold":30000000}]')
    await check(fresh, "budget")
    assert calls.read_bytes() == before
    assert sum(row["enabled"] for row in (await api("GET", MODELS, 4)).json()) == 1
