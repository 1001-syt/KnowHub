"""One private volume. Link only closed, complete staged files, never overwrite."""

import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


class Storage:
    def __init__(self, root=None):
        self.root = Path(root or os.environ["KH_DOCUMENT_ROOT"]).resolve()

    @staticmethod
    def key():
        return uuid4().hex

    def _path(self, *parts):
        path = self.root.joinpath(*parts)
        if path.resolve() != path:
            raise ValueError("unsafe storage path")
        return path

    def staged(self, key):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("invalid key")
        return self._path("stage", key)

    @contextmanager
    def writer(self, key):
        path = self.staged(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            try:
                yield f
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                f.close()
                path.unlink(missing_ok=True)
                raise

    def _version(self, pid, did, vid):
        if any(type(i) is not int or i < 1 for i in (pid, did, vid)):
            raise ValueError("invalid id")
        return self._path("versions", str(pid), str(did), str(vid))

    def publish(self, key, pid, did, vid):
        target = self._version(pid, did, vid)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(self.staged(key), target)

    def read(self, pid, did, vid):
        return self._version(pid, did, vid).read_bytes()
