"""Read-only provider boundary. Never follow URLs supplied by a repository."""

import json
import os
import re
import ssl
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote

import httpx

from app.api.models import cipher
from app.knowledge.paths import paths

APIS = {"github": "https://api.github.com", "gitlab": "https://gitlab.com/api/v4"}


@lru_cache(maxsize=1)
def tls():
    return ssl.create_default_context()


class RemoteError(Exception):
    pass


def approved(kind, address):
    return address == APIS.get(kind) and address in os.getenv("KH_REPOSITORY_APIS", "").split(",")


def validate(kind, row):
    parts = row.repository.split("/")
    if (
        not approved(kind, row.address)
        or len(parts) < 2
        or (kind == "github" and len(parts) != 2)
        or any(not re.fullmatch(r"[\w.-]+", part) or part in (".", "..") for part in parts)
    ):
        raise ValueError("repository")
    for item in (row.branch, row.scope):
        if item and paths([item])[0] != item:
            raise ValueError("path")


def encrypt(row, token):
    if token and not re.fullmatch(r"[!-~]+", token):
        raise ValueError("credential")
    return (
        cipher().encrypt(f"repo:{row.source_id}:{row.address}:{token}".encode()).decode()
        if token
        else ""
    )


def token_for(row):
    if not row.encrypted:
        return ""
    raw = cipher().decrypt(row.encrypted.encode()).decode()
    prefix = f"repo:{row.source_id}:{row.address}:"
    if not raw.startswith(prefix):
        raise ValueError("credential")
    return raw[len(prefix) :]


@dataclass(frozen=True)
class Pin:
    repository_id: str
    branch: str
    sha: str
    tree: str


class Provider:
    def __init__(self, kind, row):
        validate(kind, row)
        self.kind, self.row = kind, row
        self.root = row.address + (
            "/repos/" + quote(row.repository)
            if kind == "github"
            else "/projects/" + quote(row.repository, safe="")
        )

    before_request = None

    def get(self, path="", *, params=None, limit=1048576):
        if self.before_request:
            self.before_request()
        token = token_for(self.row)
        headers = {}
        if token:
            headers = (
                {"Authorization": "Bearer " + token}
                if self.kind == "github"
                else {"PRIVATE-TOKEN": token}
            )
        if path.startswith("/git/blobs/"):
            headers["Accept"] = "application/vnd.github.raw+json"
        try:
            with httpx.stream(
                "GET",
                self.root + path,
                params=params,
                headers=headers,
                follow_redirects=False,
                trust_env=False,
                verify=tls(),
                timeout=8,
            ) as r:
                if r.status_code == 429 or (
                    r.status_code == 403
                    and (
                        "retry-after" in r.headers or r.headers.get("x-ratelimit-remaining") == "0"
                    )
                ):
                    from email.utils import parsedate_to_datetime
                    from time import time

                    hint = r.headers.get("retry-after", "")
                    reset = r.headers.get("x-ratelimit-reset", "")
                    delay = 60
                    if hint.isdigit():
                        delay = int(hint)
                    elif hint:
                        delay = int(parsedate_to_datetime(hint).timestamp() - time()) + 1
                    elif reset.isdigit():
                        delay = int(reset) - int(time()) + 1
                    err = RemoteError("limited")
                    err.delay = delay
                    raise err
                if r.status_code != 200:
                    raise RemoteError(
                        "denied" if r.status_code in (401, 403, 404) else "unavailable"
                    )
                data = bytearray()
                for chunk in r.iter_bytes():
                    if len(data) + len(chunk) > limit:
                        raise RemoteError("size")
                    data.extend(chunk)
                return bytes(data), r.headers
        except httpx.HTTPError:
            raise RemoteError("unavailable") from None

    def metadata(self):
        info = json.loads(self.get()[0])
        if not isinstance(info, dict) or type(info.get("id")) is not int:
            raise RemoteError("invalid")
        if self.row.remote_id and str(info["id"]) != self.row.remote_id:
            raise RemoteError("identity")
        return info

    def pin(self):
        from app.knowledge.source_versions import commit_id

        info = self.metadata()
        branch = self.row.branch or info.get("default_branch")
        if not isinstance(branch, str) or not branch or len(branch) > 255:
            raise RemoteError("branch")
        try:
            paths([branch])
            if self.kind == "gitlab":
                raw = self.get("/repository/branches/" + quote(branch, safe=""))[0]
                sha = commit_id(self.kind, json.loads(raw)["commit"]["id"])
                return Pin(str(info["id"]), branch, sha, sha)
            raw = self.get("/branches/" + quote(branch, safe=""))[0]
            commit = json.loads(raw)["commit"]
            sha = commit_id(self.kind, commit["sha"])
            tree = commit_id(self.kind, commit["commit"]["tree"]["sha"])
            return Pin(str(info["id"]), branch, sha, tree)
        except RemoteError as exc:
            if str(exc) != "denied":
                raise
            raise RemoteError("branch") from None
        except (KeyError, TypeError, ValueError):
            raise RemoteError("branch") from None

    def github_tree(self, pin):
        pending = [("", pin.tree, True)]
        while pending:
            prefix, sha, recursive = pending.pop()
            raw, _ = self.get(
                "/git/trees/" + sha,
                params={"recursive": 1} if recursive else None,
                limit=8 * 1024**2,
            )
            tree = json.loads(raw)
            if tree.get("sha") != sha or not isinstance(tree.get("tree"), list):
                raise RemoteError("incomplete")
            if tree.get("truncated") is not False:
                if not recursive or tree.get("truncated") is not True:
                    raise RemoteError("incomplete")
                pending.append(("", sha, False))
                continue
            for entry in tree["tree"]:
                name = prefix + entry["path"]
                if not recursive and entry["type"] == "tree":
                    pending.append((name + "/", entry["sha"], False))
                yield name, entry["mode"], entry["type"], entry["sha"]

    def gitlab_tree(self, pin):
        count = 0
        for page in range(1, 202):
            raw, headers = self.get(
                "/repository/tree",
                params={"ref": pin.sha, "recursive": "true", "page": page, "per_page": 100},
            )
            entries = json.loads(raw)
            if not isinstance(entries, list) or headers.get("x-page", str(page)) != str(page):
                raise RemoteError("incomplete")
            for item in entries:
                count += 1
                yield item["path"], item["mode"], item["type"], item["id"]
            nxt = headers.get("x-next-page")
            if nxt and nxt != str(page + 1):
                raise RemoteError("incomplete")
            if (
                nxt
                or 'rel="next"' in headers.get("link", "")
                or (nxt is None and len(entries) == 100)
            ):
                if not entries:
                    raise RemoteError("incomplete")
                continue
            if (
                int(headers.get("x-total", count)) != count
                or int(headers.get("x-total-pages", page)) != page
            ):
                raise RemoteError("incomplete")
            return
        raise RemoteError("incomplete")

    def blob(self, sha, limit):
        if self.kind == "gitlab":
            return self.get("/repository/blobs/" + sha + "/raw", limit=limit)[0]
        return self.get("/git/blobs/" + sha, limit=limit)[0]

    def stage(self, pin, store, cleanup, cache=None):
        from app.knowledge.project_files import (
            FILE_BYTES,
            FILE_COUNT,
            TOTAL_BYTES,
            classify_name,
            exclusion,
            project_paths,
        )
        from app.knowledge.source_versions import commit_id, read_version
        from app.knowledge.staging import stage_file

        files = {}
        seen = set()
        modes = {
            "040000": "tree",
            "100644": "blob",
            "100755": "blob",
            "120000": "blob",
            "160000": "commit",
        }
        tree = self.github_tree if self.kind == "github" else self.gitlab_tree
        for path, mode, kind, sha in tree(pin):
            if (
                path in seen
                or paths([path])[0] != path
                or modes.get(mode) != kind
                or len(seen) >= 20000
            ):
                raise RemoteError("incomplete")
            seen.add(path)
            sha = commit_id(self.kind, sha)
            if kind != "tree" and (not self.row.scope or path.startswith(self.row.scope + "/")):
                files[path] = mode, sha
        if len(files) > FILE_COUNT:
            raise RemoteError("file_count")
        rows = []
        remaining = TOTAL_BYTES
        for path in project_paths(sorted(files)):
            mode, sha = files[path]
            reason = {"120000": "symlink", "160000": "submodule"}.get(mode) or exclusion(path)
            if not reason and classify_name(path) == "unsupported":
                reason = "unsupported"
            if not reason:
                data = (
                    read_version(cache[sha])
                    if cache and sha in cache
                    else self.blob(sha, min(FILE_BYTES, remaining))
                )
                if len(data) > remaining:
                    raise RemoteError("size")
                remaining -= len(data)
                if data.startswith(b"version https://git-lfs.github.com/spec/v1"):
                    reason = "lfs"
            if reason:
                row = {
                    "path": path,
                    "reason": reason,
                    "size": 0,
                    "digest": None,
                    "category": classify_name(path),
                }
            else:
                row = stage_file(store, cleanup, path, data)
            rows.append(dict(row, blob=sha))
        return rows
