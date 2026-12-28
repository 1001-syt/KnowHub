from app.knowledge.relations import link
from app.knowledge.source_parser import analyze


def graph(files):
    return link(
        {
            p: analyze(
                p,
                {"py": "python", "ts": "typescript", "tsx": "tsx", "js": "javascript"}[
                    p.split(".")[-1]
                ],
                v.encode(),
            )
            for p, v in files.items()
        }
    )


def test_163():
    result = graph(
        {
            "a.py": "def run(): pass",
            "b.py": "from a import run as go\nclass A:\n def run(self): pass\n def ok(self): self.run(); go()\nclass B:\n def run(self): pass\ndef f(go): go()\ndef g(x): x.run()",
            "a.ts": "export function serve() {}",
            "b.js": 'import {serve as start} from "./a";\nfunction main(){start()}',
            "c.tsx": 'import {serve as Start} from "./a";\nfunction Page(){return <Start/>}',
        }
    )

    def refs(p):
        return {
            (e["line"], e["target"], e["definition"])
            for e in result[p]
            if e["kind"] == "reference" and e["target"]
        }

    assert refs("b.py") == {(4, "a.py", 1), (4, "b.py", 3)}
    assert refs("b.js") == refs("c.tsx") == {(2, "a.ts", 1)}


def test_164():
    rows = graph(
        {"a.py": "def a(cb):\n b()\n cb()\n getattr(cb,'run')()\ndef b(): c()\ndef c(): c()"}
    )["a.py"]
    assert [(e["line"], e["symbol"]) for e in rows if e["kind"] == "call"] == [
        (2, "b"),
        (5, "c"),
        (6, "c"),
    ]
    assert {e["line"] for e in rows if e["kind"] == "uncertain"} == {3, 4}
    from app.knowledge.relations import calls

    assert [e["symbol"] for e in calls({"a.py": rows}, "a.py", 1, 2)] == ["b", "c"]
    assert len(calls({"a.py": rows}, "a.py", 1, 8)) == 3


def test_165():
    rows = graph(
        {
            "main.py": 'from fastapi import FastAPI, APIRouter\nfrom views import router\napp=FastAPI()\nv=APIRouter(prefix="/v1")\nv.include_router(router,prefix="/api")\napp.include_router(v)',
            "views.py": 'from fastapi import APIRouter\nrouter=APIRouter(prefix="/books")\nspare=APIRouter()\n@router.get("/x")\ndef show(): pass\n@router.post("/x")\ndef update(): pass\n@spare.get("/ghost")\ndef ghost(): pass',
        }
    )
    routes = [e for e in rows["views.py"] if e["kind"] == "route"]
    assert [(e["symbol"], e["definition"]) for e in routes] == [
        ("GET /v1/api/books/x", 5),
        ("POST /v1/api/books/x", 7),
    ]
    assert routes[0]["registrations"] == [["main.py", 6], ["main.py", 5], ["views.py", 4]]


def test_166(monkeypatch):
    import socket

    files = {
        "models.py": 'from sqlalchemy import Column, ForeignKey\nfrom sqlalchemy.orm import mapped_column\nraise RuntimeError("do not import")\nclass A(Base):\n __tablename__="user"\n id=Column(Integer)\nclass B(Base):\n __tablename__="users"\n user_id=mapped_column(ForeignKey("user.id"))\n user2_id=Column(Integer)'
    }
    rows = graph(files)["models.py"]
    monkeypatch.setattr(socket, "socket", None)
    from app.knowledge.source_parser import parse

    assert link({"models.py": parse("python", files["models.py"].encode())})["models.py"] == rows
    assert [(e["symbol"], e["line"], e["foreign"]) for e in rows if e["kind"] == "model"] == [
        ("user.id", 6, []),
        ("users.user_id", 9, ["user.id"]),
        ("users.user2_id", 10, []),
    ]


def test_167():
    from app.knowledge.relations import VERSION

    assert VERSION
    a = analyze("a.py", "python", b"from b import go\ndef start(): go()")

    def bind(name):
        return link({"a.py": a, "b.py": analyze("b.py", "python", f"def {name}(): pass".encode())})

    old = bind("go")
    new = bind("renamed")
    assert not any(e["kind"] == "call" for e in new["a.py"])
    assert any(e["kind"] == "call" for e in old["a.py"])


def test_168():
    from app.knowledge.relation_query import locations

    edges = graph({"f.py": "def x(): y()\ndef y(): z()\ndef z(): pass"})
    assert [(p, n) for p, n, _ in locations(edges, "call", "x")] == [
        ("f.py", 1),
        ("f.py", 2),
        ("f.py", 2),
        ("f.py", 3),
    ]


def test_168_shadow():
    data = graph(
        {
            "x.py": "def go(): pass\ndef outer():\n def go(): pass\n go()\ndef second():\n from ext import go\n go()",
            "y.js": "function go(){}\nconst run=go=>go()",
        }
    )
    assert not [
        e for rows in data.values() for e in rows if e["kind"] == "call" and e["definition"] == 1
    ]


def test_169():
    from app.knowledge.impact import affected

    data = graph(
        {
            "a.py": "def go(): pass",
            "b.py": "from a import go\ndef start(): go()",
            "c.py": "import b",
            "d.py": "def other():pass",
            "e.py": "def dyn(x): x.go()",
        }
    )
    assert list(affected(data, "a.py", 1, "go")) == [
        ("直接引用", "b.py", 2),
        ("间接依赖", "c.py", 1),
        ("待核实", "e.py", 1),
    ]


def test_factory_routes():
    rows = graph(
        {
            "main.py": 'from fastapi import FastAPI\nimport views\ndef create_app():\n api = FastAPI()\n api.include_router(views.router, prefix="/v1")\n return api\napp=create_app()',
            "views.py": 'from fastapi import APIRouter\nrouter=APIRouter()\n@router.get("/me")\ndef me(): pass',
        }
    )
    assert [e["symbol"] for e in rows["views.py"] if e["kind"] == "route"] == ["GET /v1/me"]


def test_local_module_binding():
    rows = graph(
        {
            "a.py": "def f(): pass",
            "b.py": "import a as alias\ndef caller(): alias.f()",
            "c.py": "def other(): pass\nclass C:\n def x(self): other()",
        }
    )
    assert [e["symbol"] for e in rows["b.py"] if e["kind"] == "call"] == ["f"]


def test_no_fake_edges():
    data = graph(
        {
            "a.ts": "export function x(){}",
            "b.js": 'import {x} from "./a";\nconst fn=()=>x();',
            "a.py": "def x(): pass\ndef y(cb): cb(x)\ndef z():\n x=42\n return x",
        }
    )
    assert not [e for e in data["a.py"] if e["kind"] == "call"]
    assert [e["symbol"] for e in data["b.js"] if e["kind"] == "call"] == ["x"]


def test_registration_order_and_aliases():
    rows = graph(
        {
            "app.py": 'from fastapi import FastAPI, APIRouter\napp=FastAPI()\nr=APIRouter()\napp.include_router(r)\n@r.get("/too-late")\ndef late(): pass'
        }
    )
    assert not [r for r in rows["app.py"] if r["kind"] == "route"]


def test_same_scope_ambiguity():
    rows = graph(
        {
            "a.py": "def go(): pass",
            "b.py": "from a import go\nfrom c import go\ndef f(): go()",
            "c.py": "def go(): pass",
        }
    )
    assert [r["kind"] for r in rows["b.py"] if r["line"] == 3] == ["uncertain"]


def test_unpublished_exports():
    result = graph(
        {
            "a.ts": "function hidden(){}",
            "b.ts": 'import {hidden} from "./a";\nfunction f(){hidden()}',
        }
    )
    assert not any(e["kind"] == "call" for e in result["b.ts"])


def test_physical_lines_and_invalid_literals():
    rows = graph(
        {"a.py": "\n\nfrom fastapi import FastAPI\napp=FastAPI()\n@app.get('/x')\ndef x():pass"}
    )
    assert rows["a.py"][0]["line"] == 3
    assert [e["definition"] for e in rows["a.py"] if e["kind"] == "route"] == [6]


def test_route_without_external_framework():
    data = graph(
        {
            "fastapi.py": "def FastAPI(): pass",
            "a.py": 'from fastapi import FastAPI\napp=FastAPI()\n@app.get("/x")\ndef nope(): pass',
        }
    )
    assert not [e for e in data["a.py"] if e["kind"] == "route"]


def test_177_rebind():
    from app.knowledge.relations import reusable

    graph = {"a.py": [{"target": "b.py", "kind": "import"}], "b.py": [], "c.py": []}
    assert reusable(
        graph, {"a.py": 1, "b.py": 2, "c.py": 3}, {"a.py": 1, "b.py": 4, "c.py": 3}
    ) == {"c.py"}
    assert not reusable(graph, {"a.py": 1, "b.py": 2, "c.py": 3}, {"a.py": 1, "c.py": 3})
