"""Reproduce an inert, reviewed subset from the pinned Git tree."""

import hashlib
import json
import subprocess
from pathlib import Path

from app.knowledge.project_files import classify, exclusion, project_paths
from app.knowledge.sensitive import detect

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads(Path(__file__).with_name("self-manifest.json").read_text())


def files(root=ROOT):
    result = {}
    for p in project_paths(list(MANIFEST["files"])):
        info = MANIFEST["files"][p]
        raw = subprocess.check_output(["git", "show", MANIFEST["commit"] + ":" + p], cwd=root)
        lines = raw.splitlines(True)
        for n in info["omitted"]:
            line = lines[n - 1]
            lines[n - 1] = (
                line[: len(line) - len(line.lstrip())] + b"pass" if p.endswith(".py") else b""
            ) + b"\n"
        data = b"".join(lines)
        if (
            exclusion(p)
            or detect(data)
            or classify(p, data) in ("document", "unsupported")
            or hashlib.sha256(data).hexdigest() != info["sha256"]
        ):
            raise ValueError(p)
        result[p] = data
    return result


def export(folder):
    data = files()
    folder.mkdir()
    for path, body in data.items():
        out = folder / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(body)
        out.chmod(0o444)


if __name__ == "__main__":
    import sys

    export(Path(sys.argv[1]))
