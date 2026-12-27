"""Bounded byte intake. A logical filename can never address the private volume."""

import json
import re
from hashlib import sha256

from app.knowledge.project_files import FILE_COUNT, Budget, classify, exclusion, project_paths
from app.knowledge.sensitive import detect
from app.knowledge.storage import Storage
from starlette.datastructures import UploadFile


class Staging(Storage):
    def staged(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("invalid key")
        return self._path("project-stage", key)


def stage_file(store, cleanup, path, data, filename=""):
    category = classify(path, data)
    reason = (
        exclusion(path)
        or exclusion(filename.replace("\\", "/"))
        or ("unsupported" if category == "unsupported" else None)
    )
    row = {"path": path, "category": category, "size": len(data), "reason": reason, "digest": None}
    if reason == "unsupported" and classify(path) != "unsupported":
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            row.update(reason="invalid_utf8", byte=exc.start)
    if not reason and (hit := detect(data)):
        row.update(reason=hit[0], line=hit[1])
        return row
    if not reason:
        key = store.key()
        with store.writer(key) as stream:
            cleanup.callback(store.staged(key).unlink, missing_ok=True)
            stream.write(data)
        row.update(key=key, digest=sha256(data).hexdigest())
    return row


def directory(form, store, cleanup):
    files = form.getlist("files")
    if (
        set(form) - {"failed", "paths", "files"}
        or len(form.getlist("failed")) > 1
        or not isinstance(form.get("failed", "[]"), str)
        or len(form.getlist("paths")) != 1
        or not isinstance(form["paths"], str)
    ):
        raise ValueError("manifest")
    names = json.loads(form["paths"])
    failed = json.loads(form.get("failed", "[]"))
    if (
        not isinstance(names, list)
        or not isinstance(failed, list)
        or not names
        or len(names) != len(files)
        or not all(isinstance(f, UploadFile) for f in files)
    ):
        raise ValueError("manifest")
    if len(names) + len(failed) > FILE_COUNT:
        raise ValueError("file_count")
    normalized = project_paths(names + failed)
    budget = Budget()
    return [
        stage_file(store, cleanup, path, budget.read(f.file), f.filename or "")
        for path, f in zip(normalized[: len(names)], files, strict=True)
    ] + [
        {
            "path": path,
            "category": classify(path),
            "size": 0,
            "digest": None,
            "reason": "read_failed",
        }
        for path in normalized[len(names) :]
    ]
