import pytest
from self_sample import files


@pytest.fixture(scope="module")
def sample():
    return files()


def test_182_baseline(sample):
    from reading_study import baseline

    assert baseline(sample) == (17, 16, 4)
    with pytest.raises(ValueError, match="digest"):
        baseline({**sample, "pyproject.toml": b"other"})


def test_183_ranges():
    from reading_study import coverage

    key = ("source", "snapshot", "version")
    target = (key, 2, 9)
    assert coverage(target, [target]) == (True, True)
    assert coverage(target, [(key, 6, 10), (key, 1, 5)]) == (False, True)
    assert coverage(target, [(key, 2, 4), (key, 6, 9)]) == (False, False)
    for i in range(3):
        other = (*key[:i], "different", *key[i + 1 :])
        assert coverage(target, [(key, 2, 5), (other, 6, 9)]) == (False, False)


def test_184_windows(sample):
    from reading_study import simulate

    result = [simulate(sample, *w) for w in [(12, 12), (60, 12), (60, 24), (60, 60)]]
    print(result)
    assert [r[0] for r in result] == [4, 15, 16, 16]
    assert result[2][2] < result[3][2]


def test_185_trial():
    from collections import Counter

    from reading_trial import project, prompts
    from self_review import questions
    from trial_key import expected

    data = project()
    assert set(data) == {"depot.py", "dispatch.py", "requirements.txt", "ui/package.json"}
    assert len(prompts) == len(expected) == 10
    assert set(Counter(kind for kind, _ in prompts).values()) == {2}
    assert not {q for _, q in prompts}.intersection(q["question"] for q in questions)
    for points in expected:
        for p, a, b, anchor, fact in points:
            assert anchor in b"".join(data[p].splitlines(True)[a - 1 : b]).decode()
            assert fact


def test_186_trace(caplog):
    from reading_study import trace

    target = (("s", "r", "v"), 10, 30)
    head = (target[0], 10, 20)
    tail = (target[0], 21, 30)
    assert trace(target, [], [], [], [], [])["gap"] == "top5"
    assert trace(target, [target], [head], [], [head], [])["gap"] == "read"
    result = trace(target, [target], [head], [tail], [head, tail], [])
    assert result["gap"] == "citation" and result["more"] == [tail]
    assert not caplog.records


def test_187_short(sample):
    from app.knowledge.reading import short_definition
    from app.knowledge.source_text import SourceText

    auth = SourceText(sample["backend/app/api/auth.py"])
    assert short_definition(auth, 47, 67)
    assert all(k in auth.lines(47, 67) for k in ["verify_and_update", "is_active"])
    assert short_definition(SourceText(b"x\n" * 60), 1, 60)
    assert not short_definition(SourceText(b"x\n" * 61), 1, 61)
    assert not short_definition(SourceText(b"x" * 16385), 1, 1)


def test_188_long():
    from app.knowledge.reading import relevant_window
    from app.knowledge.source_text import SourceText

    lines = ["    pass"] * 204
    for n, key in [(2, "alpha"), (100, "beta"), (202, "omega")]:
        lines[n - 1] = f"    return {key}"
    source = SourceText("\n".join(lines).encode())
    for n, q in [(2, "alpha"), (100, "beta"), (202, "omega"), (2, "missing")]:
        a, b = relevant_window(source, 2, 202, 60, q)
        assert 2 <= a <= n <= b <= 202 and b - a < 60


def test_189_strategy():
    from app.knowledge.reading import window
    from app.knowledge.source_text import SourceText

    source = SourceText("中文\n".encode() * 100)
    hits = [
        {"first": 1, "last": b, "kind": "definition", "version_id": i}
        for i, b in enumerate([65, 4, 17, 24, 45])
    ]
    for mode, ends in [("candidate", [60, 4, 17, 24, 24]), ("legacy", [12, 4, 12, 12, 12])]:
        windows = [window(source, h, i, "none", mode) for i, h in enumerate(hits)]
        assert windows == [(1, b) for b in ends]
        assert sum(len(source.lines(a, b).encode()) for a, b in windows) == sum(ends) * 7
        assert [h["version_id"] for h in hits] == list(range(5))


def test_190_overlap():
    from app.knowledge.reading import missing

    key = (1, "r", 2)
    seen = {(*key, 10, 30): "E1"}
    assert missing(key, 20, 40, seen) == [(31, 40)]
    seen[(*key, 31, 40)] = "E2"
    assert missing(key, 10, 30, seen) == []
    assert missing(key, 5, 45, seen) == [(5, 9), (41, 45)]
    assert missing((2, "r", 2), 10, 30, seen) == [(10, 30)]


def test_191_fit():
    from app.knowledge.reading import fit
    from app.knowledge.source_text import SourceText

    source = SourceText(("行😀\n" * 70).encode())
    assert fit(source, 1, 70, lambda a, b, t: True) == 60
    assert fit(source, 1, 60, lambda a, b, t: len(t.encode()) + 100 <= 125) == 3
    assert fit(SourceText(b"x" * 16385), 1, 1, lambda *args: True) is None
    assert fit(source, 1, 60, lambda *args: False) is None


def test_193_conditions():
    from app.knowledge.reading import unresolved

    assert unresolved("查停用判断", ["def login():"])
    assert not unresolved("查停用判断", ["if not user.is_active: raise HTTPException(401)"])
    assert unresolved("校验密码与停用", ["if not user.is_active: raise HTTPException(401)"])


def test_194_parts():
    from app.knowledge.reading import parts

    assert parts("create_app 如何注册路由，Worker 如何分配任务？") == [
        "create_app 如何注册路由",
        "Worker 如何分配任务",
    ]
    assert parts("authorize 和 visible 怎样隔离？") == ["authorize", "visible 怎样隔离"]
    assert parts("登录怎样校验？") == []


def test_195_claims(sample):
    from app.knowledge.reading import supports
    from app.knowledge.source_text import SourceText
    from self_sample import MANIFEST

    source = SourceText(sample["backend/app/api/auth.py"])
    right = "校验密码，拒绝停用用户登录"
    body = source.lines(58, 63)
    assert not supports("停用用户仍可登录", [body])
    assert not supports(right, [body], expected=MANIFEST["commit"], actual="different")
    assert not supports(right, [source.lines(47, 48)])
    assert not supports("login 发送邮件", [body])
    assert supports(right, [body], expected=MANIFEST["commit"], actual=MANIFEST["commit"])


def test_196_backend(sample):
    from app.knowledge.manifest_index import declarations
    from app.knowledge.static_facts import extract

    p = "pyproject.toml"
    rows = list(declarations(extract(p, sample[p])))
    fast = next(r for r in rows if r["name"] == "fastapi")
    assert fast["region"]["first"] <= 9 and fast["region"]["last"] >= 12
    assert ">=0.168.3" in fast["body"]
    assert not list(declarations(extract(p, b"[project]")))


def test_197_front(sample):
    from app.knowledge.manifest_index import declarations
    from app.knowledge.static_facts import extract

    p = "web/package.json"
    rows = list(declarations(extract(p, sample[p])))
    assert any(r["name"] == "next" and r["region"] == {"first": 13, "last": 16} for r in rows)
    assert any(r["name"] == "react" and r["owner"] == "runtime" for r in rows)
    assert any(r["owner"] == "dev" for r in rows)


def test_198_whitelist():
    from app.knowledge.compose_services import public_lines

    raw = b"services:\n  api:\n    image: public:v1\n    depends_on: [db]\n    environment:\n      PASSWORD: example\n  db:\n    image: redis:7 # private\n"
    assert public_lines(raw) == {2: "api", 3: "public:v1", 4: "db", 7: "db"}
    assert not public_lines("services:\n  api:\u2028    image: bad".encode())
    assert not public_lines(b"services:\n  api: {image: x, environment: {PIN: fake}}")


def test_199_classes():
    from app.knowledge.stack_answer import classify

    assert classify("dependency", "fastapi>=0.1", "fastapi") == "依赖声明"
    assert classify("chunk", "from fastapi import FastAPI", "fastapi") == "源码导入"
    assert classify("document", "生产环境已发布 fastapi 0.117", "fastapi") == "运行记录"
    for line in [
        "计划生产环境发布 fastapi",
        "已发布 fastapi",
        "生产环境未发布 fastapi",
        "生产环境已发布 other",
    ]:
        assert not classify("document", line, "fastapi")


def test_200_alias():
    from app.knowledge.source_search import VOCAB_VERSION, terms

    assert VOCAB_VERSION == "zh-tech-v1"
    assert "pyproject" in terms("框架") and "package" in terms("技术栈")
    for q in ["格式", "文件类型"]:
        assert {"parse", "receive_files"} <= set(terms(q))


def test_201_decision():
    from reading_study import decide

    assert not decide({1}, {1, 2}, True, signed=False)
    assert not decide({1}, {1}, True, signed=True)
    assert not decide({1}, {2, 3}, True, signed=True)
    assert not decide({1}, {1, 2}, False, signed=True)
    assert decide({1}, {1, 2}, True, signed=True)


def test_201_report_replay(sample):
    """Recompute both denominators and every changed point from the sanitized traces."""
    import json
    from pathlib import Path

    from reading_study import coverage, decide
    from reading_trial import project
    from self_review import questions
    from trial_key import expected

    reports = Path(__file__).parent / "reports"
    for name, data, rubric in [
        ("tuning", sample, [q["points"] for q in questions]),
        ("depot", project(), expected),
    ]:
        outcomes = {"legacy": set(), "candidate": set()}
        cases = json.loads((reports / (name + ".json")).read_text())
        assert len(cases) == 10
        for i, (case, targets) in enumerate(zip(cases, rubric, strict=True), 1):
            assert case["legacy"]["top5"] == case["candidate"]["top5"]
            for strategy, row in case.items():
                assert row["calls"] <= 4 and row["wire"] <= 32768
                assert row["initial"] + row["more"] == row["sent"]
                assert row["refs"] == len(row["cited"])
                assert all(r in row["sent"] for r in row["cited"])
                actual = 0
                for file_id, a, b in row["sent"]:
                    raw = data[sorted(data)[file_id - 1]].splitlines(True)
                    assert 1 <= a <= b <= len(raw) and b - a < 60
                    size = len(b"".join(raw[a - 1 : b]))
                    assert size <= 16384
                    actual += size
                assert actual == row["bytes"]
                for j, ((path, a, b, *_), point) in enumerate(
                    zip(targets, row["points"], strict=True), 1
                ):
                    target = (sorted(data).index(path) + 1, a, b)
                    assert coverage(target, row["initial"])[0] == point["first"]
                    assert coverage(target, row["sent"]) == (point["single"], point["merged"])
                    assert coverage(target, row["cited"])[1]
                    if coverage(target, row["cited"])[0]:
                        outcomes[strategy].add((i, j))
        old, new = outcomes["legacy"], outcomes["candidate"]
        if name == "tuning":
            assert new - old == {(2, 1), (4, 2), (5, 1), (8, 1)}
            assert old - new == {(9, 1)}
        else:
            assert old == new and len(new) == 10
        assert not decide(old, new, True, signed=False)
