"""Static parser integration on disposable MySQL with actual source requests."""

import pytest
import test_snapshots as snapshots
from app.db.models import Source, SourceRequest
from test_project_import import url
from test_snapshots import build, confirmed
from test_sources import create

api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


async def test_125_reuse(api, sessions, monkeypatch):
    from app.knowledge import source_chunks, source_parser
    from app.knowledge.source_cache import bound

    calls = []
    parse = source_parser.analyze

    def observe(path, lang, data):
        calls.append(path)
        return parse(path, lang, data)

    monkeypatch.setattr(source_parser, "analyze", observe)
    sid = await create(api)
    files = {
        "a.py": b"def login(): return 1",
        "b.py": b"def check(): pass",
        "c.js": b"let x=1",
        "d.ts": b"let x=1",
        "e.tsx": b"export const Page=()=> <div/>",
    }
    _, rid = await confirmed(api, sid, files)
    base = build(sessions, rid)
    assert calls == sorted(files)
    calls.clear()
    bid, replay = await confirmed(api, sid, files)
    build(sessions, replay)
    assert not calls
    progress = f"{url(sid)}/{bid}/progress"
    result = (await api("GET", progress)).json()
    assert all(row["analysis"]["reused"] for row in result["tree"]["entries"])
    assert (await api("GET", progress, 1)).status_code == 403
    assert "return 1" not in str(result)
    with sessions.begin() as s:
        s.get(Source, sid).comparison = {
            "ref": rid,
            "files": {k: v.digest for k, v in base.items()},
        }
    _, changed = await confirmed(api, sid, {**files, "b.py": b"def check(): return 3"})
    build(sessions, changed)
    assert calls == ["b.py"]
    calls.clear()
    moved = dict(files)
    moved["new.py"] = moved.pop("a.py")
    _, target = await confirmed(api, sid, moved, ["a.py"])
    moved_versions = build(sessions, target)
    assert not calls
    with sessions() as s:
        old = bound(s, rid, "a.py")
        new = bound(s, target, "new.py")
        assert old["analysis_id"] == new["analysis_id"]
        assert old["path"] == "a.py" and old["version_id"] == base["a.py"].id
        assert new["version_id"] == moved_versions["new.py"].id != old["version_id"]
        assert new["symbols"][1]["name"] == "login"
        assert new["chunks"][0]["version_id"] == new["version_id"]
        assert (new["project_id"], new["source_id"], new["snapshot_id"], new["path"]) == (
            1,
            sid,
            target,
            "new.py",
        )
        assert bound(s, rid, "c.js")["analysis_id"] != bound(s, rid, "d.ts")["analysis_id"]
    other = await create(api, "other")
    _, alt = await confirmed(api, other, {"a.py": files["a.py"]})
    build(sessions, alt)
    assert calls == ["a.py"]
    calls.clear()
    with monkeypatch.context() as m:
        m.setitem(source_parser.GRAMMARS, "python", "next")
        _, upgraded = await confirmed(api, sid, files)
        build(sessions, upgraded)
        assert calls == ["a.py", "b.py"]
        with sessions() as s:
            assert bound(s, upgraded, "a.py")["analysis_id"] != old["analysis_id"]
    calls.clear()
    monkeypatch.setattr(source_chunks, "RULE", "next")
    _, rechunked = await confirmed(api, sid, files)
    build(sessions, rechunked)
    assert calls == sorted(files)


async def test_125_failure(api, sessions, monkeypatch):
    from app.db.models import Job, SnapshotFile
    from app.jobs import lifecycle
    from app.jobs.failures import Failure
    from app.jobs.source_import import process
    from app.knowledge import source_parser

    sid = await create(api)
    files = {"a.py": b"pass", "b.py": b"def ok(): pass\ndef bad("}
    bid, rid = await confirmed(api, sid, files)
    parse = source_parser.analyze

    def fail_first(path, lang, data):
        if path == "a.py":
            raise source_parser.ParserFailure(path, "crash")
        return parse(path, lang, data)

    monkeypatch.setattr(source_parser, "analyze", fail_first)
    with sessions.begin() as s:
        job = s.get(Job, rid)
        aid = lifecycle.claim(s, rid)
    with pytest.raises(Failure) as exc:
        process(job, aid, sessions)
    assert exc.value.code == "parser_failure"
    with sessions.begin() as s:
        lifecycle.fail(s, rid, aid, exc.value.code)
        assert s.get(SourceRequest, rid).state == "failed"
        assert s.get(SnapshotFile, (rid, "b.py")).analysis_id
        assert not s.get(SnapshotFile, (rid, "a.py")).analysis_id
    result = (await api("GET", f"{url(sid)}/{bid}/progress")).json()
    assert result["failures"] == [{"path": "a.py", "reason": "crash"}]
    assert "tree" not in result
