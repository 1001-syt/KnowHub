"""Validate a full-source replacement against the exact preview and private bytes."""

from hashlib import sha256

from app.knowledge.project_diff import batch_digest, fingerprint
from app.knowledge.project_files import Budget
from app.knowledge.staging import Staging


def verify(stage, comparison, token, decisions):
    if stage.state not in ("preview", "confirmed") or not stage.review:
        raise ValueError("state")
    details = stage.review.copy()
    expected = details.pop("token")
    if (
        token != expected
        or batch_digest(stage, details) != expected
        or not details["complete"]
        or details["base"] != fingerprint(comparison)
        or set(decisions) != set(details["missing"])
        or (
            not any(row["digest"] for row in stage.items)
            and not (
                details.get("remote")
                and (comparison or stage.remote.get("development", {}).get("count"))
            )
        )
        or details.get("remote") != getattr(stage, "remote", None)
    ):
        raise ValueError("review")
    if details.get("remote", {}).get("development"):
        from app.knowledge.development import checked_records

        checked_records(stage)
    store = Staging()
    budget = Budget()
    for item in stage.items:
        if item["reason"]:
            continue
        path = store.staged(item["key"])
        if not path.is_file() or path.stat().st_size != item["size"]:
            raise ValueError("file")
        with path.open("rb") as src:
            data = budget.read(src)
        if len(data) != item["size"] or sha256(data).hexdigest() != item["digest"]:
            raise ValueError("digest")
