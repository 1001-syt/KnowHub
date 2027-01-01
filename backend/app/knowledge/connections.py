"""An explicit edge never grants access to either endpoint."""

from app.knowledge import catalog as kb
from fastapi import HTTPException


def connect(s, pid, uid, items, data):
    if data["left"] == data["right"]:
        raise HTTPException(422)
    for side in ("left", "right"):
        row = kb.read(s, pid, items, data[side])
        if (row["kind"] == "code") != (data[side + "_kind"] == "源码"):
            raise HTTPException(422)
    return kb.describe(kb.record(s, pid, uid, "connection", data["left"]["key"], **data))


def available(s, pid, items):
    results = []
    for edge in kb.entries(s, pid, "connection"):
        data = edge.data
        if all(data[k]["key"] in items for k in ("left", "right")):
            refs = {k: kb.read(s, pid, items, data[k]) for k in ("left", "right")}
            results.append(kb.describe(edge) | refs)
    return results
