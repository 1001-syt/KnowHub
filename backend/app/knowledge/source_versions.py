"""Private source originals. Only numeric identities address the version tree."""

import re
from hashlib import sha256

from app.db.models import FileVersion, Source
from app.domain.sources import find_path, register_path
from app.knowledge.project_files import FILE_BYTES
from app.knowledge.staging import Staging
from app.knowledge.storage import Storage


def commit_id(kind, value):
    if kind in ("github", "gitlab"):
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", value
        ):
            raise ValueError("full commit required")
        return value.lower()
    if value is not None:
        raise ValueError("unexpected commit")
    return None


def checked(version, data):
    if len(data) != version.size or sha256(data).hexdigest() != version.digest:
        raise ValueError("invalid original")
    return data


class Originals(Storage):
    def _version(self, sid, path_id, vid):
        if any(type(i) is not int or i < 1 for i in (sid, path_id, vid)):
            raise ValueError("invalid id")
        return self._path("versions", "sources", str(sid), str(path_id), str(vid))

    def save(self, version, data):
        # Link a private copy. The preview key must never alias the immutable inode.
        key = self.key()
        with self.writer(key) as target:
            target.write(checked(version, data))
        try:
            self.publish(key, version.source_id, version.path_id, version.id)
        finally:
            self.staged(key).unlink()


def read_version(version):
    return checked(version, Originals().read(version.source_id, version.path_id, version.id))


def archive(s, stage, item, commit=None):
    source = s.get(Source, stage.source_id, with_for_update=True)
    if (
        not source
        or not source.enabled
        or source.project_id != stage.project_id
        or stage.state != "confirmed"
        or item["reason"]
        or item not in stage.items
    ):
        raise ValueError("unconfirmed original")
    sha = commit_id(source.kind, commit)
    with Staging().staged(item["key"]).open("rb") as stream:
        data = stream.read(FILE_BYTES + 1)
    if len(data) > FILE_BYTES:
        raise ValueError("file_size")
    pid, sid, path = stage.project_id, source.id, item["path"]
    version = FileVersion(
        source_id=sid,
        stage_id=stage.id,
        path_id=find_path(s, pid, sid, path) or register_path(s, pid, sid, path),
        category=item["category"],
        size=item["size"],
        digest=item["digest"],
        commit_sha=sha,
    )
    checked(version, data)
    if version.category in ("dependency", "deployment"):
        from app.knowledge.static_facts import extract

        version.facts = extract(path, data)
    s.add(version)
    s.flush()
    Originals().save(version, data)
    return version
