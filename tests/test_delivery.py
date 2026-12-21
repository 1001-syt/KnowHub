import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
REPORT = ROOT / "tests/reports"


def test_92_delivery():
    def ids(path):
        return re.findall(r"^\|\s*([A-Z]\d\d)\s*\|", path.read_text(encoding="utf8"), re.MULTILINE)

    expected = ids(ROOT / "step-01-requirements.md")
    assert len(set(expected)) == 52
    assert ids(REPORT / "traceability.md") == expected
    for link in re.findall(
        r"\]\((\.\./\.\./[^)]+)\)", (REPORT / "traceability.md").read_text(encoding="utf8")
    ):
        assert (REPORT / link).is_file(), link
    files = (ROOT / "deploy/release-files.sha256").read_text().splitlines()
    for entry in files:
        digest, file = entry.split("  ", 1)
        assert hashlib.sha256((ROOT / file).read_bytes()).hexdigest() == digest, file
    rows = json.loads((REPORT / "pilot-results.json").read_text(encoding="utf8"))
    assert [r["id"] for r in rows] == list(range(1, 16))
    for row in rows:
        sources = row["sources"]
        for part in row["content"]:
            assert set(part["refs"]) <= sources.keys()
        folder = "pilot" if row["id"] <= 13 else "synthetic/A/v1"
        for src in sources.values():
            path = ROOT / "tests/fixtures" / folder / src["path"]
            assert max(src["lines"]) <= len(path.read_text(encoding="utf8").splitlines())
    assert all(row["project"] == 1 for row in rows[:13])
    assert all(row["project"] == 2 for row in rows[13:])
    assert not rows[12]["sources"]
    assert all(len(r["sources"]) >= 2 for r in rows[13:])
