"""Run explicitly against an empty test DB. No paid calls in normal test discovery."""

import hashlib
import json
import os
import time
from pathlib import Path

import pytest
import test_phase6 as qa
from app.db.models import Answer, Job, ModelConfiguration
from app.jobs import answers, lifecycle
from app.jobs.failures import Failure
from cryptography.fernet import Fernet

sessions = qa.sessions
api = qa.api
anyio_backend = qa.anyio_backend
runtime = qa.runtime
pytestmark = qa.pytestmark
ROOT = Path(__file__).parent
FIX = ROOT / "fixtures"


async def test_85(api, sessions, runtime, monkeypatch):
    if os.getenv("KH_LIVE_PILOT") != "approved":
        pytest.fail("paid run requires explicit opt-in")
    frozen = json.loads((FIX / "questions.frozen.json").read_text(encoding="utf8"))
    for p, digest in frozen["hashes"].items():
        assert hashlib.sha256(Path(p).read_bytes()).hexdigest() == digest
    ledger = ROOT.parent / ".local/deepseek-costs.json"
    assert ledger.is_file()
    secret = os.environ.pop("DEEPSEEK_API_KEY", "")
    if not secret.strip():
        pytest.fail("credential unavailable")
    monkeypatch.setenv("KH_MODEL_MASTER_KEY", Fernet.generate_key().decode())
    res = await api("POST", qa.test_phase5.MODELS, 4, json=qa.test_phase5.config(secret))
    if res.status_code != 201:
        pytest.fail("could not save test configuration")
    with sessions.begin() as s:
        model = s.get(ModelConfiguration, res.json()["version"])
        assert model.model == frozen["model"] and model.address == frozen["address"]
        # This fixture isolates answer quality from the administrator activation probe.
        model.verified = model.active = True
    pilot = FIX / "pilot"
    manifest = json.loads((FIX / "manifest.json").read_text(encoding="utf8"))
    files = {p: (pilot / p).read_bytes() for p in manifest["files"]}
    assert len(files) == 8 and all(
        hashlib.sha256(data).hexdigest() == manifest["files"][p]["sha256"]
        for p, data in files.items()
    )
    await qa.docs.imported(api, sessions, files)

    async def other(method, path, uid, **kwargs):
        return await api(method, "/api/projects/2/" + path, 5, **kwargs)

    await qa.docs.imported(
        other,
        sessions,
        {name: (FIX / "synthetic/A/v1" / name).read_bytes() for name in ("guide.md", "notes.md")},
    )
    results = []
    target = ROOT / "reports" / "pilot-results.json"
    for i, q in enumerate(frozen["questions"], 1):
        pid, uid = (1, 1) if i <= 13 else (2, 5)
        prefix = f"/api/projects/{pid}/conversations"
        if i not in (4, 8):
            cid = (await api("POST", prefix, uid, json={})).json()["id"]
        begin = time.perf_counter()
        r = await api(
            "POST",
            f"{prefix}/{cid}/questions",
            uid,
            json={"question": q["question"], "request_id": str(i)},
        )
        assert r.status_code == 202
        jid = r.json()["id"]
        with sessions.begin() as s:
            aid = lifecycle.claim(s, jid)
            job = s.get(Job, jid)
            assert job.project_id == pid and job.revision == (8 if pid == 1 else 2)
        try:
            answers.run(job, aid)
        except Failure as e:
            pytest.fail(f"question {i}: {e.code}")
        with sessions() as s:
            result = s.get(Answer, jid)
            assert result is not None, s.get(Job, jid).reason
            content = result.content
        elapsed = round(time.perf_counter() - begin, 3)
        sources = {}
        for row in content:
            for ref in row["refs"]:
                resp = await api("GET", "/api/jobs/references/" + ref, uid)
                assert resp.status_code == 200
                src = resp.json()
                assert src["status"] == "current" and src["version"] == 1
                sources[ref] = {"path": src["path"], "lines": [b["line"] for b in src["blocks"]]}
        results.append(
            {"id": i, "seconds": elapsed, "project": pid, "content": content, "sources": sources}
        )
        target.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        print(i, elapsed, len(sources), flush=True)
    assert len(results) == 15
