"""Verify the frozen pilot against the actual prompt budget, including follow-ups."""

import json
from pathlib import Path

import test_phase6 as qa
from app.db.models import Job
from app.jobs import lifecycle
from app.knowledge.prompt import prepare

sessions = qa.sessions
api = qa.api
anyio_backend = qa.anyio_backend
pytestmark = qa.pytestmark


async def test_85_context(api, sessions):
    root = Path(__file__).parent / "fixtures"
    pilot = root / "pilot"
    questions = json.loads((root / "questions.frozen.json").read_text(encoding="utf8"))["questions"]
    await qa.docs.imported(
        api,
        sessions,
        {p.relative_to(pilot).as_posix(): p.read_bytes() for p in pilot.rglob("*.md")},
    )
    ranks = []
    with sessions.begin() as s:
        ctx = qa.start(s)
        job = s.get(Job, ctx["run_id"])
        for i, q in enumerate(questions[:12], 1):
            previous = [(8, questions[i - 2]["question"])] if i in (4, 8) else []
            data = prepare(s, job, q["question"], previous, lambda rows: rows)
            ranks.append(
                next(
                    (
                        k
                        for k, r in enumerate(data["evidence"], 1)
                        if q["source"] == r["path"] and q["anchor"] in r["body"]
                    ),
                    None,
                )
            )
        lifecycle.cancel(s, job.id, "requested")
    print("Frozen context ranks", ranks)
    assert all(ranks)

    async def other(method, path, uid, **kwargs):
        return await api(method, "/api/projects/2/" + path, 5, **kwargs)

    await qa.docs.imported(
        other,
        sessions,
        {name: (root / "synthetic/A/v1" / name).read_bytes() for name in ("guide.md", "notes.md")},
    )
    with sessions.begin() as s:
        jid = lifecycle.submit(s, 2, 5, "overview", "boundary")
        for q in questions[13:]:
            data = prepare(s, s.get(Job, jid), q["question"], [], lambda rows: rows)
            assert {r["path"] for r in data["evidence"]} == {"guide.md", "notes.md"}
