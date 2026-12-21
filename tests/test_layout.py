from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_layout():
    assert ROOT == Path("D:/KnowHub")
    for name in [
        "web",
        "backend",
        "backend/app/api",
        "backend/app/domain",
        "backend/app/knowledge",
        "backend/app/jobs",
        "backend/app/db",
        "backend/alembic",
        "agent-runtime",
        "contracts",
        "tests",
        "deploy",
    ]:
        path = (ROOT / name).resolve()
        assert path.is_dir() and path.is_relative_to(ROOT)
    for path in ["../memory-bank/plan.md", "../1218Test", "step-01-requirements.md"]:
        assert (ROOT / path).exists()
        assert path in (ROOT / "README.md").read_text(encoding="utf-8")


def test_example():
    for line in (ROOT / ".env.example").read_text().splitlines():
        key, value = line.split("=", 1)
        assert value == {"APP_ENV": "development"}.get(key, "")
