import pytest
from app.knowledge.source_text import SourceText


def test_117_exact_bytes_and_inclusive_lines():
    raw = "中🙂\r\nabc\r末\n尾".encode()
    source = SourceText(raw)
    assert list(source.starts) == [0, 9, 13, 17]
    assert source.span(3, 9) == {"start": 3, "end": 9, "first": 1, "last": 1}
    assert source.lines(2, 4) == "abc\r末\n尾"
    assert source.lines(1, 4).encode() == raw
    assert SourceText(b"a\n").lines(1, 1) == "a\n"
    with pytest.raises(ValueError):
        source.span(1, 9)
    with pytest.raises(ValueError):
        source.lines(0, 1)
    with pytest.raises(ValueError, match="invalid_utf8 at byte 3"):
        SourceText(b"ok\n\xffdef fake(): pass")


@pytest.mark.parametrize(
    "lang,raw,root",
    [
        ("python", b"pass", "module"),
        ("javascript", b"let n=0", "program"),
        ("typescript", b"let n:number=0", "program"),
        ("tsx", b"const A=()=> <a/>", "program"),
    ],
)
def test_118_grammars(lang, raw, root):
    from app.knowledge.source_parser import analyze

    result = analyze("file", lang, raw)
    assert result["root"] == root and result["language"] == lang
    assert result["starts"] == [0] and result["status"] == "ok"


def test_118_limits_and_recovery():
    from app.knowledge.source_parser import ParserFailure, analyze

    with pytest.raises(ParserFailure, match="slow.py: timeout"):
        analyze("slow.py", "python", b"pass", timeout=0.00001)
    with pytest.raises(ParserFailure, match="large.py: file_size"):
        analyze("large.py", "python", b" " * 2097153)
    assert analyze("next.py", "python", b"pass")["root"] == "module"


def test_118_missing_component(monkeypatch):
    import subprocess

    from app.knowledge.source_parser import ParserFailure, analyze

    run = subprocess.run

    def without_site(command, **kwargs):
        return run([command[0], "-S", *command[1:]], **kwargs)

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", without_site)
        with pytest.raises(ParserFailure, match="missing.js: grammar"):
            analyze("missing.js", "javascript", b"let x")
    assert analyze("next.js", "javascript", b"let x")["status"] == "ok"


def test_119_python():
    from app.knowledge.source_parser import analyze

    raw = '''"""港口"""
class A:
    @staticmethod
    async def login(name: str):
        """入港"""
        def check(): return True
        return check()
class B:
    def login(self): pass

@run
def stop(): pass'''.encode()
    symbols = analyze("a.py", "python", raw)["symbols"]
    assert [(s["kind"], s["name"], s["parent"], s["first"], s["last"]) for s in symbols] == [
        ("module", "<module>", None, 1, 12),
        ("class", "A", 0, 2, 7),
        ("async_method", "login", 1, 3, 7),
        ("function", "check", 2, 6, 6),
        ("class", "B", 0, 8, 9),
        ("method", "login", 4, 9, 9),
        ("function", "stop", 0, 11, 12),
    ]
    assert symbols[0]["doc"] == '"""港口"""'
    assert symbols[2]["parameters"] == "(name: str)"
    assert symbols[2]["doc"] == '"""入港"""'
    assert raw[symbols[2]["start"] : symbols[2]["end"]].startswith(b"@staticmethod")


def test_120_exports():
    from app.knowledge.source_parser import analyze

    raw = b"""export default function open() { function login() {} }
const login = x => x;
export {login as enter};
export {login as remote} from './elsewhere';
export class Gate {login(){}}
export const reset = () => 1;
{function login() {}}"""
    symbols = analyze("gate.js", "javascript", raw)["symbols"]
    assert [(s["name"], s["kind"], s["exports"]) for s in symbols[1:]] == [
        ("open", "function", ["default"]),
        ("login", "function", []),
        ("login", "arrow", ["enter"]),
        ("Gate", "class", ["Gate"]),
        ("login", "method", []),
        ("reset", "arrow", ["reset"]),
        ("login", "function", []),
    ]
    assert symbols[2]["parent"] == 1 and symbols[5]["parent"] == 4
    assert symbols[3]["parameters"] == "x"
    assert analyze("x.js", "javascript", b"export default () => 1")["symbols"][1]["exports"] == [
        "default"
    ]


def test_121_implementations():
    from app.knowledge.source_parser import analyze

    raw = b"""export interface Box<T> { item: T }
export type Wrap<T> = Box<T>;
export function Box<T>(x:T): Box<T>;
export function Box(x:number): Box<number>;
export function Box(x:any){ return {item:x} }
class C {get<T>(x:T):T; get(x:any){return x}}
declare function external(x:string):void;"""
    symbols = analyze("box.ts", "typescript", raw)["symbols"][1:]
    assert [(s["kind"], s["generics"]) for s in symbols] == [
        ("interface", "<T>"),
        ("type", "<T>"),
        ("signature", "<T>"),
        ("signature", None),
        ("function", None),
        ("class", None),
        ("method_signature", "<T>"),
        ("method", None),
        ("signature", None),
    ]
    assert [(s["name"], s["first"]) for s in symbols if s["implementation"]] == [
        ("Box", 5),
        ("C", 6),
        ("get", 6),
    ]
    assert raw[symbols[4]["start"] : symbols[4]["end"]].endswith(b"{ return {item:x} }")


def test_122_tsx():
    from app.knowledge.source_parser import analyze

    raw = b"""import {Card as Left} from './left'
import Right from './right'
export function Card(){return <span/>}
const Page=()=> <div>
    <Left/><Right></Right><Card/>
    <my-box/>
</div>
export {Page as Main}
function Plain(){return 1}"""
    result = analyze("page.tsx", "tsx", raw)
    assert [(s["name"], s["exports"]) for s in result["symbols"] if s.get("component")] == [
        ("Card", ["Card"]),
        ("Page", ["Main"]),
    ]
    assert [
        (u["name"], u["imported"], u["source"], u["first"], u["parent"]) for u in result["uses"]
    ] == [
        ("Left", "Card", "./left", 5, 2),
        ("Right", "default", "./right", 5, 2),
        ("Card", None, None, 5, 2),
    ]
    assert [raw[u["start"] : u["end"]] for u in result["uses"]] == [
        b"<Left/>",
        b"<Right>",
        b"<Card/>",
    ]
    for label in ("left", "right"):
        data = f"export default function Card(){{ return <div>{label}</div> }}".encode()
        s = analyze(label + ".tsx", "tsx", data)["symbols"][1]
        assert (
            s["component"]
            and s["exports"] == ["default"]
            and label.encode() in data[s["start"] : s["end"]]
        )


def test_123_partial_and_unsupported():
    from app.knowledge.source_parser import analyze

    for raw, lang in [
        (b"def ok(): return 1\ndef broken(: return 2", "python"),
        (b"function ok() {}\nfunction broken() {", "javascript"),
    ]:
        result = analyze("file", lang, raw)
        assert result["status"] == "partial"
        assert [s["name"] for s in result["symbols"]] == ["<module>", "ok"]
        assert result["errors"][0]["first"] == result["errors"][0]["last"] == 2
        assert b"broken" in raw[result["errors"][0]["start"] : result["errors"][0]["end"]]
    bad = analyze("file.py", "python", b"def fake():pass\n\xff")
    assert bad["status"] == "invalid_utf8" and bad["errors"][0]["start"] == 16
    other = analyze("file.rb", "ruby", b"def nope")
    assert other["status"] == "unsupported" and not other["symbols"] and not bad["symbols"]


def test_123_crash_is_not_empty(monkeypatch):
    import subprocess

    from app.knowledge.source_parser import ParserFailure, analyze

    run = subprocess.run

    def crash(command, **kwargs):
        return run([command[0], "-I", "-c", "import os; os._exit(9)"], **kwargs)

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", crash)
        with pytest.raises(ParserFailure, match="file.py: crash"):
            analyze("file.py", "python", b"pass")
    assert analyze("empty.py", "python", b"")["status"] == "ok"


def test_123_stage_invalid():
    from app.knowledge.staging import stage_file

    row = stage_file(None, None, "a.py", b"ok\n\xff")
    assert row["reason"] == "invalid_utf8" and row["byte"] == 3 and "key" not in row


def test_124_chunks():
    from app.knowledge.source_chunks import version_chunks
    from app.knowledge.source_parser import analyze

    body = (
        ["    start_here()"]
        + ["    x += 1"] * 88
        + ["    middle_here()"]
        + ["    x += 2"] * 88
        + ["    end_here()"]
    )
    raw = ("\r\n".join(["def before(): pass", "def long():", *body, "def after(): pass"])).encode()
    result = analyze("file.py", "python", raw)
    chunks = [c for c in version_chunks(result, 34) if c["parent"] == 2]
    assert len(chunks) >= 3
    found = []
    for chunk in chunks:
        assert chunk["version_id"] == 34
        part = raw[chunk["start"] : chunk["end"]]
        assert part and b"before" not in part and b"after" not in part
        assert chunk["last"] - chunk["first"] < 60
        assert chunk["first"] == 1 + raw[: chunk["start"]].count(b"\n")
        assert chunk["last"] == chunk["first"] + part.rstrip(b"\r\n").count(b"\n")
        if b"_here" in part:
            found.append(next(line.strip() for line in part.splitlines() if b"_here" in line))
    assert found == [b"start_here()", b"middle_here()", b"end_here()"]
    assert b"".join(
        raw[c["start"] : c["end"]] for c in chunks
    ) == b"def long():\r\n" + b"\r\n".join(line.encode() for line in body)


def test_124_same_line_and_wide_unicode():
    from app.knowledge.source_parser import analyze

    raw = ('class A {m(){return "' + "港🙂" * 2400 + '"} n(){return 2}}').encode()
    result = analyze("x.ts", "typescript", raw)
    parts = [raw[c["start"] : c["end"]] for c in result["chunks"] if c["parent"] == 2]
    assert len(parts) > 1 and all(len(p) <= 8192 and p.decode() for p in parts)
    assert b"".join(parts).decode() == 'm(){return "' + "港🙂" * 2400 + '"}'
