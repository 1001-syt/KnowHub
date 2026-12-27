"""Inspect static nginx locations only. Never expand includes, variables or scripts."""

import re

TOKEN = re.compile(
    r"""(?P<skip>\s+|\#[^\n]*)|(?P<end>[;{}])|"""
    r"""(?P<word>(?:[^\s{};'"\\$]++|\$\{[^{}\n]*\}|\$|\\.|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')+)"""
)
PREFIX = re.compile(r"/[a-zA-Z0-9_./~-]{0,511}")
UPSTREAM = re.compile(
    r"https?://([a-zA-Z0-9_][a-zA-Z0-9_.-]{0,252}(?::[0-9]{1,5})?)(?:/[a-zA-Z0-9_./~-]*)?"
)


def issue(line, code="invalid_manifest"):
    return {"kind": "issue", "code": code, "line": line}


def location(words):
    static = len(words) == 2 or (len(words) == 3 and words[1] in {"^~", "="})
    return words[-1] if static and PREFIX.fullmatch(words[-1]) else None


def extract(path: str, text: str) -> list[dict]:
    if path.rsplit("/", 1)[-1].lower() != "nginx.conf":
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks, rows, words = [], [], []
    pos, line, start = 0, 1, 1
    while pos < len(text):
        match = TOKEN.match(text, pos)
        if not match:
            return [issue(line)]
        value = match[0]
        pos = match.end()
        at = line
        line += value.count("\n")
        if match.lastgroup == "skip":
            continue
        if match.lastgroup == "word":
            if not words:
                start = at
            if len(words) < 4:
                if len(value) >= 2 and value[0] in "\"'" and value[0] == value[-1]:
                    value = value[1:-1]
                words.append(value)
            continue
        if value == "}":
            if words or not blocks:
                return [issue(start if words else at)]
            blocks.pop()
            continue
        if not words:
            return [issue(at)]
        if value == "{":
            if len(blocks) >= 128:
                return [issue(start, "unsupported_manifest")]
            name = None
            if words[0] == "location":
                name = location(words)
                if name is None:
                    rows.append(issue(start, "unsupported_manifest"))
            blocks.append((name, start))
        elif words[0] == "proxy_pass" and blocks and blocks[-1][0] is not None:
            if len(words) != 2:
                return [issue(start)]
            name, number = blocks[-1]
            target = UPSTREAM.fullmatch(words[1])
            rows.append(
                {
                    "kind": "route",
                    "name": name,
                    "target": target[1] if target else None,
                    "line": number,
                    "target_line": start,
                }
            )
        words.clear()
    if words or blocks:
        return [issue(start if words else blocks[-1][1])]
    return rows
