"""Controlled site-only measurements. Timings are observations, not SLA assertions."""

from time import perf_counter

import test_knowledge as k
from app.db.models import Membership, Project
from app.knowledge import catalog, document_facts, research, search
from test_phase4 import upload

api = k.api
sessions = k.sessions
anyio_backend = k.anyio_backend
pytestmark = k.pytestmark


def measure(sessions, n, repeat):
    totals = [0.0] * 4
    size = 0
    versions = 0
    with sessions.begin() as s:
        for pid in range(1, n + 1):
            stamps = [perf_counter()]
            items = catalog.catalog(s, pid, 2)
            stamps.append(perf_counter())
            hits = search.search(s, 2, pid, None, "login.timeout")["hits"]
            stamps.append(perf_counter())
            rows = list(document_facts.settings(s, pid, items, "生产 login.timeout 配置"))
            stamps.append(perf_counter())
            research.pin(s, 2, [pid])
            stamps.append(perf_counter())
            for j in range(4):
                totals[j] += 1000 * (stamps[j + 1] - stamps[j])
            versions += len(items)
            size += sum(
                len(text.encode())
                for item in items.values()
                if item["current"]
                for _, text in document_facts.lines(s, pid, item)
            )
            ((text, ref),) = rows
            assert ref["project_id"] == pid and f"{30 + pid}s" in text and ref["first"] == 2
            assert hits[0]["version_id"] == ref["version_id"]
    print("302", n, repeat, versions, size, [round(x, 2) for x in totals])


async def test_302(api, sessions):
    k.projects(sessions)
    with sessions.begin() as s:
        for i in range(4, 11):
            s.add(Project(id=i, name=f"p{i}", creator_id=2))
            s.flush()
            s.add(Membership(project_id=i, user_id=2, role="owner"))
    for i in range(1, 11):
        local = k.at(api, i)
        key = await k.document(local, sessions, f"配置\nproduction login.timeout={30 + i}s")
        await k.state(local, key)
    for n in (1, 3, 10):
        for pid in range(1, n + 1):
            local = k.at(api, pid)
            files = {f"note{j}.md": f"history {n} {j}".encode() for j in range(n)}
            await k.imported(local, sessions, files)
            for item in await k.call(local):
                if item["current"] and not item["status"]:
                    await k.state(local, item["key"])
        for repeat in (0, 1):
            measure(sessions, n, repeat)
    assert (await upload(api, {f"x{i}.md": b"more" for i in range(101)})).status_code == 422
    assert (
        await api(
            "POST", "/api/research", 2, json={"question": "login", "projects": list(range(1, 12))}
        )
    ).status_code == 422
    measure(sessions, 1, 2)


async def test_304(api, sessions, monkeypatch):
    """Only vary reuse of immutable document lines. Keep all access checks live."""
    sid = await k.create(api)
    grant = f"sources/{sid}/readers/1"
    assert (await api("PUT", grant)).is_success
    await k.imported(api, sessions, {f"n{i}.md": b"noise" for i in range(12)})
    for row in await k.call(api):
        await k.state(api, row["key"])
    original = document_facts.lines
    cache = {}
    reads = 0

    def lines(s, pid, row):
        nonlocal reads
        key = pid, row["key"]
        if key not in cache:
            reads += 1
            cache[key] = list(original(s, pid, row))
        return cache[key]

    def query():
        with sessions.begin() as db:
            items = catalog.catalog(db, 1, 1)
            return [
                (text, ref["key"], ref["first"], ref["project_id"])
                for text, ref in document_facts.settings(db, 1, items, "生产 login.timeout 配置")
            ]

    def compare(label, expected):
        nonlocal reads
        reads = 0
        start = perf_counter()
        before = query()
        mid = perf_counter()
        with monkeypatch.context() as patch:
            patch.setattr(document_facts, "lines", lines)
            after = query()
        stop = perf_counter()
        assert before == after == query()
        if expected:
            assert len(after) == 1 and expected in after[0][0] and after[0][2:] == (2, 1)
        else:
            assert not after
        print(
            "304",
            label,
            round((mid - start) * 1000, 2),
            round((stop - mid) * 1000, 2),
            reads,
            sum(len(t.encode()) for lineset in cache.values() for _, t in lineset),
        )

    for value in ("30s", "45s"):
        await k.publish(
            api, sessions, sid, {"config.md": f"配置\nproduction login.timeout={value}".encode()}
        )
        current = next(r for r in await k.call(api) if r["source_id"] == sid and r["current"])
        await k.state(api, current["key"])
        compare("publish", value)
        assert reads == (13 if value == "30s" else 1)
        compare("repeat", value)
        assert reads == 0
    assert (await api("DELETE", grant)).is_success
    compare("revoked", None)
    cache.clear()
    assert not query()
