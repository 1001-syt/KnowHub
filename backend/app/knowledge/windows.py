"""Round-robin reading for compound implementation questions."""

import json
import time

from app.knowledge import catalog, reading, source_search
from fastapi import HTTPException

CALLS = 4


def read(s, pid, uid, items, parts, guard):
    deadline = time.monotonic() + 90
    remaining = 32768
    spans = {}
    pending = []
    results = {}
    for i, part in enumerate(parts):
        if part["kind"] != "code":
            continue
        guard()
        topic = part["focus"]["topic"]
        refs = []
        results[i] = {"kind": "location", "text": "未核实：缺少完整实现或结论。", "refs": refs}
        hits = source_search.search(s, pid, uid, topic)["hits"] if topic else []
        definitions = [h for h in hits if h["kind"] == "definition" and h["symbol"] == topic]
        if len(definitions) > 1:
            results[i]["text"] = "请问要查哪个文件中的同名实现？"
            continue
        for h in definitions or hits:
            key = f"f{h['version_id']}"
            r = items.get(key)
            if not r or r["kind"] != "code" or h["kind"] not in ("definition", "text", "chunk"):
                continue
            if r["status"] and not catalog.active(r):
                continue
            pending.append((i, key, h, h["first"]))
            break

    calls = 0
    while pending and calls < CALLS and time.monotonic() < deadline:
        i, key, hit, first = pending.pop(0)
        last = min(hit["last"], first + (11 if first == hit["first"] else 59))
        identity = reading.identity(hit)
        gaps = reading.missing(identity, first, last, spans)
        if not gaps:
            continue
        a, b = gaps[0]
        guard()
        from app.jobs.failures import Failure
        from app.knowledge.source_query import visible

        if visible(s, pid, uid).get(hit["snapshot_id"], {}).get("source_id") != hit["source_id"]:
            raise Failure("access_changed")
        calls += 1
        try:
            ref = catalog.read(s, pid, items, {"key": key, "first": a, "last": b})
        except HTTPException as exc:
            if exc.status_code != 422:
                raise
            continue
        size = len(json.dumps(ref["text"], ensure_ascii=False).encode())
        reserve = sum(start == h["first"] for _, _, h, start in pending) * 4096
        if size > remaining - min(remaining // 2, reserve) or time.monotonic() >= deadline:
            continue
        remaining -= size
        spans[(*identity, a, b)] = True
        result = results[i]
        result["refs"].append(ref)
        body = "".join(r["text"] for r in result["refs"])
        if b < hit["last"]:
            pending.append((i, key, hit, b + 1))
        elif (
            not reading.unresolved(parts[i]["question"], [body])
            and parts[i]["focus"]["topic"] in body
        ):
            result.update(kind="code", text="实现原文\n" + body)
    return results
