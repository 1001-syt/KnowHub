"""Extract package declarations and lock evidence without resolving or installing them."""

import re
import tomllib

from packaging.requirements import Requirement
from packaging.version import Version

NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
# tomllib provides decoded values but no source spans. In a second copy, replace only
# string values with their starting line. Keep comments, table headers and quoted keys.
TOKENS = re.compile(
    r"(?m)^[ \t]*\[.*$|#[^\n]*|"
    r'"""(?:\\[\s\S]|(?!""")[^\\])*"""|'
    r"'''[\s\S]*?'''|"
    r'"(?:\\.|[^"\\])*"|'
    r"'[^']*'"
)


def locations(text):
    line, offset = 1, 0

    def replace(match):
        nonlocal line, offset
        line += text.count("\n", offset, match.start())
        offset = match.start()
        token = match.group()
        if token[0] not in "\"'" or re.compile(r"[ \t]*[.=]").match(text, match.end()):
            return token
        return str(line)

    return tomllib.loads(TOKENS.sub(replace, text))


def issue(line, code="invalid_manifest"):
    return {"kind": "issue", "line": line, "code": code}


def declared(value, group, line):
    if not isinstance(value, str) or len(value) > 4096 or not NAME.fullmatch(group):
        return issue(line)
    try:
        req = Requirement(value)
    except (RecursionError, ValueError):
        return issue(line)
    if req.url or any(spec.operator == "===" for spec in req.specifier):
        return issue(line, "unsupported_manifest")
    # After PEP 508 validation retain written constraint order, omitting markers and extras.
    raw = value.strip()[len(req.name) :].partition(";")[0]
    version = re.sub(r"\[[^\]]*\]|[\s()]", "", raw)
    return {"kind": "declared", "name": req.name, "version": version, "group": group, "line": line}


def requirements(text):
    pending = ""
    for line, raw in enumerate(text.splitlines(), 1):
        if not pending:
            start = line
        part = raw.rstrip()
        if part.endswith("\\") and not part.lstrip().startswith("#"):
            pending += part[:-1] + " "
            continue
        value = re.split(r"(?:^|\s)#|\s+--hash=", pending + part, maxsplit=1)[0].strip()
        pending = ""
        if not value:
            continue
        if value.startswith("-"):
            yield issue(start, "unsupported_manifest")
        else:
            yield declared(value, "runtime", start)
    if pending:
        yield issue(start)


def project(doc, positions):
    project = doc.get("project", {})
    places = positions.get("project", {})
    if not isinstance(project, dict):
        yield issue(1)
        return
    tables = [
        ({"runtime": project.get("dependencies", [])}, {"runtime": places.get("dependencies")}),
        (project.get("optional-dependencies", {}), places.get("optional-dependencies")),
        (doc.get("dependency-groups", {}), positions.get("dependency-groups")),
    ]
    for groups, lines in tables:
        if not isinstance(groups, dict):
            yield issue(lines if isinstance(groups, str) and lines else 1)
            continue
        for group, items in groups.items():
            if not isinstance(items, list):
                yield issue(lines[group] if isinstance(items, str) else 1)
                continue
            if not items:
                continue
            for item, where in zip(items, lines[group], strict=True):
                if isinstance(item, dict) and isinstance(item.get("include-group"), str):
                    yield issue(where["include-group"], "unsupported_manifest")
                else:
                    yield declared(item, group, where if isinstance(item, str) else 1)
    tools = doc.get("tool", {})
    if isinstance(tools, dict) and "poetry" in tools and not project.get("dependencies"):
        yield issue(1, "unsupported_manifest")


def packages(doc, positions):
    rows = doc.get("package")
    if not isinstance(rows, list):
        yield issue(1)
        return
    for entry, where in zip(rows, positions["package"], strict=True):
        if not isinstance(entry, dict):
            yield issue(1)
            continue
        name, version = entry.get("name"), entry.get("version")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            yield issue(where["name"] if isinstance(name, str) else 1)
            continue
        line = where["name"]
        if not isinstance(version, str):
            yield issue(line)
            continue
        try:
            Version(version)
        except ValueError:
            yield issue(where["version"])
            continue
        groups = entry.get("groups", [entry.get("category", "unknown")])
        if not isinstance(groups, list) or not groups:
            yield issue(line)
            continue
        for group in groups:
            if not isinstance(group, str) or not NAME.fullmatch(group):
                yield issue(line)
                continue
            yield {
                "kind": "locked",
                "name": name,
                "version": version.strip(),
                "group": "runtime" if group == "main" else group,
                "line": line,
            }


def extract(path: str, text: str) -> list[dict]:
    name = path.rsplit("/", 1)[-1].lower()
    if name == "requirements.txt":
        return list(requirements(text))
    if name not in ("pyproject.toml", "uv.lock", "poetry.lock"):
        return [issue(1, "unsupported_manifest")]
    try:
        doc = tomllib.loads(text)
        positions = locations(text)
        parse = project if name == "pyproject.toml" else packages
        return sorted(parse(doc, positions), key=lambda row: row["line"])
    except tomllib.TOMLDecodeError as exc:
        match = re.search(r"\(at line (\d+),", str(exc))
        line = int(match[1]) if match else text.rstrip().count("\n") + 1
        return [issue(line)]
    except (ValueError, RecursionError):
        return [issue(1)]
