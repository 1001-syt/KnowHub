from app.knowledge.gateway_routes import extract


def route(name, target, line, proxy):
    return {"kind": "route", "name": name, "target": target, "line": line, "target_line": proxy}


def test_115_nginx_locations():
    config = """http { server {
    # location /ignored/ { proxy_pass http://ignored; }
    location /api/ { proxy_pass http://api:8000/; }
    location ^~ "/assets/" # comment
    {
        proxy_set_header Authorization "private; } proxy_pass http://fake; #";
        proxy_pass
            https://assets:8443/public/;
    }
    location /internal/ { return 404; }
    location = /health { proxy_pass http://backend; }
} }"""
    assert extract("deploy/nginx.conf", config) == [
        route("/api/", "api:8000", 3, 3),
        route("/assets/", "assets:8443", 4, 7),
        route("/health", "backend", 11, 11),
    ]


def test_115_nginx_private_and_dynamic(tmp_path):
    included = tmp_path / "extra.conf"
    included.write_text("location /forbidden/ { proxy_pass http://forbidden; }")
    config = (
        f'include "{included.as_posix()}";\n'
        + """env PRIVATE;
location /dynamic/ { proxy_pass http://$host:80; }
location /dynamic2/ { proxy_pass http://${UPSTREAM}/; }
location /db/ { proxy_pass http://user:SECRET@store:1234/; }
location /safe/ { proxy_pass https://example.test/hidden; }
"""
    )
    assert extract("nginx.conf", config) == [
        route("/dynamic/", None, 3, 3),
        route("/dynamic2/", None, 4, 4),
        route("/db/", None, 5, 5),
        route("/safe/", "example.test", 6, 6),
    ]


def test_115_nginx_invalid_or_unsupported():
    for config, code in [
        ("# comment\nlocation / { proxy_pass http://api;", "invalid_manifest"),
        ('server {\nlocation / { proxy_pass "secret; } }', "invalid_manifest"),
        ("server {\nlocation ~ /private { proxy_pass http://api; } }", "unsupported_manifest"),
    ]:
        assert extract("nginx.conf", config) == [{"kind": "issue", "code": code, "line": 2}]
