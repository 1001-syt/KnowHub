"""Compare only one source. A registered path or an earlier upload is not a publication."""

import json
from hashlib import sha256

from app.knowledge.project_files import classify, exclusion


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def compare(items, old):
    rows = []
    absent = set(old)
    for row in items:
        path = row["path"]
        absent.discard(path)
        if row["reason"]:
            change = "failed" if row["reason"] == "read_failed" else "excluded"
        elif path not in old:
            change = "new"
        else:
            change = "unchanged" if old[path] == row["digest"] else "modified"
        rows.append(dict(row, change=change, retained=bool(row["reason"] and path in old)))
    missing = []
    for path in sorted(absent):
        category = classify(path)
        reason = exclusion(path) or ("unsupported" if category == "unsupported" else None)
        if reason:
            rows.append(
                {
                    "path": path,
                    "category": category,
                    "size": 0,
                    "digest": None,
                    "change": "excluded",
                    "reason": reason,
                    "retained": True,
                }
            )
        else:
            missing.append(path)
    return rows, missing


def review(stage, comparison):
    stage.items, missing = compare(stage.items, comparison["files"] if comparison else {})
    details = {
        "base": fingerprint(comparison),
        "missing": missing,
        "complete": all(i["change"] != "failed" for i in stage.items),
    }
    if getattr(stage, "remote", None):
        details["remote"] = stage.remote
        for item in stage.items:
            if item["retained"]:
                item["retained"] = False
                missing.append(item["path"])
    stage.review = {**details, "token": batch_digest(stage, details)}


def batch_digest(stage, details):
    return fingerprint(
        [stage.id, stage.user_id, stage.project_id, stage.source_id, stage.items, details]
    )
