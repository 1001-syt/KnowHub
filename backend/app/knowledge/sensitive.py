"""Return the first suspect location only. No match text, snippets or raw values."""

import re

PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
CONNECTION = re.compile(r"[a-z][\w+.-]{0,24}://[^/\s:@]{0,256}:[^/\s@]+@", re.IGNORECASE)
TOKEN = re.compile(
    r"\b(?:bearer\s+[a-z0-9._~+/-]{6,}|sk-[\w-]{12,}|gh[pousr]_[\w]{16,}|github_pat_[\w]{12,}|AKIA[A-Z0-9]{16}|xox[baprs]-[\w-]{10,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{6,})",
    re.IGNORECASE,
)
ASSIGNMENT = re.compile(
    r"""(?P<key>pass(?:word|wd)|pwd|api[_-]?key|token|secret(?:[_-]?key)?|access[_-]?key(?:[_-]?id)?|private[_-]?key|auth[_-]?key)["']?\s*(?:=>|[:=])\s*["']?(?P<value>[^"'\s,;}\]]+)""",
    re.IGNORECASE,
)
REFERENCE = re.compile(
    r"""(?:\$\{[A-Za-z_]\w*\}|\$[A-Za-z_]\w*|(?:os\.getenv|os\.environ\.get|getenv)\(\s*['"]\w+['"]\s*\)|(?:os\.)?environ\[['"]\w+['"]\]|(?:process\.env|import\.meta\.env)\.\w+|[A-Za-z_]\w*\(\)|None|null|undefined|\*+|<[^>]+>)(?=\s|['",;}]|$)""",
    re.IGNORECASE,
)


def detect(data: bytes) -> tuple[str, int] | None:
    for number, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        for pattern, reason in (
            (PRIVATE_KEY, "private_key"),
            (CONNECTION, "credential"),
            (TOKEN, "token"),
        ):
            if pattern.search(line):
                return reason, number
        for match in ASSIGNMENT.finditer(line):
            value = match["value"]
            if value.startswith(("=", ">")) or REFERENCE.match(line, match.start("value")):
                continue
            key = match["key"].lower()
            return ("password" if key.startswith(("pass", "pwd")) else "token"), number
    return None
