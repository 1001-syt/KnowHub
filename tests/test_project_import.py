"""Private staging integration tests on a fresh MySQL database."""

import hashlib
import json
from pathlib import Path

import pytest
import test_phase4 as docs
from test_sources import create

api = docs.api
sessions = docs.sessions
anyio_backend = docs.anyio_backend
pytestmark = [docs.pytestmark, pytest.mark.anyio]
HARBOR = Path(__file__).parent / "fixtures" / "source-projects" / "harbor"


def sample(version):
    root = HARBOR / version
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.py")}


def url(sid):
    return f"sources/{sid}/stages"


async def upload(api, sid, files, uid=2, **fields):
    return await api(
        "POST",
        url(sid),
        uid,
        data={"paths": json.dumps(list(files)), **fields},
        files=[("files", ("file", data)) for data in files.values()],
    )


async def test_103_private(api, sessions, tmp_path):
    from app.db.models import Membership, Project

    sid = await create(api)
    other = await create(api, "other")
    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    files = sample("v1")
    for uid in (1, 4, 5):
        assert (await upload(api, sid, files, uid)).status_code == 403
    r = await upload(api, sid, files)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["state"] == "preview"
    expected = {
        path: (len(content), hashlib.sha256(content).hexdigest()) for path, content in files.items()
    }
    assert {row["path"]: (row["size"], row["digest"]) for row in data["items"]} == expected
    assert sorted(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()) == sorted(
        files.values()
    )
    path = url(sid) + "/" + data["id"]
    assert (await api("GET", path)).json() == data
    assert (await api("GET", path, 3)).status_code == 404
    assert (await api("GET", path, 5)).status_code == 403
    assert (await api("GET", url(other) + "/" + data["id"])).status_code == 404
    assert (await api("GET", "/api/projects/2/" + path, 5)).status_code == 404
    assert (await api("GET", "documents")).json() == []
    with sessions() as s:
        assert s.get(Project, 1).revision == 0


async def test_103_bypass_and_interruption(api, tmp_path):
    sid = await create(api)
    for names in [["../x.py"], ["a/b.py", r"a\b.py"], ["e\u0301.py", "é.py"]]:
        assert (await upload(api, sid, dict.fromkeys(names, b"bad"))).status_code == 422
    r = await upload(api, sid, {"a.py": b"ok", "b.py": b"x" * 2097153})
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_size"
    broken = await api(
        "POST", url(sid), data={"paths": '["a.py","b.py"]'}, files={"files": ("a.py", b"ok")}
    )
    assert broken.status_code == 422
    assert not any(p.is_file() for p in tmp_path.rglob("*"))
    r = await upload(
        api,
        sid,
        {
            "a/.env": b"hidden",
            "a/node_modules/b.js": b"no",
            "id_rsa": b"x",
            "binary.py": b"\x00",
            "ok.py": b"good",
        },
    )
    assert r.status_code == 201
    assert [i["reason"] for i in r.json()["items"]] == [
        "private",
        "ignored",
        "private",
        "unsupported",
        None,
    ]
    assert [p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()] == [b"good"]
    assert (await api("GET", "documents")).json() == []


async def test_104_same_manifest(api, tmp_path):
    from test_project_files import archive_data

    files = sample("v1")
    sid = await create(api)
    zid = await create(api, "archive", "zip")
    expected = (await upload(api, sid, files)).json()["items"]
    for root in ("", "harbor"):
        archive = archive_data([((root + "/" if root else "") + k, v) for k, v in files.items()])
        res = await api(
            "POST", url(zid), data={"root": root}, files={"archive": ("project.zip", archive)}
        )
        assert res.status_code == 201, res.text
        assert res.json()["items"] == expected
    before = set(tmp_path.rglob("*"))
    for archive in (b"broken", archive_data([("a.py", b"x"), ("../b.py", b"y")])):
        res = await api("POST", url(zid), files={"archive": ("bad.zip", archive)})
        assert res.status_code == 422 and res.json()["error"]["code"] == "zip_error"
        assert set(tmp_path.rglob("*")) == before
    assert (await upload(api, zid, files)).status_code == 422
    assert (await api("GET", "documents")).json() == []


async def test_105_quarantine(api, tmp_path, sessions):
    from app.db.models import Audit, Job, SourceStage
    from sqlalchemy import select
    from test_project_files import archive_data

    marker = "KH-FAKE-105-ONLY"
    for kind in ("directory", "zip"):
        sid = await create(api, kind, kind)
        files = {
            "ok.py": b"print(1)",
            "config.py": f'x=1\npassword = "{marker}"'.encode(),
            "compose.yml": f"url: mysql://user:{marker}@db/test".encode(),
        }
        if kind == "zip":
            r = await api(
                "POST", url(sid), files={"archive": ("bundle.zip", archive_data(files.items()))}
            )
        else:
            r = await upload(api, sid, files)
        assert r.status_code == 201 and marker not in r.text
        rows = r.json()["items"]
        assert rows[0]["digest"] and not rows[0]["reason"]
        assert [(row["reason"], row["line"], row["digest"]) for row in rows[1:]] == [
            ("password", 2, None),
            ("credential", 1, None),
        ]
        with sessions() as s:
            assert marker not in str(s.execute(select(Audit.__table__)).all())
            assert marker not in str(s.execute(select(SourceStage.__table__)).all())
            assert not s.scalar(select(Job))
        assert all(p.read_bytes() == b"print(1)" for p in tmp_path.rglob("*") if p.is_file())


def baseline(sessions, sid, files=None, ref="v1"):
    from app.db.models import Source

    with sessions.begin() as s:
        s.get(Source, sid).comparison = {
            "ref": ref,
            "files": {
                name: hashlib.sha256(data).hexdigest()
                for name, data in (sample("v1") if files is None else files).items()
            },
        }


async def test_106_compare(api, sessions):
    await docs.imported(api, sessions, {"manual.md": b"doc"})
    sid = await create(api)
    other = await create(api, "another")
    baseline(sessions, other, {"foreign.py": b"x"})
    baseline(sessions, sid)
    result = (await upload(api, sid, sample("v2"))).json()
    assert result["complete"] and len(result["token"]) == 64
    assert {r["path"]: r["change"] for r in result["items"]} == {
        "src/调度/站点.py": "new",
        "src/auth/session.py": "modified",
        "src/clock.py": "unchanged",
    }
    assert result["missing"] == ["src/legacy.py", "src/服务/站点.py"]
    files = {"src/auth/session.py": b"password='fake106'", "a.py": b"x"}
    res = (await upload(api, sid, files, failed=json.dumps(["src/clock.py"]))).json()
    assert not res["complete"] and res["missing"] == result["missing"]
    assert [(i["change"], i["retained"]) for i in res["items"]] == [
        ("excluded", True),
        ("new", False),
        ("failed", True),
    ]
    assert (await api("GET", "documents")).json()[0]["path"] == "manual.md"
    assert (await api("GET", url(sid) + "/" + result["id"])).json() == result


def confirmation(sid, stage):
    return url(sid) + "/" + stage["id"] + "/confirm", {
        "token": stage["token"],
        "confirmed": True,
        "decisions": {p: "keep" for p in stage["missing"]},
    }


async def test_107_conflict(api, sessions):
    from app.db.models import Membership, Project, Source, SourceStage
    from app.knowledge.staging import Staging

    sid = await create(api)
    baseline(sessions, sid)
    files = sample("v2")
    for case, status in (("tamper", 409), ("republish", 409), ("disabled", 404), ("revoked", 403)):
        stage = (await upload(api, sid, files)).json()
        path, body = confirmation(sid, stage)
        with sessions.begin() as s:
            if case == "tamper":
                first = s.get(SourceStage, stage["id"]).items[0]
                Staging().staged(first["key"]).write_bytes(b"X" * first["size"])
            if case == "disabled":
                s.get(Source, sid).enabled = False
            if case == "revoked":
                s.get(Membership, (1, 2)).role = "member"
        if case == "republish":
            baseline(sessions, sid, ref="another-published-ref")
        with sessions() as s:
            current = s.get(Source, sid).comparison
        assert (await api("POST", path, json=body)).status_code == status, case
        with sessions.begin() as s:
            assert s.get(Source, sid).comparison == current
            assert s.get(SourceStage, stage["id"]).state == "preview"
            assert s.get(Project, 1).revision == 0
            s.get(Source, sid).enabled = True
            s.get(Membership, (1, 2)).role = "owner"


async def test_107_once(api, sessions):
    import asyncio

    from app.db.models import Job, Membership, Outbox, SourceRequest

    sid = await create(api)
    baseline(sessions, sid)
    stage = (await upload(api, sid, sample("v2"))).json()
    path, body = confirmation(sid, stage)
    body["decisions"]["src/legacy.py"] = "remove"
    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    for uid, status in [(3, 404), (1, 403), (5, 403)]:
        assert (await api("POST", path, uid, json=body)).status_code == status
    for patch in (
        {"decisions": {}},
        {"confirmed": False},
        {"token": "0" * 64},
        {"decisions": {**body["decisions"], "other.py": "remove"}},
    ):
        assert (await api("POST", path, json={**body, **patch})).status_code in (409, 422)
    results = await asyncio.gather(*(api("POST", path, json=body) for _ in range(2)))
    assert [r.status_code for r in results] == [202, 202]
    assert results[0].json() == results[1].json()
    with sessions() as s:
        task = s.query(SourceRequest).one()
        assert results[0].json() == {"task_id": task.id, "state": "pending"}
        assert task.decisions == body["decisions"] and task.stage_id == stage["id"]
        job = s.query(Job).one()
        assert (job.id, job.kind, job.state) == (task.id, "source", "queued")
        assert s.query(Outbox).one().job_id == task.id
    body["decisions"]["src/legacy.py"] = "keep"
    assert (await api("POST", path, json=body)).status_code == 409


async def test_107_incomplete(api):
    sid = await create(api)
    for files, failed in [({"main.py": b"x"}, ["failed.py"]), ({"a.py": b"password='fake'"}, [])]:
        stage = (await upload(api, sid, files, failed=json.dumps(failed))).json()
        path, body = confirmation(sid, stage)
        assert (await api("POST", path, json=body)).status_code == 409


async def test_108_cancel(api, sessions, tmp_path):
    from app.db.models import Membership

    sid = await create(api)
    data = (await upload(api, sid, {"a.py": b"one"})).json()
    target = url(sid) + "/" + data["id"]
    with sessions.begin() as s:
        s.get(Membership, (1, 3)).role = "owner"
    assert (await api("DELETE", target, 3)).status_code == 404
    assert (await api("GET", target)).status_code == 200
    assert (await api("DELETE", target)).status_code == 204
    assert (await api("GET", target)).status_code == 410
    path, body = confirmation(sid, data)
    assert (await api("POST", path, json=body)).status_code == 410
    assert not any(p.is_file() for p in tmp_path.rglob("*"))


async def test_108_collect(api, sessions):
    from datetime import datetime

    from app.db.models import SourceRequest, SourceStage
    from app.jobs.stage_cleanup import collect
    from app.knowledge.staging import Staging
    from app.knowledge.storage import Storage

    sid = await create(api)
    store = Staging()
    keys = {}
    for case in ("fresh", "expired", "pending", "running", "succeeded", "failed", "linked"):
        data = (await upload(api, sid, {"a.py": case.encode()})).json()
        if case in ("pending", "running", "succeeded", "failed"):
            target, body = confirmation(sid, data)
            task = (await api("POST", target, json=body)).json()["task_id"]
            assert (await api("DELETE", url(sid) + "/" + data["id"])).status_code == 409
            with sessions.begin() as s:
                s.get(SourceRequest, task).state = case
        with sessions.begin() as s:
            row = s.get(SourceStage, data["id"])
            if case in ("expired", "pending", "running", "linked"):
                row.expires_at = datetime(2000, 1, 1)
            keys[case] = row.items[0]["key"]
        if case == "expired":
            assert (await api("GET", url(sid) + "/" + data["id"])).status_code == 410
        if case == "linked":
            store.publish(keys[case], 1, 1, 1)
    history = hashlib.sha256(Storage().read(1, 1, 1)).digest()
    manual = Storage()
    separate = manual.key()
    with manual.writer(separate) as f:
        f.write(b"markdown")
    for expected in (3, 0):
        with sessions.begin() as s:
            assert collect(s) == expected
        for case, key in keys.items():
            assert store.staged(key).exists() == (case in ("fresh", "pending", "running", "linked"))
        assert hashlib.sha256(Storage().read(1, 1, 1)).digest() == history
        assert manual.staged(separate).read_bytes() == b"markdown"
