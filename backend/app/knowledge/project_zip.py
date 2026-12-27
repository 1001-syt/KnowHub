"""Read bounded ZIP entries as streams. No extract(), filesystem paths or recursion."""

import stat
import struct
import zipfile
import zlib

from app.knowledge.paths import paths
from app.knowledge.project_files import (
    FILE_BYTES,
    FILE_COUNT,
    TOTAL_BYTES,
    Budget,
    exclusion,
    project_paths,
)
from app.knowledge.staging import stage_file
from starlette.datastructures import UploadFile

MAX_RATIO = 100
ARCHIVES = (
    ".zip",
    ".jar",
    ".war",
    ".apk",
    ".whl",
    ".tar",
    ".tgz",
    ".gz",
    ".xz",
    ".bz2",
    ".rar",
    ".7z",
    ".zst",
    ".tar.gz",
)
MAGIC = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"Rar!\x1a",
    b"7z\xbc\xaf\x27\x1c",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"\x28\xb5\x2f\xfd",
)


def check_index(stream):
    # Bound the central directory before ZipFile builds an object per entry.
    size = stream.seek(0, 2)
    if size > TOTAL_BYTES + 1024**2:
        raise ValueError("total_size")
    stream.seek(max(0, size - 65557))
    end = stream.read()
    offset = end.rfind(b"PK\x05\x06")
    if offset < 0 or len(end) - offset < 22:
        raise ValueError("zip_error")
    _, disk, start, count, entries, length, position, comment = struct.unpack_from(
        "<4s4H2IH", end, offset
    )
    if (
        disk
        or start
        or count != entries
        or length > 4 * 1024**2
        or position + length + 22 + comment != size
    ):
        raise ValueError("zip_error")
    if entries > FILE_COUNT * 2:
        raise ValueError("file_count")
    stream.seek(position)
    for _ in range(entries):
        header = stream.read(46)
        if len(header) != 46 or header[:4] != b"PK\x01\x02":
            raise ValueError("zip_error")
        stream.seek(sum(struct.unpack_from("<HHH", header, 28)), 1)
    if stream.tell() != position + length:
        raise ValueError("zip_error")
    return entries


def checked_entries(archive, root, stream):
    if root and (paths([root])[0] != root or "/" in root or exclusion(root + "/file")):
        raise ValueError("zip_error")
    names = []
    entries = []
    folders = []
    total = 0
    for item in archive.infolist():
        name = item.orig_filename.replace("\\", "/")
        if item.header_offset < 0:
            raise ValueError("zip_error")
        stream.seek(item.header_offset)
        local = stream.read(30)
        if (
            len(local) != 30
            or local[:4] != b"PK\x03\x04"
            or struct.unpack_from("<HH", local, 6) != (item.flag_bits, item.compress_type)
        ):
            raise ValueError("zip_error")
        if not item.flag_bits & 8 and struct.unpack_from("<III", local, 14) != (
            item.CRC,
            item.compress_size,
            item.file_size,
        ):
            raise ValueError("zip_error")
        if item.compress_type == zipfile.ZIP_STORED and item.compress_size != item.file_size:
            raise ValueError("zip_error")
        is_dir = item.is_dir()
        mode = stat.S_IFMT(item.external_attr >> 16)
        if (
            mode not in (0, stat.S_IFDIR if is_dir else stat.S_IFREG)
            or item.external_attr & 0x400
            or item.flag_bits & 0x41
            or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or item.file_size > MAX_RATIO * max(1, item.compress_size)
        ):
            raise ValueError("zip_error")
        if is_dir:
            if item.file_size or archive.read(item):
                raise ValueError("zip_error")
            folders.append(name[:-1])
            continue
        if item.file_size > FILE_BYTES:
            raise ValueError("file_size")
        total += item.file_size
        if total > TOTAL_BYTES:
            raise ValueError("total_size")
        if name.lower().endswith(ARCHIVES):
            raise ValueError("zip_error")
        names.append(name)
        entries.append(item)
    if not names:
        raise ValueError("zip_error")
    if len(names) > FILE_COUNT:
        raise ValueError("file_count")
    folders = paths(folders)
    names = project_paths(names)
    unique = set(names)
    for folder in folders:
        if root and folder != root and not folder.startswith(root + "/"):
            raise ValueError("zip_error")
        parts = folder.split("/")
        if any("/".join(parts[: i + 1]) in unique for i in range(len(parts))):
            raise ValueError("zip_error")
    return zip(paths(names, root), entries, strict=True)


def unpack(stream, store, cleanup, root=""):
    try:
        expected = check_index(stream)
        budget = Budget()
        rows = []
        with zipfile.ZipFile(stream) as archive:
            if len(archive.infolist()) != expected:
                raise ValueError("zip_error")
            for path, item in checked_entries(archive, root, stream):
                with archive.open(item) as src:
                    data = budget.read(src)
                if (
                    len(data) != item.file_size
                    or data.startswith(MAGIC)
                    or data[257:262] == b"ustar"
                ):
                    raise ValueError("zip_error")
                rows.append(stage_file(store, cleanup, path, data))
        return rows
    except ValueError as exc:
        if str(exc) in ("file_size", "file_count", "total_size"):
            raise
        raise ValueError("zip_error") from None
    except (
        zipfile.BadZipFile,
        NotImplementedError,
        RuntimeError,
        EOFError,
        zlib.error,
        struct.error,
        OverflowError,
    ):
        raise ValueError("zip_error") from None


def zip_upload(form, store, cleanup):
    if (
        set(form) - {"archive", "root"}
        or len(form.getlist("archive")) != 1
        or len(form.getlist("root")) > 1
        or not isinstance(form.get("root", ""), str)
        or not isinstance(form["archive"], UploadFile)
    ):
        raise ValueError("manifest")
    return unpack(form["archive"].file, store, cleanup, form.get("root", ""))
