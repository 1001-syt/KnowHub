import hashlib
import json
import subprocess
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
    # The approved V1 run is a historical baseline. Verify its original code
    # and the current release independently. phase9_live still compares the
    # *running* files to the original hashes before allowing any paid call.
    baseline = "c97e7c28c5bd71c4020e04d03088959b569c5d39"
    release = {
        path: digest
        for digest, path in (
            line.split("  ", 1)
            for line in (root / "deploy/release-files.sha256").read_text().splitlines()
        )
    }
    for path, digest in frozen["hashes"].items():
        current = (root / path).read_bytes()
        if path.startswith("tests/fixtures/"):
            assert hashlib.sha256(current).hexdigest() == digest
        else:
            original = subprocess.check_output(
                ["git", "cat-file", "blob", f"{baseline}:{path}"], cwd=root
            )
            assert hashlib.sha256(original).hexdigest() == digest
            assert hashlib.sha256(current).hexdigest() == release[path]
