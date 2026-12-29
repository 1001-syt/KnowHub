"""Disposable MySQL and Redis. All uploaded content is synthetic."""

import pytest
import test_remote
import test_snapshots as snapshots
import test_source_agent as agent
from test_project_import import upload
from test_source_release import candidate, publish
from test_sources import create

host = test_remote.host
sample = test_remote.sample
api = snapshots.api
sessions = snapshots.sessions
anyio_backend = snapshots.anyio_backend
pytestmark = snapshots.pytestmark


async def test_202_capabilities(api, sessions):
    sid = await create(api)
    files = {"README.md": b"# Title", "a.py": b"def f(): pass", "b.py": b"import a"}
    preview = (await upload(api, sid, {"x.xyz": b"unknown", **files})).json()
    assert preview["items"][0]["capabilities"]["level"] == "unsupported"
    await publish(api, sessions, sid, files)
    tree = (await api("GET", "code")).json()[0]["tree"]
    caps = {e["path"]: e["capabilities"] for e in tree["entries"]}
    assert caps["README.md"] == {
        "level": "text",
        "search": True,
        "lines": True,
        "symbols": False,
        "relations": [],
    }
    assert caps["a.py"]["level"] == "structured" and caps["a.py"]["symbols"]
    assert caps["b.py"]["level"] == "relations"
    assert caps["b.py"]["relations"] == ["import"] and not caps["b.py"]["symbols"]


async def test_203_intake(api, sessions, sample):
    from app.db.models import SourceStage
    from app.jobs.repository_sync import sync
    from app.knowledge.preview import inspect_file
    from test_project_files import archive_data
    from test_remote import connect

    expected = {
        "setup.py": "dependency",
        "Dockerfile": "deployment",
        "README": "document",
        "a.py": "python",
        "b.JS": "javascript",
        "c.ts": "typescript",
        "view.tsx": "tsx",
    }
    sample["files"] = {p: str(i) for i, p in enumerate(expected)}
    files = {k: f"x={v}".encode() for k, v in sample["files"].items()}
    local = (await upload(api, await create(api, "dir"), files)).json()
    zid = await create(api, "zip", "zip")
    zipped = (
        await api(
            "POST",
            f"sources/{zid}/stages",
            files={"archive": ("test.zip", archive_data(files.items()))},
        )
    ).json()
    sid = int((await connect(api)).split("/")[1])
    remote = sync(sessions, sid)
    with sessions() as s:
        for rows in [local["items"], zipped["items"], s.get(SourceStage, remote["id"]).items]:
            assert {r["path"]: r["category"] for r in rows if not r["reason"]} == expected
    assert inspect_file("a.py", b"x=0", 3)["error"] == "extension"


async def test_204_first(api):
    extensions = {
        "java": "java",
        "go": "go",
        "c": "c",
        "h": "c",
        "cc": "cpp",
        "cpp": "cpp",
        "hpp": "cpp",
        "cs": "csharp",
        "rs": "rust",
        "php": "php",
    }
    cases = {
        name: lang
        for ext, lang in extensions.items()
        for name in ("x." + ext, "Y." + ext.swapcase())
    }
    stage = (
        await upload(api, await create(api), dict.fromkeys([*cases, "a.zzz"], b"plain"))
    ).json()
    for row in stage["items"]:
        cap = row["capabilities"]
        if row["path"] == "a.zzz":
            assert row["reason"] == "unsupported" and not cap["search"]
        else:
            assert row["category"] == cases[row["path"]]
            assert cap["level"] == "text" and cap["lines"] and not cap["symbols"]


async def test_205_more(api, sessions):
    ext = {
        "vue": "vue",
        "html": "html",
        "css": "css",
        "scss": "scss",
        "kt": "kotlin",
        "kts": "kotlin_script",
        "swift": "swift",
        "dart": "dart",
        "rb": "ruby",
        "sql": "sql",
        "sh": "shell",
        "ps1": "powershell",
    }
    files = {"unit." + k: ("// one\r\nunique_" + k).encode() for k in ext}
    files["unit.vue"] = (
        b"<template>unique_vue</template>\r\n<script>throw 1</script>\n<style>body{}</style>"
    )
    rid = await publish(api, sessions, await create(api), files)
    entries = (await api("GET", "code")).json()[0]["tree"]["entries"]
    assert len(entries) == len(ext)
    for e in entries:
        path = e["path"]
        assert e["category"] == ext[path.split(".")[1]]
        for i, line in enumerate(files[path].splitlines(True), 1):
            r = await api(
                "POST",
                "code/read",
                json={"snapshot_id": rid, "version_id": e["version_id"], "first": i, "last": i},
            )
            assert r.json()["text"].encode() == line


async def test_206_exclusion(api, sessions):
    sid = await create(api)
    files = dict.fromkeys(
        [
            "src/A.java",
            "vendor/A.java",
            "target/A.java",
            "x.generated.go",
            "private-key.cs",
            "a.min.css",
            "obj/A.cs",
        ],
        b"class A {}",
    )
    files.update({"x.rs": b"x\0", "x.kt": b"\xff", "x.php": b"password = 'fake106'"})
    result = (await upload(api, sid, files)).json()
    assert [r["path"] for r in result["items"] if r["digest"]] == ["src/A.java"]
    assert (await upload(api, sid, {"big.go": b"x" * 2097153})).status_code == 413
    await publish(api, sessions, sid, files)
    entries = (await api("GET", "code")).json()[0]["tree"]["entries"]
    assert [e["path"] for e in entries if e["type"] == "file"] == ["src/A.java"]


@pytest.mark.parametrize("error", ["grammar", "timeout", "crash"])
async def test_207_failure(api, sessions, monkeypatch, error):
    from app.jobs.failures import Failure
    from app.knowledge import source_parser

    sid = await create(api)
    rid = await publish(
        api, sessions, sid, {"a.go": b"func A(){}", "b.py": b"def ok(): pass\ndef broken("}
    )

    def fail(path, *args):
        raise source_parser.ParserFailure(path, error)

    monkeypatch.setattr(source_parser, "analyze", fail)
    with pytest.raises(Failure, match="parser_failure"):
        await candidate(api, sessions, sid, {"b.py": b"def next(): pass"})
    current = (await api("GET", "code")).json()[0]
    assert current["snapshot_id"] == rid
    a, b = current["tree"]["entries"]
    assert a["analysis"]["status"] == "text" and not a["capabilities"]["symbols"]
    assert b["analysis"]["status"] == "partial" and b["analysis"]["first_error"]["first"] == 2
    assert b["capabilities"]["symbols"]


@pytest.fixture
def legacy_java(monkeypatch):
    monkeypatch.setenv("KH_JAVA_INDEX", "text")


async def test_209_search(api, sessions, legacy_java):
    files = {
        "Gate.java": "// 中文入口\nvoid doWork(){}".encode(),
        "gate.go": "// 中文入口\nfunc doWork(){}".encode(),
        "big.rs": b"x" * 16385 + b"\nusable",
    }
    await publish(api, sessions, await create(api), files)
    for q in ["Gate.java", "gate.go", "中文入口", "doWork", "usable"]:
        hits = (await api("GET", "code/search", params={"q": q})).json()["hits"]
        paths = {h["path"] for h in hits}
        assert (
            {q} if "." in q else {"big.rs"} if q == "usable" else {"Gate.java", "gate.go"}
        ) <= paths
        for h in hits:
            body = {k: h[k] for k in ("snapshot_id", "version_id", "first", "last")}
            result = await api("POST", "code/read", json=body)
            assert result.status_code == 200 and result.json()["text"].encode() in files[h["path"]]
            if h["path"] == "big.rs":
                assert (await api("POST", "code/read", json=body | {"first": 1})).status_code == 422
    assert not (await api("GET", "code/definitions?name=doWork")).json()
    assert not (await api("GET", "code/relations?kind=call&q=doWork")).json()


async def test_210_atomic(api, sessions, monkeypatch, legacy_java):
    from app.db.models import SourceHit
    from app.knowledge import source_index

    sid = await create(api)
    old = await publish(api, sessions, sid, {"old.go": b"previous"})
    await api("PUT", f"sources/{sid}/readers/1")
    files = {"a.go": b"alpha", "b.java": b"bravo"}
    original = source_index.index_file

    def fail(s, row, v):
        original(s, row, v)
        if row.path == "b.java":
            raise RuntimeError("injected")

    with monkeypatch.context() as patch, pytest.raises(RuntimeError, match="injected"):
        patch.setattr(source_index, "index_file", fail)
        await candidate(api, sessions, sid, files)
    assert (await api("GET", "code", 1)).json()[0]["snapshot_id"] == old
    url, bad = await candidate(api, sessions, sid, files)
    with sessions.begin() as s:
        s.query(SourceHit).filter_by(snapshot_id=bad, path="b.java").update({"body": "wrong"})
    assert (await api("POST", url)).status_code == 409
    assert not (await api("GET", "code/search?q=alpha", 1)).json()["hits"]
    url, new = await candidate(api, sessions, sid, files)
    assert (await api("POST", url, 1)).status_code == 403
    assert (await api("POST", url)).status_code == 200
    assert (await api("POST", url)).status_code == 409
    for q in ["alpha", "bravo"]:
        hits = (await api("GET", "code/search?q=" + q, 1)).json()["hits"]
        assert [h["snapshot_id"] for h in hits] == [new]


async def test_211_increment(api, sessions, monkeypatch):
    from app.db.models import SnapshotFile
    from app.knowledge import text_chunks

    sid = await create(api)
    files = {f"p{i}.go": f"func U{i}()".encode() for i in range(100)}
    await publish(api, sessions, sid, files)
    calls = []
    split = text_chunks.split

    def observe(data):
        calls.append(data)
        return split(data)

    monkeypatch.setattr(text_chunks, "split", observe)
    files["p1.go"] = b"modified"
    rid = await publish(api, sessions, sid, files)
    assert calls == [b"modified"]
    with sessions() as s:
        assert (
            sum(r.analysis["reused"] for r in s.query(SnapshotFile).filter_by(request_id=rid)) == 99
        )
    files["moved.go"] = files.pop("p2.go")
    del files["p3.go"]
    calls.clear()
    await publish(api, sessions, sid, files, ["p2.go", "p3.go"])
    assert calls == [files["moved.go"]]
    for p in ("p2.go", "p3.go"):
        assert p not in [h["path"] for h in (await api("GET", "code/search?q=" + p)).json()["hits"]]
    calls.clear()
    monkeypatch.setattr(text_chunks, "RULE", "physical-test")
    rid = await publish(api, sessions, sid, files)
    assert len(calls) == 99 and (await api("GET", "code")).json()[0]["snapshot_id"] == rid


@pytest.mark.parametrize("remote", [False, True])
async def test_212_history(api, sessions, sample, remote):
    import json

    from app.jobs import answers, tools
    from app.jobs.repository_sync import approve, sync
    from app.knowledge.citations import Registry
    from test_phase6 import start
    from test_remote import connect, consume

    if remote:
        url = await connect(api, token="owner-canary")
        sid = int(url.split("/")[1])
        sample["files"] = {"a.go": "1"}
        preview = sync(sessions, sid)
        with sessions.begin() as s:
            rid = approve(s, sid, preview["id"], preview["token"], 2)
        consume(sessions, rid)
    else:
        sid = await create(api)
        rid = await publish(api, sessions, sid, {"a.go": b"x=1\nx=2"})
    await api("PUT", f"sources/{sid}/readers/1")
    if remote:
        assert (await api("PUT", url + "/access", 1, json={"token": "member-canary"})).is_success
    version = (await api("GET", "code", 1)).json()[0]["tree"]["entries"][0]["version_id"]
    with sessions.begin() as s:
        ctx = start(s)
        job = tools.guard(s, ctx)
        reg = Registry(job)
        ref = reg.offer_source(s, rid, version, 1, 1)["id"]
        original = reg.items[ref]
        for changes in [{"first": 2, "last": 2}, {"version_id": version + 100}]:
            reg.items[ref] = original | changes
            with pytest.raises(ValueError):
                reg.verify(s, job, ref)
        reg.items[ref] = original
        answers.publish(s, ctx, reg, json.dumps([{"text": "x=1", "refs": [ref]}]))
    path = "/api/jobs/references/" + ref
    for i, (status, name, blob, removed) in enumerate(
        [
            ("updated", "a.go", "2", []),
            ("moved", "b.go", "2", ["a.go"]),
            ("deleted", "c.go", "3", ["b.go"]),
        ]
    ):
        if remote:
            sample.update(sha="bcd"[i] * 40, files={name: blob})
            consume(sessions, sync(sessions, sid)["task_id"])
        else:
            await publish(api, sessions, sid, {name: f"x={blob}".encode()}, removed)
        r = (await api("GET", path, 1)).json()
        assert r["status"] == status and r["text"].strip() == "x=1" and r["version"] == version
        assert r["commit_sha"] == ("a" * 40 if remote else None)
    await api("DELETE", f"sources/{sid}/readers/1")
    assert (await api("GET", path, 1)).status_code == 404


runtime = agent.runtime


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_213_text_only(api, sessions, monkeypatch, runtime, tmp_path, legacy_java):
    import json

    files = {
        "A.java": b'// workHere\nString s="workHere";\nvoid workHere(){}',
        "B.java": b"void workHere(){}",
    }
    await agent.project(api, sessions, monkeypatch, files)
    agent.finish(await agent.begin(api, sessions, "workHere"), sessions)
    log = [json.loads(x) for x in (tmp_path / "source-log").read_text(encoding="utf8").splitlines()]
    hits = [r for item in log if item["name"] == "search_source" for r in item["rows"]]
    assert {r["path"] for r in hits} == set(files) and all(r["basis"] == "text" for r in hits)
    assert sum(r["text"].count("workHere") for r in hits) == 4
    for i, q in enumerate(["workHere 的调用链", "谁是 workHere 的唯一实现"]):
        rows = agent.finish(await agent.begin(api, sessions, q, "which" + str(i)), sessions)
        assert "仅为文本命中" in rows[0]["text"] and len(rows[0]["refs"]) == 4
        for key in rows[0]["refs"]:
            part = (await api("GET", "/api/jobs/references/" + key, 1)).json()
            assert part["first"] == part["last"] and "workHere" in part["text"]


async def test_214_browser(monkeypatch):
    import asyncio
    import subprocess
    import sys

    monkeypatch.setenv("KH_WEB_TEST", "214 |168 |129 ")
    monkeypatch.setenv("KH_ALT_WEB_TEST", "1")
    await asyncio.to_thread(
        subprocess.run, [sys.executable, "tests/phase2_web.py", "--documents"], check=True
    )


@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_215_policy(api, sessions, monkeypatch, runtime, tmp_path):
    import json

    from app.db.models import Job
    from app.jobs import answers, lifecycle
    from app.jobs.failures import Failure
    from app.jobs.source_tools import SourceTools
    from app.knowledge.citations import Registry
    from app.knowledge.guide_cache import build

    files = {"private/late.go": b"func late() {\n" + b"// harmless\n" * 25 + b"return 92731;"}
    sid = await agent.project(api, sessions, monkeypatch, files, False)
    policy = f"sources/{sid}/external-policy"
    calls = tmp_path / "calls"
    log = tmp_path / "source-log"
    version = 0
    for i, allowed in enumerate([[], ["paths_symbols"], ["paths_symbols", "code"]]):
        r = await api("PUT", policy, json={"version": version, "allowed": allowed})
        assert r.is_success, r.text
        version = r.json()["version"]
        if i == 0:
            guide = (await api("GET", "guide", 1)).json()
            with sessions.begin() as s:
                lifecycle.claim(s, guide["task"])
                job = s.get(Job, guide["task"])
            build(sessions, job)
        agent.finish(await agent.begin(api, sessions, "补读 late", "allow" + str(i)), sessions)
        assert calls.exists() == log.exists() == (i == 2)
    records = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
    assert [r["name"] for r in records] == ["search_source", "read_lines"]
    assert records[1]["rows"][0]["basis"] == "text" and "92731" in str(records[1])
    job = await agent.begin(api, sessions, "补读 late", "revoke")
    tool = SourceTools(Registry(job))

    def invoke(name, **args):
        with sessions.begin() as s:
            return tool.call(
                s,
                {
                    "version": "1",
                    "kind": "tool",
                    "request_id": "r",
                    "run_id": job.id,
                    "attempt_id": job.attempt_id,
                    "args": dict(name=name, **args),
                },
            )["rows"]

    loc = invoke("search_source", query="late")[0]
    before = (calls.read_bytes(), log.read_bytes())
    assert (
        await api("PUT", policy, json={"version": r.json()["version"], "allowed": []})
    ).is_success
    with pytest.raises((Failure, lifecycle.Conflict)):
        invoke("read_lines", locator=loc["locator"], first=27, last=27)
    with pytest.raises((Failure, lifecycle.Conflict)):
        answers.run(job, job.attempt_id)
    rows = agent.finish(await agent.begin(api, sessions, "late", "again"), sessions)
    assert "站内" in str(rows)
    assert (await api("GET", "/api/jobs/references/" + rows[0]["refs"][0], 1)).is_success
    assert (calls.read_bytes(), log.read_bytes()) == before


async def test_218_upgrade(api, sessions, monkeypatch):
    import json

    from app.jobs import answers, tools
    from app.jobs.failures import Failure
    from app.knowledge import source_parser
    from app.knowledge.citations import Registry
    from test_phase6 import start

    sid = await create(api)
    data = {"Unit.java": b"class Unit { int welcome(){return 42;} }"}
    # Simulate a previous installation with a text-only registration, never a parse failure.
    with monkeypatch.context() as m:
        m.setenv("KH_JAVA_INDEX", "text")
        old = await publish(api, sessions, sid, data)
    await api("PUT", f"sources/{sid}/readers/1")

    async def current():
        return (await api("GET", "code/search?q=welcome", 1)).json()["hits"]

    (hit,) = await current()
    assert hit["kind"] == "text"
    with sessions.begin() as s:
        ctx = start(s)
        reg = Registry(tools.guard(s, ctx))
        key = reg.offer_source(s, old, hit["version_id"], 1, 1)["id"]
        answers.publish(s, ctx, reg, json.dumps([{"text": "return 42", "refs": [key]}]))

    def fail(path, *args):
        raise source_parser.ParserFailure(path, "timeout")

    with monkeypatch.context() as m, pytest.raises(Failure, match="parser_failure"):
        m.setattr(source_parser, "analyze", fail)
        await candidate(api, sessions, sid, data)
    assert await current() == [hit]
    url, rid = await candidate(api, sessions, sid, data)
    assert await current() == [hit]
    assert (await api("POST", url)).json()["state"] == "published"
    (new,) = await current()
    assert new["kind"] == "definition" and new["version_id"] == hit["version_id"]
    assert (await api("GET", "code/definitions?name=welcome")).json()
    from deploy.snapshot import rebuild

    with sessions.begin() as s:
        assert rebuild(s) > 0
    back = f"sources/{sid}/stages/restore-text"
    args = {"current": rid, "target": old}
    assert (await api("POST", back, 1, json=args)).status_code == 403
    assert (await api("POST", back, json=args)).status_code == 200
    assert (await api("POST", back, json=args)).status_code == 409
    assert await current() == [hit]
    assert not (await api("GET", "code/definitions?name=welcome")).json()
    assert (await api("GET", "/api/jobs/references/" + key, 1)).json()["text"] == data[
        "Unit.java"
    ].decode()


@pytest.mark.parametrize("size", [100, 1000, 5000])
@pytest.mark.parametrize("runtime", ["offline"], indirect=True)
async def test_219_mixed(api, sessions, size, runtime, monkeypatch, tmp_path):
    import json
    from time import perf_counter

    from app.db.models import ModelConfiguration, SnapshotFile, SourceStage
    from app.jobs import answers, tools
    from app.jobs.worker import app
    from app.jobs.worker import publish as send
    from app.knowledge.citations import Registry
    from app.knowledge.project_files import RULES, TEXT_LANGUAGES
    from local_data import isolated_broker
    from test_phase3 import consumer, wait_for
    from test_phase6 import start
    from test_snapshots import confirmed

    sid = await create(api)
    sample = {
        "start.py": b"def lightPython(): return 42",
        "a.js": b"function lightJs(){}",
        "b.ts": b"function lightTs(){}",
        "c.tsx": b"export function Home(){return <div/>}",
        "README.md": b"# Light study",
        "requirements.txt": b"flask==3.1.0",
    }
    for language in sorted(TEXT_LANGUAGES):
        ext = next(ext for ext, v in RULES["extensions"].items() if v == language)
        sample["probe." + ext] = ("probe" + language).encode()
    sample["probe.java"] = b"class Probe { void lightJava(){} }"
    sample["probe.go"] = b"func lightGo(){}"
    data = {
        **sample,
        **{f"pkg/file{i}.go": f"func Unique{i}(){{}}".encode() for i in range(size - len(sample))},
    }
    info = {"size": size, "bytes": sum(map(len, data.values()))}
    if size == 5000:
        begin = perf_counter()
        response = await upload(api, sid, data)
        assert response.status_code == 413 and response.json()["error"]["code"] == "file_count"
        assert not (await api("GET", "code")).json()
        with sessions() as s:
            assert not s.query(SourceStage).count()
        print("REJECT", round(perf_counter() - begin, 3), info, flush=True)
        return
    mid = await agent.qa.configure(api, monkeypatch)
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, mid)
        model.active = model.verified = True
    assert (await api("PUT", f"sources/{sid}/readers/1")).is_success
    with isolated_broker(), consumer("documents", "app.jobs.worker:app") as child:
        for label in ["initial", "update"]:
            if label == "update":
                data["pkg/file0.go"] = b"func ChangedOne(){}"
            begin = perf_counter()
            bid, rid = await confirmed(api, sid, data)
            send(app, rid, "source")
            wait_for(sessions, child, rid, "succeeded", timeout=600)
            response = await api("POST", f"sources/{sid}/stages/{bid}/publish")
            assert response.is_success, response.text
            info[label] = round(perf_counter() - begin, 3)
            with sessions() as s:
                rows = s.query(SnapshotFile).filter_by(request_id=rid).all()
                assert len(rows) == size
                rebuilt = {r.path for r in rows if not (r.analysis or {}).get("reused")}
                info["reused"] = size - len(rebuilt)
                print("MIXED", info, flush=True)
                assert rebuilt == (set(data) if label == "initial" else {"pkg/file0.go"})
    directory = (await api("GET", "code", 1)).json()[0]
    versions = {
        e["path"]: e["version_id"] for e in directory["tree"]["entries"] if e["type"] == "file"
    }
    assert set(versions) == set(data)
    with sessions.begin() as s:
        ctx = start(s)
        reg = Registry(tools.guard(s, ctx))
        refs = {p: reg.offer_source(s, rid, versions[p], 1, 1)["id"] for p in sample}
        answers.publish(
            s, ctx, reg, json.dumps([{"text": "probe", "refs": [k]} for k in refs.values()])
        )
    for p, k in refs.items():
        response = await api("GET", "/api/jobs/references/" + k, 1)
        assert response.json()["text"].encode() == data[p]
    rows = agent.finish(
        await agent.begin(api, sessions, "lightJava lightGo lightPython", "mixed"), sessions
    )
    assert "站内" in str(rows)
    found = {
        (await api("GET", "/api/jobs/references/" + k, 1)).json()["path"] for k in rows[0]["refs"]
    }
    assert {"probe.java", "probe.go", "start.py"} <= found
    await api("DELETE", f"sources/{sid}/readers/1")
    assert (await api("GET", "code", 1)).json() == []
    for k in refs.values():
        assert (await api("GET", "/api/jobs/references/" + k, 1)).status_code == 404
    assert not (tmp_path / "calls").exists()


async def test_217_java(api, sessions):
    from app.db.models import SnapshotFile, SourceAnalysis
    from language_review import CASES

    sid = await create(api)
    rid = await publish(api, sessions, sid, {"Scope.java": CASES["Scope.java"][0]})
    with sessions() as s:
        row = s.get(SnapshotFile, (rid, "Scope.java"))
        assert row.analysis["errors"] == 1
        assert "0.23.5" in s.get(SourceAnalysis, row.analysis_id).parser
    hits = (await api("GET", "code/definitions?name=book")).json()
    assert [(h["owner"], h["first"]) for h in hits] == [("North", 2), ("South", 6)]
    assert not (await api("GET", "code/definitions?name=fake")).json()
    assert not (await api("GET", "code/relations?kind=call")).json()
    entry = (await api("GET", "code")).json()[0]["tree"]["entries"][0]
    assert entry["capabilities"]["level"] == "structured" and not entry["capabilities"]["relations"]
