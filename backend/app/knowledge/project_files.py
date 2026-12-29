"""Project file policy shared with the browser. Recheck untrusted file bytes here."""

import json
import re
from pathlib import Path

from app.knowledge.paths import paths

RULES = json.loads(
    (Path(__file__).resolve().parents[3] / "contracts/project-files.json").read_text(
        encoding="utf-8"
    )
)


TEXT_LANGUAGES = frozenset(RULES["textLanguages"])


def classify(path: str, data: bytes = b"") -> str:
    if b"\x00" in data:
        return "unsupported"
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "unsupported"
    return classify_name(path)


def classify_name(path: str) -> str:
    """Named project metadata wins over its suffix in every intake path."""
    name = path.rsplit("/", 1)[-1].lower()
    for category, names in RULES["names"].items():
        if name in names:
            return category
    return (
        RULES["extensions"].get(name.rpartition(".")[2], "unsupported")
        if "." in name
        else "unsupported"
    )


GENERATED_NAME = re.compile(RULES["generatedName"])
PRIVATE_NAME = re.compile(RULES["privateName"])


def exclusion(path: str) -> str | None:
    *dirs, name = path.lower().split("/")
    if any(part in RULES["ignoreDirs"] for part in dirs):
        return "ignored"
    if any(part in RULES["privateDirs"] for part in dirs) or PRIVATE_NAME.search(name):
        return "private"
    if GENERATED_NAME.search(name):
        return "generated"
    return None


def project_paths(names: list[str], *, links: set[str] | None = None) -> list[str]:
    """Treat every submitted name as a logical regular file. Never resolve it on disk."""
    if links or not all(isinstance(name, str) for name in names):
        raise ValueError("path")
    result = paths(names)
    unique = set(result)
    for name in result:
        parts = name.split("/")
        if any("/".join(parts[:i]) in unique for i in range(1, len(parts))):
            raise ValueError("path")
    return result


FILE_BYTES = RULES["limits"]["fileBytes"]
FILE_COUNT = RULES["limits"]["count"]
TOTAL_BYTES = RULES["limits"]["totalBytes"]


class Budget:
    def __init__(self):
        self.total = 0
        self.count = 0

    def read(self, stream) -> bytes:
        self.count += 1
        if self.count > FILE_COUNT:
            raise ValueError("file_count")
        data = bytearray()
        while chunk := stream.read(65536):
            self.total += len(chunk)
            if len(data) + len(chunk) > FILE_BYTES:
                raise ValueError("file_size")
            if self.total > TOTAL_BYTES:
                raise ValueError("total_size")
            data.extend(chunk)
        return bytes(data)
