"""Only the supplied text is inspected. Never import a project or follow its references."""

import pytest
from app.knowledge.python_dependencies import extract


def row(name, version, group, line, kind="declared"):
    return {"kind": kind, "name": name, "version": version, "group": group, "line": line}


def issue(line, code="invalid_manifest"):
    return {"kind": "issue", "line": line, "code": code}


def test_113_project():
    text = """[project]
description = '''"web>=1,<3"
# decoy'''
dependencies = [
  "web>=1,<3", "util[cli]", # 'web>=1,<3'
  'web>=1,<3',
]
[project.optional-dependencies]
"docs" = ["sphinx~=7.3"]
[dependency-groups]
dev = [
    "pytest==9.2.0", "web>=1,<3",
]
"""
    assert extract("src/pyproject.toml", text) == [
        row("web", ">=1,<3", "runtime", 5),
        row("util", "", "runtime", 5),
        row("web", ">=1,<3", "runtime", 6),
        row("sphinx", "~=7.3", "docs", 9),
        row("pytest", "==9.2.0", "dev", 12),
        row("web", ">=1,<3", "dev", 12),
    ]


@pytest.mark.parametrize("file", ["uv.lock", "poetry.lock"])
def test_113_locked(file):
    text = """version = 1
[[package]]
name = "web"
version = "2.1.5"
dependencies = [{ name = "next" }]

[[package]]
name = 'next'
version = '1.2.3'
groups = ["dev"]
"""
    assert extract(file, text) == [
        row("web", "2.1.5", "unknown", 3, "locked"),
        row("next", "1.2.3", "dev", 8, "locked"),
    ]


def test_113_requirements():
    text = (
        "# untouched\n"
        "web[api] >=1, <3 ; python_version > '3.10'  # optional marker\n"
        "cache==2.5 \\\n    --hash=sha256:abc\n"
        "invalid <>\n"
        "simple\n"
    )
    assert extract("app/requirements.txt", text) == [
        row("web", ">=1,<3", "runtime", 2),
        row("cache", "==2.5", "runtime", 3),
        issue(5),
        row("simple", "", "runtime", 6),
    ]


def test_113_errors_and_non_execution(tmp_path):
    target = tmp_path / "unexpected"
    payload = f"open({target.as_posix()!r}, 'w')"
    assert extract("setup.py", payload) == [issue(1, "unsupported_manifest")]
    assert extract("requirements.txt", f"# comment\n{payload}") == [issue(2)]
    assert not target.exists()
    assert extract("pyproject.toml", "[project]\ndependencies = [oops]\n") == [issue(2)]
    assert extract("pyproject.toml", "[project]\ndependencies = [\n'one <>'\n]") == [issue(3)]
    assert extract("uv.lock", "[[package]]\nname='no-version'\n") == [issue(2)]
    assert extract("poetry.lock", "[[package]]\nname='x'\nversion='https://secret'\n") == [issue(3)]
    unsafe = "lib @ https://user:secret@internal/private"
    assert extract("requirements.txt", unsafe + "\n-r /private/file") == [
        issue(1, "unsupported_manifest"),
        issue(2, "unsupported_manifest"),
    ]
