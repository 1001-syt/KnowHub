"""Phase 13. Real private bytes and disposable MySQL, never execute input files."""

from hashlib import sha256

import pytest
import test_project_import as imports
from app.db.models import SourceStage
from test_sources import create

api = imports.api
sessions = imports.sessions
anyio_backend = imports.anyio_backend
pytestmark = imports.pytestmark


async def confirmed(api, sid, files, remove=()):
    stage = (await imports.upload(api, sid, files)).json()
    url, body = imports.confirmation(sid, stage)
    body["decisions"].update(dict.fromkeys(remove, "remove"))
    result = await api("POST", url, json=body)
    assert result.status_code == 202, result.text
    return stage["id"], result.json()["task_id"]


async def test_109_versions(api, sessions):
    from app.db.models import FileVersion
    from app.knowledge.source_versions import Originals, archive, read_version
    from app.knowledge.staging import Staging

    sid, other = await create(api), await create(api, "other")
    versions = []
    for source, data in [(sid, b"one"), (other, b"private"), (sid, b"two")]:
        bid, _ = await confirmed(api, source, {"src/main.py": data})
        with sessions.begin() as s:
            stage = s.get(SourceStage, bid)
            version = archive(s, stage, stage.items[0])
            assert version.stage_id == bid and version.source_id == source
            assert version.digest == sha256(data).hexdigest() and version.size == len(data)
            versions.append(version)
            Staging().staged(stage.items[0]["key"]).write_bytes(b"tampered")
    first, foreign, last = versions
    assert first.path_id == last.path_id != foreign.path_id
    assert first.id != last.id
    with pytest.raises(FileExistsError):
        Originals().save(first, b"one")
    with pytest.raises(TypeError), sessions.begin() as s:
        s.get(FileVersion, first.id).digest = "0" * 64
    assert [read_version(v) for v in versions] == [b"one", b"private", b"two"]


def test_109_commit():
    from app.knowledge.source_versions import commit_id

    for kind in ("github", "gitlab"):
        for length in (40, 64):
            assert commit_id(kind, "a" * length) == "a" * length
        for bad in (None, "abcdef0", "z" * 40, "a" * 41):
            with pytest.raises(ValueError):
                commit_id(kind, bad)
    with pytest.raises(ValueError):
        commit_id("directory", "a" * 40)


def test_110_moves():
    from app.knowledge.snapshots import moves

    old = {"old.py": "a", "a.js": "b", "b.js": "b", "keep.py": "c"}
    new = {"new.py": "a", "c.js": "b", "d.js": "b", "copy.py": "c"}
    assert moves(old, new, {"old.py", "a.js", "b.js"}) == {"new.py": "old.py"}


def build(sessions, rid):
    from app.knowledge.snapshots import manifest, prepare, store_next

    with sessions.begin() as s:
        prepare(s, rid)
        while store_next(s, rid):
            pass
        return manifest(s, rid)


async def test_110_candidate(api, sessions):
    from app.db.models import Project, Source, SourceReader
    from app.knowledge.source_versions import read_version

    sid = await create(api)
    original = {"a.py": b"A", "b.py": b"B", "c.py": b"C", "d.py": b"D"}
    _, rid = await confirmed(api, sid, original)
    base = build(sessions, rid)
    with sessions.begin() as s:
        source = s.get(Source, sid)
        assert source.comparison is None
        source.comparison = {"ref": rid, "files": {p: v.digest for p, v in base.items()}}
        s.add(SourceReader(project_id=1, source_id=sid, user_id=1))
    _, second = await confirmed(api, sid, {**original, "a.py": b"2"})
    updated = build(sessions, second)
    assert updated["a.py"].id != base["a.py"].id
    for path in ("b.py", "c.py", "d.py"):
        assert updated[path].id == base[path].id
    bid, third = await confirmed(
        api, sid, {"b.py": b"password='FAKE'", "other.py": b"C"}, ["c.py", "d.py"]
    )
    saved = build(sessions, third)
    assert set(saved) == {"a.py", "b.py", "other.py"}
    for path in ("a.py", "b.py"):
        assert saved[path].id == base[path].id
    assert read_version(saved["other.py"]) == b"C"
    from app.db.models import SnapshotFile

    with sessions() as s:
        assert s.get(SnapshotFile, (third, "other.py")).moved_from == "c.py"
        assert s.get(Source, sid).comparison["ref"] == rid
        assert s.get(Project, 1).revision == 0
    assert (await api("GET", imports.url(sid) + "/" + bid, 1)).status_code == 403
    assert (await api("GET", "documents", 1)).json() == []


async def test_110_reject_cross_source(api, sessions):
    from app.db.models import SnapshotFile
    from app.knowledge.snapshots import manifest

    a, b = await create(api), await create(api, "second")
    _, ra = await confirmed(api, a, {"same.py": b"A"})
    _, rb = await confirmed(api, b, {"same.py": b"B"})
    build(sessions, ra)
    foreign = build(sessions, rb)
    with sessions.begin() as s:
        s.get(SnapshotFile, (ra, "same.py")).version_id = foreign["same.py"].id
    with sessions() as s, pytest.raises(ValueError):
        manifest(s, ra)


async def test_111_recheck(api, sessions):
    from app.db.models import Job, Membership, SnapshotFile, SourceRequest
    from app.jobs import lifecycle
    from app.jobs.failures import Failure
    from app.jobs.source_import import process

    sid = await create(api)
    bid, rid = await confirmed(api, sid, {"a.py": b"a", "b.py": b"b"})
    path = imports.url(sid) + "/" + bid + "/progress"
    assert (await api("GET", path)).json()["state"] == "pending"
    with sessions.begin() as s:
        job = s.get(Job, rid)
        aid = lifecycle.claim(s, rid)
        s.get(Membership, (1, 2)).role = "member"
    with pytest.raises(Failure) as err:
        process(job, aid, sessions)
    assert err.value.code == "access_changed"
    with sessions.begin() as s:
        lifecycle.fail(s, rid, aid, err.value.code)
        assert s.get(SourceRequest, rid).state == "failed"
        assert not s.query(SnapshotFile).count()
    assert (await api("GET", path)).status_code == 403


async def test_112_clean_tree(api, sessions):
    sid = await create(api)
    files = imports.sample("v1")
    bid, rid = await confirmed(
        api,
        sid,
        {**files, ".env": b"x", "skip/bad.bin": b"binary", "secret/key.py": b"password='fake'"},
    )
    build(sessions, rid)
    result = (await api("GET", imports.url(sid) + "/" + bid + "/progress")).json()
    rows = result["tree"]["entries"]
    assert [r["path"] for r in rows if r["type"] == "file"] == sorted(files)
    assert [r["path"] for r in rows if r["type"] == "directory"] == ["src", "src/auth", "src/服务"]
    assert result["tree"]["languages"] == {"python": 4}
    assert result["tree"]["categories"] == {"source": 4}


async def test_113_evidence(api, sessions, tmp_path):
    sid = await create(api)
    sentinel = tmp_path / "EXECUTED"
    bid, rid = await confirmed(
        api,
        sid,
        {
            "pyproject.toml": b'[project]\ndependencies = ["httpx>=0.27"]\n[dependency-groups]\ndev = ["ruff>=0.6"]',
            "uv.lock": b'[[package]]\nname = "httpx"\nversion = "0.28.1"',
            "sub/pyproject.toml": b"[project]\ndependencies = ???",
            "setup.py": f"open({str(sentinel)!r}, 'w').close()".encode(),
        },
    )
    files = build(sessions, rid)
    from app.jobs.stage_cleanup import collect

    with sessions.begin() as s:
        assert collect(s, bid) == 1
    progress = imports.url(sid) + "/" + bid + "/progress"
    stack = (await api("GET", progress)).json()["stack"]
    facts = stack["declarations"] + stack["issues"]
    assert {
        (f["name"], f["kind"], f["version"], f["group"]) for f in facts if f["kind"] == "declared"
    } == {("httpx", "declared", ">=0.27", "runtime"), ("ruff", "declared", ">=0.6", "dev")}
    assert any(
        f["kind"] == "locked" and f["version"] == "0.28.1" and f["path"] == "uv.lock" for f in facts
    )
    assert any(
        f["kind"] == "issue" and f["line"] == 2 and f["path"] == "sub/pyproject.toml" for f in facts
    )
    for f in facts:
        assert files[f["path"]].id == f["version_id"] and f["ecosystem"] == "python"
    assert not sentinel.exists()
    assert (await api("GET", progress, 1)).status_code == 403


async def test_114_by_manifest(api, sessions):
    sid = await create(api)
    bid, rid = await confirmed(
        api,
        sid,
        {
            "a/package.json": b'{"dependencies":{"shared":"^1.0.0"}}',
            "b/package.json": b'{\n"dependencies":{"shared":"^2.0.0"}}',
        },
    )
    files = build(sessions, rid)
    endpoint = imports.url(sid) + "/" + bid + "/progress"
    for path, line, version in (("a/package.json", 1, "^1.0.0"), ("b/package.json", 2, "^2.0.0")):
        response = await api("GET", endpoint, params={"manifest": path})
        assert response.status_code == 200
        [item] = response.json()["stack"]["declarations"]
        assert (item["path"], item["line"], item["version"], item["version_id"]) == (
            path,
            line,
            version,
            files[path].id,
        )
    assert (await api("GET", endpoint, params={"manifest": "other/package.json"})).json()["stack"][
        "declarations"
    ] == []


async def test_115_deployment(api, sessions):
    sid = await create(api)
    bid, rid = await confirmed(
        api,
        sid,
        {
            "compose.yaml": b"services:\n  proxy: {image: nginx:1.27}\n  api: {image: app:v1}\n  db: {image: 'postgres:${TAG}'}",
            "nginx.conf": b"server {\nlocation /api/ {\nproxy_pass http://api:8000/;\n}\n}",
            "sensitive/compose.yml": b"services:\n  discard:\n    environment:\n      DB_PASSWORD: skip-this-115",
        },
    )
    files = build(sessions, rid)
    response = await api("GET", imports.url(sid) + "/" + bid + "/progress")
    assert response.status_code == 200
    assert "skip-this-115" not in response.text and "sensitive/" not in response.text
    facts = response.json()["stack"]["deployments"]
    assert [(f["name"], f["image"]) for f in facts if f["kind"] == "service"] == [
        ("proxy", "nginx:1.27"),
        ("api", "app:v1"),
        ("db", None),
    ]
    [route] = [f for f in facts if f["kind"] == "route"]
    assert (route["name"], route["target"], route["line"], route["target_line"]) == (
        "/api/",
        "api:8000",
        2,
        3,
    )
    assert all(files[f["path"]].id == f["version_id"] for f in facts)
