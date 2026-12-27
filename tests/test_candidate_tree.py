from types import SimpleNamespace

from app.knowledge.candidate_tree import tree


def test_112_tree():
    versions = {
        "src/调度/a.py": ("python", 8),
        "app.tsx": ("tsx", 7),
        "src/a.py": ("python", 4),
        "src/调度/b.js": ("javascript", 9),
        "src/config.ts": ("typescript", 1),
        "README": ("document", 2),
        "package.json": ("dependency", 5),
        "compose.yml": ("deployment", 6),
    }
    files = {p: SimpleNamespace(category=c, id=i) for p, (c, i) in versions.items()}
    data = tree(files, {"src/调度/a.py": "old.py"})
    directories = [i for i in data["entries"] if i["type"] == "directory"]
    assert directories == [
        {"type": "directory", "path": "src"},
        {"type": "directory", "path": "src/调度"},
    ]
    rows = [i for i in data["entries"] if i["type"] == "file"]
    assert len(rows) == len(versions)
    assert {r["path"]: (r["category"], r["version_id"]) for r in rows} == versions
    assert [r["moved_from"] for r in rows if r["moved_from"]] == ["old.py"]
    assert data["languages"] == {"python": 2, "javascript": 1, "typescript": 1, "tsx": 1}
    assert data["categories"] == {"source": 5, "document": 1, "dependency": 1, "deployment": 1}
