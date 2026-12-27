"""Offline project intake, without executing any selected files."""


def test_99_mixed():
    from app.knowledge.project_files import classify

    cases = {
        "a.py": "python",
        "src/a.JS": "javascript",
        "a.ts": "typescript",
        "a.tsx": "tsx",
        "README": "document",
        "guide.md": "document",
        "package.json": "dependency",
        "requirements.txt": "dependency",
        "Dockerfile": "deployment",
        "compose.yaml": "deployment",
        "other.xyz": "unsupported",
        "logo.png": "unsupported",
    }
    assert {name: classify(name) for name in cases} == cases
    assert classify("binary.py", b"x\x00y") == "unsupported"
    assert classify("binary.js", b"\xff") == "unsupported"


def test_100_filter():
    from app.knowledge.project_files import exclusion

    for name in [
        "a/.git/config",
        "a/.svn/secret.py",
        "a/node_modules/b.js",
        "a/dist/x.js",
        "a/build/x.ts",
        "a/__pycache__/x.py",
        "a/.venv/x.py",
        "a/.env",
        "a/.ENV.local",
        "a/id_ed25519",
        "a/secret.key",
        "a/auth.pem",
        "a/credentials.json",
        "a/.aws/credentials",
        "a/secrets.py",
        "a/service-account.json",
    ]:
        assert exclusion(name) in {"ignored", "private"}
    assert exclusion("src/service/login.py") is None
    assert exclusion("src/private_section.tsx") is None


def test_101_paths(tmp_path):
    import pytest
    from app.knowledge.project_files import project_paths

    valid = [r"src\服务\中.py", "other/中.py", "a.py", "A.py"]
    assert project_paths(valid) == ["src/服务/中.py", *valid[1:]]
    for bad in [
        ["../x.py"],
        [r"D:\x.py"],
        ["/root/x.py"],
        [r"\\host\a"],
        ["./x"],
        ["a//x"],
        ["a/b", r"a\b"],
        ["é.py", "e\u0301.py"],
        ["a", "a/b"],
        ["a/b", "a"],
        ["a/../b"],
        ["x\x00"],
    ]:
        with pytest.raises(ValueError):
            project_paths(bad)
    with pytest.raises(ValueError):
        project_paths(["ok.py"], links={"ok.py"})
    assert list(tmp_path.iterdir()) == []


def test_102_limits():
    from io import BytesIO

    import pytest
    from app.knowledge.preview import limits
    from app.knowledge.project_files import FILE_BYTES, FILE_COUNT, TOTAL_BYTES, Budget

    assert (FILE_BYTES, FILE_COUNT, TOTAL_BYTES) == (2097152, 1000, 33554432)
    assert limits() == (5242880, 100, 52428800)
    data = b"a" * FILE_BYTES
    budget = Budget()
    assert budget.read(BytesIO(data)) == data
    with pytest.raises(ValueError, match="file_size"):
        Budget().read(BytesIO(data + b"a"))
    budget = Budget()
    for _ in range(FILE_COUNT):
        budget.read(BytesIO())
    with pytest.raises(ValueError, match="file_count"):
        budget.read(BytesIO())
    budget = Budget()
    for _ in range(16):
        budget.read(BytesIO(data))
    assert budget.total == TOTAL_BYTES
    with pytest.raises(ValueError, match="total_size"):
        budget.read(BytesIO(b"x"))


def test_103_mislabeled(tmp_path):
    from contextlib import ExitStack
    from io import BytesIO

    from app.knowledge.staging import Staging, directory
    from starlette.datastructures import FormData, UploadFile

    with ExitStack() as cleanup:
        form = FormData({"paths": '["x.py"]', "files": UploadFile(BytesIO(b"x"), filename=".env")})
        assert directory(form, Staging(tmp_path), cleanup)[0]["reason"] == "private"
        assert not list(tmp_path.rglob("*"))


def archive_data(files, compression=0):
    import zipfile
    from io import BytesIO

    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", compression=compression) as archive:
        for path, data in files:
            archive.writestr(path, data)
    return stream.getvalue()


def test_104_invalid_archives(tmp_path):
    import zipfile
    from contextlib import ExitStack
    from io import BytesIO

    import pytest
    from app.knowledge.project_zip import unpack
    from app.knowledge.staging import Staging

    safe = ("src/ok.py", b"one")
    link = zipfile.ZipInfo("symlink.py")
    link.create_system = 3
    link.external_attr = 0o120777 << 16
    small = archive_data([safe])
    encrypted = bytearray(small)
    encrypted[6] |= 1
    encrypted[encrypted.index(b"PK\x01\x02") + 8] |= 1
    local_encrypted = bytearray(small)
    local_encrypted[6] |= 1
    bad_crc = bytearray(small)
    bad_crc[14] ^= 1
    bad_size = bytearray(small)
    bad_size[22] ^= 1
    rejected = [
        bytes(bad_crc),
        bytes(bad_size),
        bytes(local_encrypted),
        archive_data([(f"{i}.py", b"a" * 2097152) for i in range(16)] + [("end.py", b"x")]),
        archive_data([("é.py", b"x"), ("e\u0301.py", b"y")]),
        small[:-10],
        small.replace(b"one", b"bad"),
        bytes(encrypted),
        b"not a zip",
        archive_data([("x.py", b"x" * 100000)], zipfile.ZIP_DEFLATED),
        archive_data([("x.py", b"x" * 2097153)]),
        archive_data([(f"x{i}.py", b"") for i in range(1001)]),
        *[
            archive_data([safe, item])
            for item in [
                ("../outside.py", b"x"),
                (r"C:\evil.py", b"x"),
                (link, b"../outside.py"),
                ("inner.zip", small),
                ("nested.py", small),
                ("x.tar.gz", b"x"),
            ]
        ],
    ]
    for data in rejected:
        with pytest.raises(ValueError), ExitStack() as cleanup:
            unpack(BytesIO(data), Staging(tmp_path / "private"), cleanup)
        assert not any(p.is_file() for p in tmp_path.rglob("*"))
    with ExitStack() as cleanup:
        rows = unpack(BytesIO(small), Staging(tmp_path), cleanup)
        assert rows[0]["path"] == "src/ok.py"


def test_105_sensitive():
    from app.knowledge.sensitive import detect

    for text, reason in [
        ('password = "$Cash-Fake-105"', "password"),
        ('password = os.getenv("PASSWORD","unsafe-default")', "password"),
        ('password = "KH-FAKE-105-ONLY"', "password"),
        ('"api_key": "example-fake-value"', "token"),
        ("DB=mysql://user:abc@host/db", "credential"),
        ("-----BEGIN RSA PRIVATE KEY-----", "private_key"),
        ("Authorization: Bearer FakeFictional105", "token"),
        ("const token = 'fictional-value-105';", "token"),
        ("- POSTGRES_PASSWORD=hidden105", "password"),
        ("'secretKey': 'test-105'", "token"),
    ]:
        assert detect(("# 注释\r\n" + text).encode()) == (reason, 2)
    for text in [
        "def login(password):",
        "password = os.getenv('PASSWORD')",
        "DB_PASSWORD: ${DB_PASSWORD}",
        "token = None",
        "token = generate_token()",
        "x = '港区东八'",
    ]:
        assert detect(text.encode()) is None


def test_106_filter_not_missing():
    from app.knowledge.project_diff import compare

    base = {"dist/a.py": "a", "old.py": "b", "m.py": "c", "x.py": "d", "failed.py": "e"}
    items = [
        {"path": "m.py", "digest": "c", "reason": None},
        {"path": "x.py", "reason": "private", "digest": None},
        {"path": "failed.py", "reason": "read_failed", "digest": None},
    ]
    rows, missing = compare(items, base)
    assert missing == ["old.py"]
    assert [(r["change"], r["retained"]) for r in rows] == [
        ("unchanged", False),
        ("excluded", True),
        ("failed", True),
        ("excluded", True),
    ]
