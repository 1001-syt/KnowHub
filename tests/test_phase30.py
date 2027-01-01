"""Synthetic checks of the evaluator. These records are never a pilot set."""

import pytest
import team_trial as trial


def cases():
    return [
        {
            "id": f"q{i}",
            "question": f"问题 {i}",
            "context": [],
            "category": category,
            "projects": ["P0", "P1"] if category == "comparison" else [f"P{i % 3}"],
            "confirmed_by": "member",
            "authorization": "local",
            "origin": "team",
            "sources": ["x"],
        }
        for i, category in enumerate(trial.CATEGORIES * 5)
    ]


def test_294():
    rows = cases()
    assert not trial.pending(rows)
    assert trial.pending(rows[:-1])
    rows[0]["origin"] = "interview"
    rows[1]["confirmed_by"] = ""
    rows[2]["question"] = rows[5]["question"]
    assert {"q0", "q1", "q2", "q5"} <= trial.pending(rows)
    assert trial.pending([])


def labelled():
    return [
        dict(
            r,
            required=["fact"],
            acceptable=["x:1"],
            forbidden=["guess"],
            abstain="no evidence",
            revision={pid: 1 for pid in r["projects"]},
            status="active",
            versions=["x:v1"],
            access=["grant", "revoke"],
            annotator="a",
            reviewer="b",
            disputed=False,
        )
        for r in cases()
    ]


def test_295(tmp_path):
    rows = labelled()
    verify = lambda r, ref: ref == "x:1"
    with pytest.raises(ValueError):
        trial.freeze(tmp_path, rows, lambda *a: False)
    rows[0]["reviewer"] = "a"
    with pytest.raises(ValueError):
        trial.freeze(tmp_path, rows, verify)
    rows = labelled()
    first = trial.freeze(tmp_path, rows, verify)
    rows[0]["question"] = "纠正错字"
    with pytest.raises(ValueError):
        trial.freeze(tmp_path, rows, verify)
    second = trial.freeze(tmp_path, rows, verify, "纠正")
    assert first != second and trial.load(tmp_path, first)[0]["question"] == "问题 0"
    (tmp_path / f"{first}.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        trial.load(tmp_path, first)


def test_298():
    q = labelled()[0]

    def slow(r):
        assert "required" not in r
        if not attempts:
            attempts.append(1)
            raise TimeoutError
        return {"text": "reply", "refs": ["x:1"], "build": "secret"}

    attempts = []
    rows = trial.paired([q], {"old": slow, "new": None}, "offline", 1)
    assert (
        rows[0]["attempts"][0]["state"] == "timeout"
        and rows[1]["attempts"][0]["state"] == "unsupported"
    )
    packet, key = trial.blind(rows, "reviewer", {"author"}, lambda ref: ref == "x:1")
    assert len(packet) == len(key) == 2 and "secret" not in str(packet)
    assert not any("version" in p for p in packet)
    with pytest.raises(ValueError):
        trial.blind(rows, "author", {"author"}, lambda ref: True)
    with pytest.raises(PermissionError):
        trial.blind(rows, "reviewer", set(), lambda ref: False)


def test_299():
    yes = {
        "correct": True,
        "supported": True,
        "project": True,
        "version": True,
        "environment": True,
        "time": True,
    }
    q = {
        "required": ["a", "b", "c", "d"],
        "claims": [dict(yes, fact="a"), dict(yes, fact="b"), dict(yes, fact="c", time=False)],
    }
    assert trial.facts([q]) == (2 / 3, 0.5, 0, 0)
    assert trial.facts(
        [dict(q, claims=[]), {"required": [], "claims": [], "appropriate": True}]
    ) == (None, 0, 1, 1)
    assert trial.facts([dict(q, claims=[dict(yes, fact="a")] * 2)])[1] == 0.25


def test_300():
    task = {"answerable": True, "done": True, "followups": 0, "colleague": False}
    rows = [task] * 3 + [
        dict(task, followups=1),
        dict(task, colleague=True),
        dict(task, answerable=False),
    ]
    assert trial.maintenance(rows, [12, 18], 2) == (0.6, 1, 15)
    with pytest.raises(ValueError):
        trial.maintenance(rows, [12], 2)


def test_301():
    rows = [
        {
            "projects": p,
            "state": "done",
            "events": [
                ("submit", 10),
                ("dequeue", 11),
                ("search", 12),
                ("read", 13),
                ("progress", 14),
                ("draft", 15),
                ("verified_visible", 10 + d),
            ],
        }
        for p, delays in [(1, [7, 8, 10, 11]), (3, [15, 20, 25])]
        for d in delays
    ]
    rows.extend(
        [
            {"projects": 1, "state": "timeout", "events": []},
            {"projects": 3, "state": "failed", "events": []},
        ]
    )
    assert trial.waits(rows) == {"single": (9, 11, 1, 0), "cross": (20, 25, 0, 1)}
    assert trial.waits([dict(rows[0], events=rows[0]["events"][:-1])])["single"] == (
        None,
        None,
        0,
        1,
    )


@pytest.mark.parametrize("stage", trial.STAGES)
def test_303(stage):
    trace = dict.fromkeys(trial.STAGES, True)
    trace[stage] = False
    trace["displayed"] = False
    assert trial.diagnose(trace)[0] == stage
    trace.pop("candidate")
    if stage not in ("exists", "indexed"):
        assert trial.diagnose(trace)[0] == "insufficient"


def test_305():
    evidence = {name: "passed" for name in trial.SIGNOFF}
    assert trial.release(evidence, "independent", {"developer"})["decision"] == "ready"
    assert trial.release(evidence, "developer", {"developer"})["decision"] == "hold"
    del evidence["provider_receipt"]
    assert trial.release(evidence, "independent", set())["pending"] == ["provider_receipt"]
    for blocker in ("privacy", "unrelated_reuse", "obsolete_advice"):
        failed = trial.release({**evidence, blocker: "failed"}, "independent", set())
        assert failed["decision"] == "stop" and failed["failed"] == [blocker]


def test_298_scoring():
    packet = [
        {"code": str(i), "mode": mode, "id": "q", "attempts": [{"state": state}]}
        for i, (mode, state) in enumerate(
            [("offline", "timeout"), ("model", "answered"), ("model", "unsupported")]
        )
    ]
    ratings = {str(i): {"required": ["a"], "claims": []} for i in (0, 1)}
    groups = trial.scores(packet, {"0": "old", "1": "old", "2": "new"}, ratings)
    assert groups["offline", "old"]["facts"][1] == 0
    assert groups["model", "new"]["pending"] == ["q"]
    assert groups["model", "old"]["first"] == {"answered": 1}
