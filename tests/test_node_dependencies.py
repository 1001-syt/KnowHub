import json
from types import SimpleNamespace

from app.knowledge.static_facts import evidence, extract


def test_114_workspaces(tmp_path):
    target = tmp_path / "script-ran"
    files = {}
    for index, name, version in [(1, "ui", "^18.3.0"), (2, "admin", "~19.0.1")]:
        path = f"apps/{name}/package.json"
        data = json.dumps(
            {
                "name": "@demo/" + name,
                "metadata": {"react": "decoy"},
                "dependencies": {"react": version},
                "devDependencies": {"@types/react": "19.0.0"},
                "scripts": {"start": f'echo private > "{target}"', "test": "never_show"},
            },
            indent=2,
        ).encode()
        files[path] = SimpleNamespace(id=index, facts=extract(path, data))
    rows = evidence(files)
    for i, name, version in [(1, "ui", "^18.3.0"), (2, "admin", "~19.0.1")]:
        found = [f for f in rows if f["path"] == f"apps/{name}/package.json"]
        assert [
            (f["name"], f["kind"], f.get("version"), f.get("group"), f["line"]) for f in found
        ] == [
            ("react", "declared", version, "runtime", 7),
            ("@types/react", "declared", "19.0.0", "dev", 10),
            ("start", "entry", None, None, 13),
        ]
        assert all(
            f["package"] == "@demo/" + name and f["version_id"] == i and f["ecosystem"] == "node"
            for f in found
        )
    assert "private" not in str(rows) and "never_show" not in str(rows)
    assert not target.exists()


def test_114_json_boundaries():
    docs = extract(
        "package.json", b'{"dependencies":{"a":"1","b":"2"}, "scripts":{"dev":"anything"}}'
    )
    assert [(r["name"], r["line"]) for r in docs] == [("a", 1), ("b", 1), ("dev", 1)]
    for text in (
        b'{\n "name": }',
        b'{\n "dependencies": {"a":"1","a":"2"}}',
        b'{\n "dependencies": {"a":"file:../private"}}',
        b'{\n "scripts": []}',
    ):
        items = extract("package.json", text)
        assert any(r["kind"] == "issue" and r["line"] == 2 for r in items)
        assert "private" not in str(items)
