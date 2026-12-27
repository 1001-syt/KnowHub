"""Step 94. Inspect fixture text and syntax only. Never import the sample projects."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parent / "fixtures" / "source-projects"
# Independently transcribed reference: function, first and last line (inclusive), return value.
EXPECTED = {
    "harbor/v1": {
        "src/auth/session.py": ("login", 1, 4, "北港通行证"),
        "src/服务/站点.py": ("station", 1, 2, "灯塔三号"),
        "src/legacy.py": ("old_channel", 1, 2, "旧栈桥"),
        "src/clock.py": ("zone", 1, 2, "港区东八"),
    },
    "harbor/v2": {
        "src/auth/session.py": ("login", 1, 5, "南港临时票"),
        "src/调度/站点.py": ("station", 1, 2, "灯塔三号"),
        "src/clock.py": ("zone", 1, 2, "港区东八"),
    },
    "library/v1": {
        "src/auth/session.py": ("login", 1, 4, "阅览室座位号"),
        "src/desk.py": ("desk", 1, 2, "银杏书台"),
    },
}


@pytest.mark.parametrize("version", EXPECTED)
def test_94_sources(version):
    folder = ROOT / version
    files = {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()}
    assert files.keys() == EXPECTED[version].keys()
    for path, file in files.items():
        assert file.suffix == ".py"
        text = file.read_text(encoding="utf-8")
        (fn,) = ast.parse(text).body
        assert isinstance(fn, ast.FunctionDef)
        result = fn.body[-1]
        assert isinstance(result, ast.Return) and isinstance(result.value, ast.Constant)
        assert (fn.name, fn.lineno, fn.end_lineno, result.value.value) == EXPECTED[version][path]
        for other, rows in EXPECTED.items():
            if other.split("/")[0] != version.split("/")[0]:
                for _, _, _, fact in rows.values():
                    assert fact not in text


def test_94_change_set():
    first, second = ROOT / "harbor/v1", ROOT / "harbor/v2"
    for old, new in [("服务/站点.py", "调度/站点.py"), ("clock.py", "clock.py")]:
        assert (first / "src" / old).read_bytes() == (second / "src" / new).read_bytes()
    login = "src/auth/session.py"
    assert "北港通行证" not in (second / login).read_text(encoding="utf-8")
    assert "南港临时票" not in (first / login).read_text(encoding="utf-8")
