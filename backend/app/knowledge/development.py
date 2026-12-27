"""Bounded read-only repository history. Store only sanitized evidence with the snapshot."""

import json
from datetime import UTC, datetime
from itertools import chain
from urllib.parse import quote

from app.knowledge.paths import paths
from app.knowledge.project_diff import fingerprint
from app.knowledge.sensitive import detect
from app.knowledge.source_versions import commit_id
from app.repositories import RemoteError


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise RemoteError("invalid")
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def pages(provider, path, params, *, sha=None):
    count = 0
    for page in range(1, 12):
        raw, headers = provider.get(
            path, params={**params, "page": page, "per_page": 100}, limit=4 * 1024**2
        )
        rows = json.loads(raw)
        if sha:
            if rows["sha"] != sha:
                raise RemoteError("identity")
            rows = rows["files"]
        if not isinstance(rows, list) or headers.get("x-page", str(page)) != str(page):
            raise RemoteError("incomplete")
        count += len(rows)
        if count > 1000:
            raise RemoteError("size")
        yield from rows
        nxt = headers.get("x-next-page")
        if nxt and nxt != str(page + 1):
            raise RemoteError("incomplete")
        if nxt or 'rel="next"' in headers.get("link", "") or (nxt is None and len(rows) == 100):
            if not rows:
                raise RemoteError("incomplete")
            continue
        if (
            int(headers.get("x-total", count)) != count
            or int(headers.get("x-total-pages", page)) != page
        ):
            raise RemoteError("incomplete")
        return
    raise RemoteError("incomplete")


def changed_files(provider, sha):
    gh = provider.kind == "github"
    path = "/commits/" + sha if gh else "/repository/commits/" + sha + "/diff"
    result = set()
    for diff in pages(provider, path, {}, sha=sha if gh else None):
        for key in ("filename", "previous_filename") if gh else ("old_path", "new_path"):
            name = diff.get(key)
            if name and (not provider.row.scope or name.startswith(provider.row.scope + "/")):
                result.add(paths([name])[0])
    return sorted(result)


def commits(provider, pin, base):
    gh = provider.kind == "github"
    row = provider.row
    params = {
        "sha" if gh else "ref_name": pin.sha,
        "since": row.since + "T00:00:00Z",
        "until": row.until + "T23:59:59Z",
    }
    if row.scope:
        params["path"] = row.scope
    seen = set()
    for item in pages(provider, "/commits" if gh else "/repository/commits", params):
        sha = commit_id(provider.kind, item["sha" if gh else "id"])
        if sha in seen:
            continue
        seen.add(sha)
        at = timestamp(item["commit"]["committer"]["date"] if gh else item["committed_date"])
        if not row.since <= at[:10] <= row.until:
            continue
        files = changed_files(provider, sha)
        if row.scope and not files:
            continue
        message = item["commit"]["message"] if gh else item["title"]
        yield {
            "kind": "commit",
            "key": sha,
            "title": message.partition("\n")[0],
            "at": at,
            "files": files,
            "state": "committed",
            "url": base + "commit/" + sha,
        }


def ticket(item, gh):
    number = item["number" if gh else "iid"]
    if type(number) is not int or number < 1:
        raise RemoteError("invalid")
    return {
        "key": str(number),
        "title": item["title"],
        "body": item["body" if gh else "description"] or "",
        "created": timestamp(item["created_at"]),
        "at": timestamp(item["updated_at"]),
    }


def issues(provider, base):
    row = provider.row
    if row.scope:
        return
    gh = provider.kind == "github"
    params = (
        {"state": "all", "since": row.since + "T00:00:00Z"}
        if gh
        else {"scope": "all", "updated_after": row.since + "T00:00:00Z"}
    )
    for item in pages(provider, "/issues", params):
        if "pull_request" in item or item.get("confidential"):
            continue
        entry = ticket(item, gh)
        state = {"opened": "open", "open": "open", "closed": "closed"}[item["state"]]
        if not row.since <= entry["at"][:10] <= row.until:
            continue
        path = "issues/" + entry["key"]
        changes = {(entry["created"], "open")}
        endpoint = "/" + path + ("/events" if gh else "/resource_state_events")
        for event in pages(provider, endpoint, {}):
            change = event.get("event" if gh else "state")
            if change in ("closed", "reopened"):
                at = timestamp(event["created_at"])
                if datetime.fromisoformat(at) > datetime.fromisoformat(entry["at"]):
                    raise RemoteError("incomplete")
                changes.add((at, change))
        events = [
            {"at": t, "state": v}
            for t, v in sorted(changes, key=lambda pair: (datetime.fromisoformat(pair[0]), pair[1]))
        ]
        yield dict(**entry, kind="issue", state=state, events=events, url=base + path)


def requests(provider, pin, base):
    row = provider.row
    if row.scope:
        return
    gh = provider.kind == "github"
    params = (
        {"state": "all", "base": pin.branch, "sort": "updated", "direction": "desc"}
        if gh
        else {
            "scope": "all",
            "target_branch": pin.branch,
            "updated_after": row.since + "T00:00:00Z",
        }
    )
    for item in pages(provider, "/pulls" if gh else "/merge_requests", params):
        target = item["base"]["ref"] if gh else item["target_branch"]
        if target != pin.branch:
            continue
        entry = ticket(item, gh)
        if gh and entry["at"][:10] < row.since:
            return
        merged = timestamp(item["merged_at"]) if item.get("merged_at") else None
        state = {"open": "open", "opened": "open", "closed": "closed", "merged": "merged"}[
            item["state"]
        ]
        if merged:
            if state == "open" or (not gh and state != "merged"):
                raise RemoteError("incomplete")
            state = "merged"
        elif state == "merged":
            raise RemoteError("incomplete")
        if not row.since <= (merged or entry["at"])[:10] <= row.until:
            continue
        path = ("pull/" if gh else "merge_requests/") + entry["key"]
        yield dict(
            **entry, kind="request", target=target, state=state, merged_at=merged, url=base + path
        )


def fetch(provider, pin):
    row = provider.row
    gh = provider.kind == "github"
    base = (
        ("https://github.com/" if gh else "https://gitlab.com/")
        + quote(row.repository)
        + ("/" if gh else "/-/")
    )
    records = []
    excluded = total = 0
    unique = {}
    for record in chain(
        commits(provider, pin, base), issues(provider, base), requests(provider, pin, base)
    ):
        key = record["kind"], record["key"]
        if key in unique:
            if unique[key] != fingerprint(record):
                raise RemoteError("incomplete")
            continue
        unique[key] = fingerprint(record)
        record.update(
            platform=provider.kind, repository=row.repository, repository_id=pin.repository_id
        )
        raw = json.dumps(record, ensure_ascii=False).encode()
        if detect(raw) or any(detect(v.encode()) for v in record.values() if isinstance(v, str)):
            excluded += 1
            continue
        total += len(raw)
        if total > 4 * 1024**2 or len(records) >= 1000:
            raise RemoteError("size")
        records.append(record)
    records.sort(key=lambda r: (datetime.fromisoformat(r["at"]), r["kind"], r["key"]))
    return records, {"digest": fingerprint(records), "count": len(records), "excluded": excluded}


def checked_records(stage):
    meta = (stage.remote or {}).get("development")
    if not meta:
        return []
    if (
        not isinstance(stage.records, list)
        or len(stage.records) != meta["count"]
        or fingerprint(stage.records) != meta["digest"]
    ):
        raise ValueError("changed records")
    return stage.records
