import httpx
import pytest
from app.db.models import Repository
from app.repositories import APIS, Provider, RemoteError

A, B = "a" * 40, "b" * 40


def provider(monkeypatch, handler, kind="github", **options):
    monkeypatch.setenv("KH_REPOSITORY_APIS", ",".join(APIS.values()))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, req: handler(req))
    config = {"repository": "org/demo", "branch": "", "scope": ""} | options
    return Provider(kind, Repository(address=APIS[kind], remote_id="81", encrypted="", **config))


def test_150(monkeypatch, tmp_path):
    from contextlib import ExitStack

    from app.knowledge.staging import Staging

    heads = iter([A, B])

    def respond(req):
        if req.url.path.endswith("/demo"):
            return httpx.Response(200, json={"id": 81, "default_branch": "main"})
        if req.url.path.endswith("/branches/main"):
            sha = next(heads)
            return httpx.Response(
                200, json={"commit": {"sha": sha, "commit": {"tree": {"sha": sha}}}}
            )
        if "/trees/" in req.url.path:
            sha = req.url.path.split("/")[-1]
            return httpx.Response(
                200,
                json={
                    "sha": sha,
                    "truncated": False,
                    "tree": [entry("one.py", sha), entry("two.py", sha)],
                },
            )
        if "/blobs/" in req.url.path:
            return httpx.Response(200, content=req.url.path.split("/")[-1].encode())
        return httpx.Response(404)

    api = provider(monkeypatch, respond)
    first = api.pin()
    second = api.pin()
    assert second.sha == B
    store = Staging(tmp_path)
    with ExitStack() as cleanup:
        for pin, expected in [(first, A), (second, B)]:
            rows = api.stage(pin, store, cleanup)
            assert [store.staged(r["key"]).read_text() for r in rows] == [expected, expected]
    assert (first.repository_id, first.branch, first.sha, first.tree) == ("81", "main", A, A)
    api.row.branch = "missing"
    with pytest.raises(RemoteError, match="branch"):
        api.pin()


def entry(name, sha=A, mode="100644", kind="blob"):
    return {"path": name, "sha": sha, "mode": mode, "type": kind}


def test_151(monkeypatch, tmp_path):
    from contextlib import ExitStack

    from app.knowledge.staging import Staging
    from app.repositories import Pin

    incomplete = False

    def respond(req):
        path = req.url.path
        if "/trees/" in path:
            sha = path.split("/")[-1]
            if req.url.params.get("recursive"):
                return httpx.Response(200, json={"sha": sha, "truncated": True, "tree": []})
            rows = (
                [
                    entry("src", B, "040000", "tree"),
                    entry("a.py"),
                    entry("lib", A, "160000", "commit"),
                    entry("ref.py", A, "120000"),
                    entry("large.py", "c" * 40),
                ]
                if sha == A
                else [entry("b.py")]
            )
            return httpx.Response(
                200, json={"sha": sha, "truncated": incomplete and sha == B, "tree": rows}
            )
        assert "/git/blobs/" in path
        return httpx.Response(
            200,
            content=b"version https://git-lfs.github.com/spec/v1\n"
            if path.endswith("c" * 40)
            else b"x=1",
        )

    api = provider(monkeypatch, respond)
    pin = Pin("81", "main", A, A)
    with ExitStack() as cleanup:
        rows = api.stage(pin, Staging(tmp_path), cleanup)
        assert {i["path"]: i["reason"] for i in rows} == {
            "a.py": None,
            "src/b.py": None,
            "ref.py": "symlink",
            "lib": "submodule",
            "large.py": "lfs",
        }
        assert [
            Staging(tmp_path).staged(i["key"]).read_bytes() for i in rows if not i["reason"]
        ] == [b"x=1"] * 2
        incomplete = True
        with pytest.raises(RemoteError, match="incomplete"):
            api.stage(pin, Staging(tmp_path), cleanup)


def test_152(monkeypatch, tmp_path):
    from contextlib import ExitStack
    from hashlib import sha256

    from app.knowledge.staging import Staging

    failed = False

    def respond(req):
        assert b"/projects/a%2Fb%2Fc" in req.url.raw_path
        if req.url.path.endswith("/c"):
            return httpx.Response(200, json={"id": 81})
        if "/branches/" in req.url.path:
            assert req.url.raw_path.endswith(b"/feature%2Fdemo")
            return httpx.Response(200, json={"commit": {"id": A}})
        if "/tree" in req.url.path:
            assert req.url.params["ref"] == A
            page = int(req.url.params["page"])
            if failed and page == 2:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json=[{"path": f"{page}.py", "id": B, "type": "blob", "mode": "100644"}],
                headers={"x-page": str(page), "x-next-page": "2" if page == 1 else ""},
            )
        assert req.url.path.endswith("/blobs/" + B + "/raw")
        return httpx.Response(200, content=b"print(2)")

    api = provider(monkeypatch, respond, "gitlab", repository="a/b/c", branch="feature/demo")
    with ExitStack() as cleanup:
        pin = api.pin()
        items = api.stage(pin, Staging(tmp_path), cleanup)
        assert [i["digest"] for i in items] == [sha256(b"print(2)").hexdigest()] * 2
        failed = True
        with pytest.raises(RemoteError, match="unavailable"):
            api.stage(pin, Staging(tmp_path), cleanup)
