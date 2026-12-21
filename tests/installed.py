"""Compare the actual hoisted installation independently of pnpm output order."""

import json
from pathlib import Path


def packages(folder):
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        if path.name.startswith("."):
            continue
        if path.name.startswith("@"):
            yield from packages(path)
            continue
        manifest = path / "package.json"
        if manifest.is_file():
            package = json.loads(manifest.read_text(encoding="utf-8"))
            yield path.as_posix(), package["name"], package["version"]
            yield from packages(path / "node_modules")


if __name__ == "__main__":
    installed = []
    for root in (Path("."), Path("web"), Path("agent-runtime")):
        installed.extend(packages(root / "node_modules"))
    if not installed:
        raise RuntimeError("No packages installed")
    for record in sorted(installed):
        print(*record)
