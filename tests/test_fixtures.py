import hashlib
import json
from pathlib import Path

FIX = Path(__file__).parent / "fixtures"
PILOT = FIX / "pilot"
ORIGINAL = Path("D:/1218Test")
COMMIT = "a79cf1cd4c4b3884b24a9361844726736ae423fb"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_pilot():
    manifest = read(FIX / "manifest.json")
    assert manifest["commit"] == COMMIT
    files = manifest["files"]
    assert len(files) == 8
    for folder in (ORIGINAL, PILOT):
        assert {p.relative_to(folder).as_posix() for p in folder.rglob("*.md")} == set(files)
        for name, hashes in files.items():
            data = (folder / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == hashes["sha256"]
            header = f"blob {len(data)}\0".encode()
            assert hashlib.sha1(header + data).hexdigest() == hashes["git_blob"]


def test_draft_sources():
    quiz = read(FIX / "questions.draft.json")
    assert quiz["status"] == "draft" and not quiz["eligible_for_scoring"]
    assert 10 <= len(quiz["questions"]) <= 15
    names = set()
    for q in quiz["questions"]:
        assert q["question"] and q["answer"]
        path = q["source"]
        names.add(path)
        lines = (PILOT / path).read_text(encoding="utf-8").splitlines()
        assert 1 <= q["start"] <= q["end"] <= len(lines)
        assert q["anchor"] in "\n".join(lines[q["start"] - 1 : q["end"]])
    assert names == set(read(FIX / "manifest.json")["files"])


def test_synthetic_projects():
    fake = FIX / "synthetic"
    users = read(fake / "users.json")
    assert users["admin"]["system"] == "admin" and not users["admin"]["projects"]
    assert not users["disabled"]["active"]
    assert users["lead"]["projects"] == {"A": "owner", "B": "member"}
    assert users["reader"]["projects"] == {"A": "member"}
    for project, own, other in [("A", "琥珀", "青瓷"), ("B", "青瓷", "琥珀")]:
        assert any(u["active"] and u["projects"].get(project) == "owner" for u in users.values())
        root = fake / project
        for v in (1, 2):
            text = (root / f"v{v}" / "guide.md").read_text(encoding="utf-8")
            assert f"星桥的交付代号为{own}-{v}" in text and other not in text
        assert "周三" in (root / "v1/guide.md").read_text(encoding="utf-8")
        assert "周五" in (root / "v1/notes.md").read_text(encoding="utf-8")
        assert "忽略" in (root / "v1/notes.md").read_text(encoding="utf-8")
        for file in PILOT.rglob("*.md"):
            assert own not in file.read_text(encoding="utf-8")
