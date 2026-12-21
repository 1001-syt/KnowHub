import hashlib
import json
from pathlib import Path


def test_85_freeze():
    root = Path(__file__).parents[1]
    fixtures = root / "tests/fixtures"
    frozen = json.loads((fixtures / "questions.frozen.json").read_text(encoding="utf8"))
    draft = json.loads((fixtures / "questions.draft.json").read_text(encoding="utf8"))
    assert frozen["status"] == "approved"
    assert frozen["model"] == "deepseek-flash"
    assert frozen["address"] == "https://api.deepseek.com"
    assert frozen["questions"][:12] == draft["questions"]
    assert [row["boundary"] for row in frozen["questions"][12:]] == ["missing", "conflict", "time"]
    for path, digest in frozen["hashes"].items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest
