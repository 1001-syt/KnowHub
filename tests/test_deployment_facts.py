from app.knowledge.static_facts import extract


def test_115_services():
    compose = b"""services:
  proxy:
    image: nginx:1.27
    environment:
      API_KEY: secret-value
  api:
    image: registry.internal:5000/api:v1
    command: "do not show"
  db:
    image: postgres:${TAG}
    environment:
      DATABASE_URL: postgresql://demo:private@db/app
  worker:
    build: .
volumes:
  unused: {}
"""
    rows = extract("deploy/compose.yaml", compose)
    assert [(i["name"], i["image"], i["line"], i["image_line"]) for i in rows] == [
        ("proxy", "nginx:1.27", 2, 3),
        ("api", "registry.internal:5000/api:v1", 6, 7),
        ("db", None, 9, 10),
        ("worker", None, 13, None),
    ]
    assert all(item["kind"] == "service" for item in rows)
    assert all(
        word not in str(rows)
        for word in ("secret-value", "private", "TAG", "do not show", "unused")
    )


def test_115_restrict_yaml():
    for data in [
        b"services:\n  api: [",
        b"services:\n  db: {}\n  db: {}",
        b"services: &s {test: *s}",
        b'services: !!python/object/apply:exec ["unsafe"]',
        b"services: ${UNRESOLVED}",
    ]:
        [error] = extract("docker-compose.yml", data)
        assert error["kind"] == "issue" and error["line"] > 0
        assert "unsafe" not in str(error)
    [service] = extract("compose.yml", b'services: {api: {image: "user:secret@host/image"}}')
    assert service["image"] is None and "secret" not in str(service)
