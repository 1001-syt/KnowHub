"""Manual reference labels are test data. Imported source is never executed."""

from pathlib import Path
from types import SimpleNamespace

from app.knowledge.static_facts import extract
from app.knowledge.technology import classify

SAMPLE = Path(__file__).parent / "fixtures" / "stack-sample"


def test_116_separate_evidence():
    files = {}
    for index, path in enumerate(sorted(p for p in SAMPLE.rglob("*") if p.is_file()), 1):
        name = path.relative_to(SAMPLE).as_posix()
        files[name] = SimpleNamespace(id=index, facts=extract(name, path.read_bytes()))
    original = "src/client.py"
    assert (SAMPLE / original).read_text(encoding="utf-8").splitlines()[1] == "import httpx"
    # One human annotation, passed only by this test. No production source analysis.
    label = {
        "kind": "reference",
        "name": "httpx",
        "path": original,
        "line": 2,
        "version_id": files[original].id,
        "ecosystem": "python",
    }
    result = classify(files, references=[label])
    assert set(result) == {"declarations", "references", "deployments", "issues"}
    assert result["references"] == [label]
    assert classify(files)["references"] == []
    declarations = result["declarations"]
    assert any(r["name"] == "unused-example" and r["line"] == 6 for r in declarations)
    assert any(r["name"] == "ruff" and r["group"] == "dev" for r in declarations)
    assert {r["name"] for r in result["deployments"]} == {"proxy", "api", "db", "/api/"}
    assert [(r["path"], r["line"]) for r in result["issues"]] == [("tools/requirements.txt", 2)]
    for section in result.values():
        for row in section:
            assert row["version_id"] == files[row["path"]].id
            assert not {"reason", "running", "selected_because"} & row.keys()
