import codecs
import json
import os
from hashlib import sha256
from io import BytesIO


def limits():
    return (
        int(os.getenv("KH_FILE_BYTES", str(5 * 1024**2))),
        int(os.getenv("KH_FILE_COUNT", "100")),
        int(os.getenv("KH_BATCH_BYTES", str(50 * 1024**2))),
    )


def inspect_file(path, data, size, output=None):
    stream = BytesIO(data) if isinstance(data, bytes) else data
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    digest = sha256()
    error = None
    if not path.lower().endswith(".md"):
        error = "extension"
    elif size > limits()[0]:
        error = "size"
    else:
        try:
            while block := stream.read(65536):
                decoder.decode(block)
                digest.update(block)
                if output is not None:
                    output.write(block)
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            error = "encoding"
    return {
        "path": path,
        "size": size,
        "error": error,
        "digest": digest.hexdigest() if not error else None,
    }


def preview(rows, old):
    _, count, total = limits()
    error = None
    if not rows or len(rows) > count:
        error = "count"
    elif sum(r["size"] for r in rows) > total:
        error = "total"
    items = []
    for row in rows:
        path = row["path"]
        if row["error"]:
            action = "invalid"
        elif path not in old:
            action = "new"
        elif old[path] == row["digest"]:
            action = "unchanged"
        else:
            action = "replace"
        items.append(dict(row, action=action))
    retained = sorted(set(old) - {r["path"] for r in rows if not r["error"]})
    token = sha256(json.dumps([rows, old], sort_keys=True).encode()).hexdigest()
    return {"items": items, "retained": retained, "error": error, "token": token}
