def test_170(tmp_path):
    from self_sample import MANIFEST, export

    sample = tmp_path / "sample"
    export(sample)
    assert {p.relative_to(sample).as_posix() for p in sample.rglob("*") if p.is_file()} == set(
        MANIFEST["files"]
    )
    assert len(MANIFEST["files"]) == 19
    assert not any(
        p.endswith(".md") or p.startswith(("tests/", "memory-bank/")) for p in MANIFEST["files"]
    )


def test_171():
    from self_review import questions
    from self_sample import files

    data = files()
    assert len(questions) == 10
    for question in questions:
        assert question["points"]
        for path, a, b, anchor, point in question["points"]:
            assert anchor in b"".join(data[path].splitlines(True)[a - 1 : b]).decode(), (
                path,
                a,
                anchor,
            )
            assert point


def test_172():
    from self_review import boundaries, passes

    assert len(boundaries) == 7
    assert not passes(False, True, True, True)
    assert not passes(True, True, False, True)
    assert not passes(True, True, True, True, leak=True)
    assert passes(True, True, True, True)
