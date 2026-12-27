"""Dispatch static manifest readers by logical filename. No imports from the upload."""

from app.knowledge import compose_services, node_dependencies, python_dependencies


def extract(path, data):
    name = path.rsplit("/", 1)[-1].lower()
    if name in {
        "pyproject.toml",
        "requirements.txt",
        "setup.cfg",
        "setup.py",
        "pipfile",
        "pipfile.lock",
        "poetry.lock",
        "uv.lock",
    }:
        reader, ecosystem = python_dependencies, "python"
    elif name == "package.json":
        reader, ecosystem = node_dependencies, "node"
    elif name in {"compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"}:
        reader, ecosystem = compose_services, "compose"
    elif name == "nginx.conf":
        from app.knowledge import gateway_routes

        reader, ecosystem = gateway_routes, "nginx"
    else:
        return []
    try:
        records = reader.extract(path, data.decode("utf-8-sig"))
    except (RecursionError, ValueError, OverflowError):
        records = [{"kind": "issue", "code": "invalid_manifest", "line": 1}]
    return [{**record, "ecosystem": ecosystem} for record in records]


def evidence(files):
    return [
        {**record, "path": path, "version_id": v.id}
        for path, v in files.items()
        for record in (v.facts or ())
    ]
