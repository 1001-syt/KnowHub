import pytest
from app.knowledge.source_text import SourceText


@pytest.mark.parametrize(
    "data",
    [
        b"",
        "中文\r\n注释\r末行".encode(),
        b"a\n" * 59 + b"if (\ntrue)\n",
        b"z" * 16385 + b"\nend",
        b"a\n" * 53 + b"\n" + b"x\r" * 10,
    ],
)
def test_208_bytes(data):
    from app.knowledge.text_chunks import split

    src = SourceText(data)
    parts = list(split(data))
    assert b"".join(data[p["start"] : p["end"]] for p in parts) == data
    assert [n for p in parts for n in range(p["first"], p["last"] + 1)] == (
        list(range(1, len(src.starts) + 1)) if data else []
    )
    for p in parts:
        block = data[p["start"] : p["end"]]
        assert block == src.lines(p["first"], p["last"]).encode()
        assert p["last"] - p["first"] < 60 and p["oversize"] == (len(block) > 16384)
    if data.startswith(b"z"):
        assert parts[0]["oversize"] and parts[0]["last"] == 1
    if b"\n\n" in data:
        assert parts[0]["last"] == 54


def test_216_inventory():
    from hashlib import sha256
    from pathlib import Path

    from app.knowledge.project_files import TEXT_LANGUAGES, classify
    from language_review import CASES
    from reading_trial import DIGESTS
    from self_sample import MANIFEST

    docs = list((Path(__file__).parent / "fixtures/pilot").rglob("*.md"))
    assert len(docs) == 8
    assert not {classify(p) for p in [*MANIFEST["files"], *DIGESTS]} & TEXT_LANGUAGES
    for path, (data, digest, labels) in CASES.items():
        assert sha256(data).hexdigest() == digest
        assert classify(path) in TEXT_LANGUAGES
        for name, parent, line in labels:
            assert name in SourceText(data).lines(line, line)
            assert parent in data.decode()


def test_217_no_unconfirmed_grammar():
    from app.knowledge.source_parser import LANGUAGES, analyze
    from language_review import CASES

    assert LANGUAGES == {"python", "javascript", "typescript", "tsx", "java"}
    for path, (data, _, _) in CASES.items():
        if path.endswith(".java"):
            continue
        result = analyze(path, path.split(".")[-1], data)
        assert result["status"] == "unsupported" and not result["symbols"]


def test_216_java_manual():
    from language_review import CASES

    data, _, labels = CASES["Scope.java"]
    assert labels == [
        ("North", "", 1),
        ("book", "North", 2),
        ("South", "", 5),
        ("book", "South", 6),
    ]
    source = SourceText(data)
    assert "fake" in source.lines(4, 4) and "broken" in source.lines(7, 7)
    assert "book" in source.lines(2, 2) and "book" in source.lines(6, 6)


def test_217_java():
    from app.knowledge.source_parser import analyze
    from language_review import CASES

    data, _, labels = CASES["Scope.java"]
    result = analyze("Scope.java", "java", data)
    symbols = result["symbols"]
    assert result["status"] == "partial" and result["errors"][0]["first"] == 7
    assert [
        (s["name"], symbols[s["parent"]]["name"] if s["parent"] else "", s["first"])
        for s in symbols[1:]
    ] == labels
    assert [s["last"] for s in symbols[1:]] == [3, 2, 8, 6]
    assert not result["bindings"] and not result["imports"] and not result["uses"]
    raw = b"interface A {void f();}\nrecord B(int n) { B{} void f(){ g(); } }\nenum C { ITEM }"
    more = analyze("Also.java", "java", raw)
    assert [s["name"] for s in more["symbols"][1:]] == ["A", "f", "B", "B", "f", "C"]
