"""Read package.json as data. Never expose the command behind a script name."""

import json
import re
from bisect import bisect_right

NAME = re.compile(r"(?:@[a-zA-Z0-9._-]+/)?[a-zA-Z0-9._-]+")
VERSION = re.compile(r"(?:workspace:)?[a-zA-Z0-9.*^+~<>=| -]{1,200}")
START = re.compile(r"(?:start|dev|serve|preview)(?::[a-zA-Z0-9._-]+)?")
GROUPS = {
    "dependencies": "runtime",
    "devDependencies": "dev",
    "peerDependencies": "peer",
    "optionalDependencies": "optional",
}
SPACE = re.compile(r"\s*")


def members(text, start, line):
    """Iterate one already validated object, using the JSON decoder to skip nested values."""
    decoder = json.JSONDecoder()
    pos = SPACE.match(text, start + 1).end()
    seen = set()
    while text[pos] != "}":
        number = line(pos)
        key, end = decoder.raw_decode(text, pos)
        if key in seen:
            raise json.JSONDecodeError("duplicate field", text, pos)
        seen.add(key)
        start = SPACE.match(text, SPACE.match(text, end).end() + 1).end()
        value, end = decoder.raw_decode(text, start)
        yield key, value, start, number
        pos = SPACE.match(text, end).end()
        if text[pos] == ",":
            pos = SPACE.match(text, pos + 1).end()


def issue(line):
    return {"kind": "issue", "code": "invalid_manifest", "line": line}


def extract(path, text):
    breaks = [i for i, c in enumerate(text) if c == "\n"]

    def line(offset):
        return bisect_right(breaks, offset) + 1

    try:
        doc = json.loads(text)
        if not isinstance(doc, dict):
            return [issue(1)]
        package = doc.get("name")
        if not isinstance(package, str) or len(package) > 214 or not NAME.fullmatch(package):
            package = None
        rows = []
        for section, values, offset, at in members(text, SPACE.match(text).end(), line):
            if section not in GROUPS and section != "scripts":
                continue
            if not isinstance(values, dict):
                rows.append(issue(at))
                continue
            for key, value, _, loc in members(text, offset, line):
                if section == "scripts":
                    if START.fullmatch(key):
                        if isinstance(value, str) and value.strip():
                            rows.append(
                                {"kind": "entry", "name": key, "line": loc, "package": package}
                            )
                        else:
                            rows.append(issue(loc))
                elif (
                    len(key) <= 214
                    and NAME.fullmatch(key)
                    and isinstance(value, str)
                    and VERSION.fullmatch(value)
                    and value.strip()
                ):
                    rows.append(
                        {
                            "kind": "declared",
                            "name": key,
                            "version": value,
                            "group": GROUPS[section],
                            "line": loc,
                            "package": package,
                        }
                    )
                else:
                    rows.append(issue(loc))
        return rows
    except json.JSONDecodeError as exc:
        return [issue(exc.lineno)]
