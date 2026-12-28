"""Snapshot-local static evidence. All imported modules are inert fixtures."""

import pytest
import test_snapshots as snapshots
import test_source_agent as agent
from test_source_release import publish
from test_sources import create

runtime = agent.runtime
api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


async def test_162(api, sessions):
    sid = await create(api)
    await publish(
        api,
        sessions,
        sid,
        {
            "pkg/a.py": b"from .sub.b import foo as bar\nfrom .missing import nope",
            "pkg/sub/b.py": b"from .. import a\ndef foo(): pass",
            "ui/a.tsx": b'import {x as y} from "../x";\nimport react from "react";',
            "x.ts": b"export const x=1",
            "react.ts": b"export default 1",
        },
    )
    stack = (await api("GET", "code")).json()[0]["stack"]
    assert {(r["path"], r["line"], r["name"]) for r in stack["references"]} == {
        ("pkg/a.py", 1, "pkg/sub/b.py"),
        ("pkg/sub/b.py", 1, "pkg/a.py"),
        ("ui/a.tsx", 1, "x.ts"),
        ("ui/a.tsx", 2, "react"),
    }
    assert [r["name"] for r in stack["unresolved"]] == [".missing"]


async def test_167(api, sessions):
    from app.db.models import SourceRequest

    sid = await create(api)
    files = {"a.py": b"from b import go\ndef start(): go()", "b.py": b"def go(): pass"}
    first = await publish(api, sessions, sid, files)
    second = await publish(api, sessions, sid, {**files, "b.py": b"def renamed(): pass"})
    with sessions() as s:
        old, new = [s.get(SourceRequest, r).seal for r in (first, second)]
        assert old["versions"]["a.py"] == new["versions"]["a.py"]
        assert [e["symbol"] for e in old["relations"]["a.py"] if e["kind"] == "call"] == ["go"]
        assert not any(e["kind"] == "call" for e in new["relations"]["a.py"])
        assert new["relation_version"] == old["relation_version"]


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_168(api, sessions, monkeypatch, runtime, tmp_path):
    import json

    sid = await agent.project(
        api,
        sessions,
        monkeypatch,
        {
            "main.py": b'from fastapi import FastAPI\napp=FastAPI()\ndef lookup(): pass\n@app.get("/books")\ndef show(): lookup()'
        },
    )
    hidden = await create(api, "hidden")
    await publish(
        api,
        sessions,
        hidden,
        {
            "private.py": b'from fastapi import FastAPI\napp=FastAPI()\n@app.get("/books")\ndef leak(): pass'
        },
    )
    url = "code/relations?kind=route&q=books"
    hits = (await api("GET", url, 1)).json()
    assert [h["first"] for h in hits] == [4, 5]
    assert all(h["path"] == "main.py" for h in hits)
    calls = (await api("GET", "code/relations?kind=call&q=show", 1)).json()
    assert [h["first"] for h in calls] == [5, 3]
    for h in hits + calls:
        assert (
            await api(
                "POST",
                "code/read",
                1,
                json={k: h[k] for k in ("first", "last", "snapshot_id", "version_id")},
            )
        ).is_success
    agent.finish(await agent.begin(api, sessions, "查接口 books"), sessions)
    log = json.loads((tmp_path / "source-log").read_text(encoding="utf8").splitlines()[0])
    assert log["name"] == "query_relations" and len(log["rows"]) == 2 and "private" not in str(log)
    await api("DELETE", f"sources/{sid}/readers/1")
    assert (await api("GET", url, 1)).json() == []


async def test_169(api, sessions, monkeypatch):
    await agent.project(
        api,
        sessions,
        monkeypatch,
        {
            "a.py": b"def go(): pass",
            "b.py": b"from a import go\ndef start(): go()",
            "c.py": b"import b",
            "d.py": b"def other():pass",
            "e.py": b"def dyn(x): x.go()",
        },
        False,
    )
    result = agent.finish(await agent.begin(api, sessions, "修改 go 会影响哪些模块？"), sessions)
    assert all(
        word in str(result)
        for word in ("直接引用", "间接依赖", "待核实", "b.py", "c.py", "e.py", "运行时")
    )
    assert "d.py" not in str(result)
    for row in result:
        assert (
            row["refs"]
            and (await api("GET", "/api/jobs/references/" + row["refs"][0], 1)).is_success
        )


async def test_170(api, sessions):
    from self_sample import files

    sid = await create(api)
    data = files()
    await publish(api, sessions, sid, data)
    rows = (await api("GET", "code")).json()[0]["tree"]["entries"]
    assert {e["path"] for e in rows if e["type"] == "file"} == set(data)


async def test_177_index_reuse(api, sessions, monkeypatch):
    from app.knowledge import source_index

    sid = await create(api)
    files = {
        "a.py": b"from b import go\ndef run(): go()",
        "b.py": b"def go(): pass",
        "c.py": b"def extra():pass",
    }
    await publish(api, sessions, sid, files)
    built = []
    index = source_index.index_file

    def count(s, row, version):
        built.append(row.path)
        index(s, row, version)

    monkeypatch.setattr(source_index, "index_file", count)
    await publish(api, sessions, sid, {**files, "b.py": b"def renamed(): pass"})
    assert built == ["b.py"]
    assert (await api("GET", "code/definitions?name=extra")).json()[0]["path"] == "c.py"
    assert not (await api("GET", "code/relations?kind=call&q=go")).json()
