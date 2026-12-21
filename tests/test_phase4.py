import os
from datetime import datetime

import pytest
import test_phase3
from app.db.models import Document, DocumentVersion, ImportBatch, ImportItem
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

sessions = test_phase3.sessions
pytestmark = pytest.mark.skipif(
    os.getenv("KNOWHUB_INTEGRATION") != "test", reason="isolated database required"
)


def test_32_records(sessions):
    with sessions.begin() as s:
        doc = Document(project_id=1, path="A/说明.md")
        batch = ImportBatch(project_id=1, user_id=2)
        s.add_all(
            [
                doc,
                batch,
                Document(project_id=1, path="B/说明.md"),
                Document(project_id=2, path=doc.path),
            ]
        )
        s.flush()
        v = DocumentVersion(
            document_id=doc.id,
            number=1,
            digest="a" * 64,
            user_id=2,
            uploaded_at=batch.uploaded_at,
            published_at=datetime.now(),
        )
        s.add(v)
        s.flush()
        s.add_all(
            [
                ImportItem(batch_id=batch.id, path=doc.path, state="published", version_id=v.id),
                ImportItem(batch_id=batch.id, path="bad.md", state="failed", error="encoding"),
            ]
        )
    with pytest.raises(IntegrityError), sessions.begin() as s:
        s.add(Document(project_id=1, path=doc.path))
    with pytest.raises(TypeError), sessions.begin() as s:
        s.get(DocumentVersion, v.id).digest = "b" * 64
    with sessions() as s:
        assert set(s.scalars(select(ImportItem.state))) == {"published", "failed"}
        assert s.get(DocumentVersion, v.id).digest == "a" * 64


def test_33_paths():
    from app.knowledge.paths import paths

    assert paths([r"资料\资料\中文 A.md", "资料/a/b.md", "资料/A/b.md"], "资料/") == [
        "资料/中文 A.md",
        "a/b.md",
        "A/b.md",
    ]
    for bad in ["/a", "C:a", r"\\server\a", "a/../b", "./a", "a//b", "a/\0", "a/ ", "a/.. /b"]:
        with pytest.raises(ValueError):
            paths([bad])
    for pair in [[r"a\b", "a/b"], ["é.md", "e\u0301.md"]]:
        with pytest.raises(ValueError):
            paths(pair)
    with pytest.raises(ValueError):
        paths(["其他/a.md"], "资料")


def test_34_storage(tmp_path, sessions, monkeypatch):
    from app.knowledge.storage import Storage
    from app.main import app
    from starlette.routing import Mount

    store = Storage(tmp_path)
    for i, data in enumerate([b"one", b"two"], 1):
        key = store.key()
        with store.writer(key) as f:
            f.write(data)
        store.publish(key, 1, 2, i)
    assert store.read(1, 2, 1) == b"one" and store.read(1, 2, 2) == b"two"
    with pytest.raises(FileExistsError):
        store.publish(key, 1, 2, 1)
    for invalid in ("../x", "/path", "0" * 33):
        with pytest.raises(ValueError):
            store.staged(invalid)
        with pytest.raises(ValueError):
            store.read(1, invalid, 2)
    with pytest.raises(FileNotFoundError):
        store.publish(store.key(), 1, 2, 3)
    with sessions() as s:
        assert not s.scalar(select(DocumentVersion))
    assert not any(isinstance(route, Mount) for route in app.routes)


def test_35_preview():
    from app.knowledge.preview import inspect_file, limits, preview

    valid = inspect_file("中.md", "文".encode(), 3)
    old = {"中.md": valid["digest"], "b.md": "other", "old.md": "old"}
    rows = [
        valid,
        inspect_file("b.md", b"ok", 2),
        inspect_file("c.MD", b"1", 1),
        inspect_file("bad.md", b"\xff", 1),
        inspect_file("a.txt", b"t", 1),
        inspect_file("big.md", b"", limits()[0] + 1),
    ]
    result = preview(rows, old)
    assert [r["action"] for r in result["items"]] == [
        "unchanged",
        "replace",
        "new",
        "invalid",
        "invalid",
        "invalid",
    ]
    assert [r["error"] for r in rows[3:]] == ["encoding", "extension", "size"]
    assert result["retained"] == ["old.md"]
    assert preview([valid] * 101, old)["error"] == "count"
    assert preview([dict(valid, size=limits()[2] + 1)], old)["error"] == "total"
    assert result["token"] != preview(rows, {})["token"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def api(sessions, tmp_path, monkeypatch):
    import secrets

    import httpx
    from app.api.protection import name
    from app.db.models import LoginToken
    from app.main import create_app

    monkeypatch.setenv("KH_DOCUMENT_ROOT", str(tmp_path))
    monkeypatch.setenv("KH_ORIGIN", "https://test")
    tokens = {i: secrets.token_urlsafe(32) for i in range(1, 6)}
    with sessions.begin() as s:
        s.add_all(LoginToken(token=t, user_id=i) for i, t in tokens.items())
    app = create_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as client,
    ):

        async def call(method, path, uid=2, **kwargs):
            client.cookies.clear()
            client.cookies.set(name("session"), tokens[uid])
            client.cookies.set(name("csrf"), "test")
            return await client.request(
                method,
                path if path.startswith("/api/") else "/api/projects/1/" + path,
                headers={"origin": "https://test", "x-csrf-token": "test"},
                **kwargs,
            )

        yield call


async def upload(api, files, uid=2, submit=True):
    import json

    payload = {
        "files": [("files", ("upload.md", data)) for data in files.values()],
        "data": {"paths": json.dumps(list(files))},
    }
    response = await api("POST", "imports/preview", uid, **payload)
    if not submit or response.status_code != 200:
        return response
    payload["data"]["token"] = response.json()["token"]
    return await api("POST", "imports", uid, **payload)


@pytest.mark.anyio
async def test_36_submit(api, sessions, tmp_path, clean_queue):
    from app.db.models import Job
    from app.jobs.outbox import deliver
    from app.jobs.worker import publish
    from phase3_worker import app
    from test_phase3 import consumer, wait_for

    for uid in (1, 4, 5):
        assert (await api("POST", "imports", uid)).status_code == 403
        assert (await upload(api, {"a.md": b"a"}, uid)).status_code == 403
    assert (
        await api(
            "POST",
            "imports",
            files={"files": ("a.md", b"partial")},
            data={"paths": '["a.md","b.md"]', "token": "wrong"},
        )
    ).status_code == 422
    assert (
        await api(
            "POST",
            "imports",
            files={"files": ("a.md", b"partial")},
            data={"paths": '["a.md"]', "token": "wrong"},
        )
    ).status_code == 409
    with sessions() as s:
        assert not s.scalar(select(Job)) and not s.scalar(select(Document))
    assert not list(tmp_path.rglob("stage/*"))
    r = await upload(api, {"子/a.md": b"doc"})
    assert r.status_code == 202, r.text
    jid = r.json()["job_id"]
    with sessions.begin() as s:
        assert s.get(Job, jid).state == "queued"
        assert deliver(s, lambda j, k: publish(app, j, k), ["import"]) == jid
    with consumer("documents") as worker:
        assert wait_for(sessions, worker, jid, "succeeded").result_ref == f"probe-{worker.pid}"


def test_37_parse(tmp_path):
    from hashlib import sha256

    from app.knowledge.markdown import parse

    flag = tmp_path / "unsafe"
    raw = f"\ufeff# 项目\r\n\r\n中文🙂\r\r- 项目一\n- 项目二\n\n|a|b|\n|---|---|\n|1|2|\n\n~~~sh\ntouch {flag}\n~~~".encode()
    before = sha256(raw).digest()
    doc = parse(raw)
    assert not doc.text.startswith("\ufeff") and "\r" not in doc.text
    assert [b.kind for b in doc.blocks] == ["heading", "paragraph", "list", "table", "code"]
    assert sha256(raw).digest() == before and not flag.exists()
    assert "touch" in doc.blocks[-1].text
    with pytest.raises(ValueError):
        parse(b"   ")


def test_38_split():
    from app.knowledge.markdown import parse
    from app.knowledge.split import split

    raw = ("# 重名\n\n中文🙂\n\n第二段\n\n# 重名\n\n" + "中🙂" * 700).encode()
    result = split(parse(raw))
    assert result == split(parse(raw))
    blocks, chunks = result
    assert [b["section"] for b in blocks] == [1, 1, 1, 4, 4]
    assert chunks[0]["sources"] == [1, 2, 3]
    assert all(len(c["body"]) <= 1000 for c in chunks)
    assert "".join(c["body"] for c in chunks if c["sources"] == [5]) == "中🙂" * 700
    assert all(c["section"] == blocks[i - 1]["section"] for c in chunks for i in c["sources"])


def test_39_ngram(sessions, monkeypatch):
    from app.knowledge.indexing import index_version
    from app.knowledge.markdown import parse
    from sqlalchemy import text

    def add(s):
        doc = Document(project_id=1, path="词.md")
        s.add(doc)
        s.flush()
        version = DocumentVersion(
            document_id=doc.id,
            number=1,
            user_id=2,
            digest="f" * 64,
            uploaded_at=datetime.now(),
            published_at=datetime.now(),
        )
        s.add(version)
        s.flush()
        index_version(s, version.id, parse("# 架构\n\n项目导览 API v2.3.4 云 X".encode()))
        doc.current_id = version.id

    from app.knowledge import indexing

    with monkeypatch.context() as m:
        m.setattr(indexing, "check_index", lambda s: (_ for _ in ()).throw(RuntimeError()))
        with pytest.raises(RuntimeError), sessions.begin() as s:
            add(s)
    with sessions.begin() as s:
        assert not s.scalar(select(Document))
        add(s)
    with sessions() as s:
        for term in ("项目导览", "API", "v2.3.4", "架构"):
            assert (
                s.scalar(
                    text(
                        "select count(*) from document_chunks where match(title,body,terms) against (:term in boolean mode)"
                    ),
                    {"term": term},
                )
                == 1
            ), term
        for term in ("云", "X", "v2.3.4"):
            assert (
                s.scalar(
                    text("select count(*) from document_chunks where locate(:term,terms)>0"),
                    {"term": term},
                )
                == 1
            )


@pytest.mark.anyio
async def test_40_atomic(api, sessions, monkeypatch):
    from app.db.models import Chunk, Job, Outbox, Project, Revision
    from app.jobs.lifecycle import claim
    from app.knowledge import publication as pub
    from app.knowledge.markdown import parse
    from app.knowledge.storage import Storage

    raw = b"# Hello"
    result = (await upload(api, {"a.md": raw})).json()
    jid = result["job_id"]
    with sessions.begin() as s:
        aid = claim(s, jid)
        iid = s.scalar(select(ImportItem.id))
    for name in ("publish", "index_version", "revise", "overview"):
        with monkeypatch.context() as m:
            target = Storage if name == "publish" else pub
            original = getattr(target, name)

            def fault(*args, original=original, **kwargs):
                original(*args, **kwargs)
                raise OSError()

            m.setattr(target, name, fault)
            with pytest.raises(OSError), sessions.begin() as s:
                pub.release(s, jid, aid, iid, parse(raw))
        with sessions() as s:
            assert s.get(Project, 1).revision == 0
            for model in (Document, DocumentVersion, Chunk, Revision):
                assert not s.scalar(select(model))
            assert not s.scalar(select(Job).filter_by(kind="overview"))
    with sessions.begin() as s:
        pub.release(s, jid, aid, iid, parse(raw))
    with sessions() as s:
        doc = s.scalar(select(Document))
        assert Storage().read(1, doc.id, doc.current_id) == raw
        assert s.scalar(select(Chunk)).version_id == doc.current_id
        guide = s.scalar(select(Job).filter_by(kind="overview"))
        assert guide.revision == 1 and s.get(Outbox, guide.id).sent_at is None


@pytest.mark.anyio
async def test_40_worker(api, sessions, clean_queue):
    from app.jobs.outbox import deliver
    from app.jobs.worker import HANDLERS, app, publish
    from test_phase3 import consumer, wait_for

    jid = (await upload(api, {"a.md": b"# test"})).json()["job_id"]
    with sessions.begin() as s:
        assert deliver(s, lambda j, k: publish(app, j, k), HANDLERS) == jid
    with consumer("documents", "app.jobs.worker:app") as process:
        wait_for(sessions, process, jid, "succeeded")
    with sessions.begin() as s:
        assert s.scalar(select(Document)).current_id
        sent = []
        assert deliver(s, lambda j, k: sent.append(k), HANDLERS)
        assert sent == ["overview"]


def run_import(sessions, jid):
    from app.db.models import Job
    from app.jobs import lifecycle
    from app.knowledge.publication import process

    with sessions.begin() as s:
        aid = lifecycle.claim(s, jid)
        job = s.get(Job, jid)
    ref = process(job, aid)
    with sessions.begin() as s:
        lifecycle.complete(s, jid, aid, ref)


async def imported(api, sessions, files):
    r = await upload(api, files)
    assert r.status_code == 202, r.text
    run_import(sessions, r.json()["job_id"])
    return r.json()["id"]


@pytest.mark.anyio
async def test_41_replace(api, sessions):
    from concurrent.futures import ThreadPoolExecutor

    from app.db.models import Project
    from app.domain.revisions import versions
    from app.knowledge.storage import Storage

    await imported(api, sessions, {"a.md": b"first"})
    await imported(api, sessions, {"a.md": b"first"})
    await imported(api, sessions, {"a.md": b"  "})
    with sessions() as s:
        assert s.get(Project, 1).revision == 1
        doc = s.scalar(select(Document))
        old = doc.current_id
        assert s.scalar(select(ImportItem).filter_by(state="failed")).error == "parse"
    jids = [(await upload(api, {"a.md": data})).json()["job_id"] for data in (b"second", b"third")]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda j: run_import(sessions, j), jids))
    await imported(api, sessions, {"renamed.md": b"first"})
    with sessions() as s:
        assert s.get(Project, 1).revision == 4
        assert len(versions(s, 1, 4)) == 2
        assert Storage().read(1, doc.id, old) == b"first"
        assert [s.get(DocumentVersion, versions(s, 1, n)[doc.id]).number for n in [1, 2, 3]] == [
            1,
            2,
            3,
        ]
        assert s.get(Document, doc.id).current_id == versions(s, 1, 3)[doc.id]


@pytest.mark.anyio
async def test_42_read(api, sessions):
    await imported(api, sessions, {"目录/a.md": b"# Old"})
    await imported(api, sessions, {"目录/a.md": "# 现行\n\n正文🙂".encode()})
    item = (await api("GET", "documents", 1)).json()[0]
    assert item["version"] == 2 and "replace_path" not in item
    assert (await api("GET", "documents")).json()[0]["replace_path"] == "目录/a.md"
    path = f"documents/{item['id']}"
    doc = (await api("GET", path, 1)).json()
    assert doc["blocks"][1]["body"] == "正文🙂" and doc["sections"][0]["title"] == "现行"
    assert "Old" not in doc["text"]
    with sessions() as s:
        old = s.scalar(select(DocumentVersion.id).filter_by(number=1))
    assert (await api("GET", path + f"/versions/{old}", 1)).status_code == 404
    assert "Old" not in (await api("GET", path + f"?version_id={old}", 1)).text
    for uid in (4, 5):
        for url in ("documents", path):
            assert (await api("GET", url, uid)).status_code == 403


@pytest.mark.anyio
async def test_43_delete(api, sessions):
    from app.db.models import Job, Project
    from app.domain.revisions import versions
    from app.knowledge.storage import Storage

    await imported(api, sessions, {"a.md": b"one", "b.md": b"two"})
    first, second = (await api("GET", "documents")).json()
    did = first["id"]
    path = f"documents/{did}"
    assert (await api("DELETE", path, 1)).status_code == 403
    assert (await api("DELETE", path + "?version=9")).status_code == 409
    assert (await api("DELETE", path + "?version=1")).status_code == 204
    assert (await api("GET", path)).status_code == 404
    with sessions() as s:
        old = versions(s, 1, 2)[did]
        assert list(versions(s, 1, 3)) == [second["id"]]
        assert s.get(Project, 1).last_deletion_revision == 3
        assert s.scalar(select(Job).filter_by(kind="overview", revision=3))
    await imported(api, sessions, {"a.md": b"one"})
    assert (await api("GET", path)).json()["version"] == 2
    with sessions() as s:
        assert versions(s, 1, 4)[did] != old == versions(s, 1, 2)[did]
        assert Storage().read(1, did, old) == b"one"


@pytest.mark.anyio
async def test_44_retry(api, sessions, monkeypatch):
    from app.db.models import Job, Project
    from app.knowledge import publication as pub

    await imported(api, sessions, {"old.md": b"old"})
    original = pub.index_version

    def fail_one(s, vid, parsed):
        if parsed.text == "retry":
            raise RuntimeError()
        original(s, vid, parsed)

    with monkeypatch.context() as m:
        m.setattr(pub, "index_version", fail_one)
        bid = await imported(
            api, sessions, {"a.md": b"one", "b.md": b"two", "c.md": b"retry", "bad.pdf": b"x"}
        )
    path = f"imports/{bid}"
    assert (await api("GET", path, 1)).status_code == 403
    assert (await api("POST", path + "/retry", 1)).status_code == 403
    rows = (await api("GET", path)).json()["items"]
    assert [r["state"] for r in rows] == ["published", "published", "failed", "failed"]
    assert [r["retryable"] for r in rows] == [False, False, True, False]
    assert rows[2]["error"] == "index"
    with sessions() as s:
        assert sorted(s.scalars(select(Job.revision).filter_by(kind="overview"))) == [1, 3]
    retry = await api("POST", path + "/retry")
    assert retry.status_code == 202
    assert (await api("POST", path + "/retry")).status_code == 409
    run_import(sessions, retry.json()["job_id"])
    assert (await api("POST", path + "/retry")).status_code == 409
    with sessions() as s:
        assert s.get(Project, 1).revision == 4
        assert set(s.scalars(select(Document.path))) == {"a.md", "b.md", "c.md", "old.md"}
        assert all(n == 1 for n in s.scalars(select(DocumentVersion.number)))
        assert s.scalar(select(Job).filter_by(kind="overview", revision=4))


@pytest.mark.anyio
async def test_44_concurrent(api, sessions):
    from concurrent.futures import ThreadPoolExecutor

    from app.db.models import Job, Project

    jobs = [
        (await upload(api, {f"{i}a.md": b"a", f"{i}b.md": b"b"})).json()["job_id"] for i in range(2)
    ]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda j: run_import(sessions, j), jobs))
    with sessions() as s:
        assert s.get(Project, 1).revision == 4
        requests = list(s.scalars(select(Job.revision).filter_by(kind="overview")))
        assert 4 in requests and len(requests) <= 2


def test_36_streaming():
    from io import BytesIO

    from app.knowledge.preview import inspect_file

    class Bounded(BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 65536
            return super().read(size)

    data = b"x" * 65535 + "🙂".encode()
    output = BytesIO()
    assert inspect_file("a.md", Bounded(data), len(data), output) == inspect_file(
        "a.md", data, len(data)
    )
    assert output.getvalue() == data
    assert inspect_file("a.md", Bounded(data[:-1]), len(data) - 1)["error"] == "encoding"


@pytest.mark.anyio
async def test_36_reject_static(api, sessions, tmp_path):
    result = await upload(api, {"a.md": b"data"})
    assert result.status_code == 202
    with sessions() as s:
        key = s.scalar(select(ImportItem.stage))
    assert (tmp_path / "stage" / key).read_bytes() == b"data"
    assert (await api("GET", "stage/" + key)).status_code == 404


@pytest.mark.anyio
async def test_40_pilot(api, sessions):
    from pathlib import Path

    folder = Path(__file__).parent / "fixtures" / "pilot"
    files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.md")}
    assert len(files) == 8
    await imported(api, sessions, files)
    with sessions() as s:
        assert set(s.scalars(select(Document.path))) == set(files)
        assert all(i.state == "published" for i in s.scalars(select(ImportItem)))
