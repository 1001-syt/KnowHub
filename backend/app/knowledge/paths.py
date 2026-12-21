"""Case-sensitive, NFC logical names. Never use these as filesystem keys."""

import unicodedata


def paths(names, root=""):
    prefix = unicodedata.normalize("NFC", root.replace("\\", "/")).removesuffix("/")
    if root and (not prefix or "/" in prefix):
        raise ValueError("root")
    seen = set()
    result = []
    for name in names:
        parts = unicodedata.normalize("NFC", name.replace("\\", "/")).split("/")
        if any(
            not part or part.endswith((" ", ".")) or ":" in part or not part.isprintable()
            for part in parts
        ):
            raise ValueError("path")
        if prefix and parts.pop(0) != prefix:
            raise ValueError("root")
        path = "/".join(parts)
        if not path or len(path) > 640:
            raise ValueError("path")
        if path in seen:
            raise ValueError("duplicate")
        seen.add(path)
        result.append(path)
    return result
