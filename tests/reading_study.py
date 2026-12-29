"""Offline replay only. Keep source bodies out of the report."""

import json
from hashlib import sha256
from pathlib import Path

from self_review import questions
from self_sample import MANIFEST


def replay(data):
    if data.keys() != MANIFEST["files"].keys() or any(
        sha256(raw).hexdigest() != MANIFEST["files"][p]["sha256"] for p, raw in data.items()
    ):
        raise ValueError("sample digest mismatch")
    rows = json.loads((Path(__file__).parent / "reports/source-retrieval.json").read_text())["rows"]
    for i, (q, row) in enumerate(zip(questions, rows, strict=True), 1):
        if row["id"] != i:
            raise ValueError("question order")
        yield q["points"], row["top5"][:5], row["sent"]


def baseline(data):
    found = []
    for points, hits, sent in replay(data):
        for p, a, b, *_ in points:

            def contains(rows, p=p, a=a, b=b):
                return any(path == p and start <= a <= b <= end for path, start, end in rows)

            found.append((any(path == p for path, *_ in hits), contains(hits), contains(sent)))
    return tuple(map(sum, zip(*found)))


def coverage(target, spans):
    key, start, end = target
    ranges = sorted((a, b) for k, a, b in spans if key == k)
    single = any(a <= start <= end <= b for a, b in ranges)
    cursor = start
    for a, b in ranges:
        if a > cursor:
            break
        cursor = max(cursor, b + 1)
    return single, cursor > end


def simulate(data, first, rest):
    total = 0
    flags = []
    for points, hits, _ in replay(data):
        spans = []
        for i, (p, a, b) in enumerate(hits):
            end = min(b, a + (rest if i else first) - 1)
            total += len(b"".join(data[p].splitlines(True)[a - 1 : end]))
            spans.append((p, a, end))
        flags.extend(coverage((p, a, b), spans) for p, a, b, *_ in points)
    return (*map(sum, zip(*flags)), total)


def trace(target, top5, initial, more, sent, cited):
    stages = {"top5": top5, "read": initial + more, "sent": sent, "citation": cited}
    gap = next((key for key, rows in stages.items() if not coverage(target, rows)[1]), None)
    return {
        "top5": top5,
        "initial": initial,
        "more": more,
        "sent": sent,
        "cited": cited,
        "gap": gap,
        "single": coverage(target, sent)[0],
        "merged": coverage(target, sent)[1],
    }


def decide(old, new, boundaries, *, signed):
    return signed and boundaries and old < new


async def measure(api, sessions, job, snapshot, mode, item, corpus):
    """One deterministic extractive reader. No rubric input to tool selection."""
    from time import perf_counter

    from app.jobs.answers import publish
    from app.jobs.source_tools import SourceTools
    from app.knowledge.citations import Registry
    from app.knowledge.reading import identity
    from app.knowledge.source_search import search

    reg = Registry(job)
    tools = SourceTools(reg, strategy=mode)
    query = item["question"]
    with sessions() as s:
        hits = search(s, 1, 1, query)["hits"]

    def span(h):
        return (identity(h), h["first"], h["last"])

    top = list(map(span, hits))
    start = perf_counter()

    def call(number, name, **args):
        with sessions.begin() as s:
            reply = tools.call(
                s,
                {
                    "version": "1",
                    "kind": "tool",
                    "run_id": job.id,
                    "attempt_id": job.attempt_id,
                    "request_id": str(number),
                    "args": {"name": name, **args},
                },
            )
        return [r for r in reply["rows"] if "id" in r]

    initial = call(1, "search_source", query=query)
    # At most one next window for each of the first three incomplete hits.
    extra = []
    calls = 1
    for r in initial:
        if calls >= 4 or tools.remaining < 1024:
            break
        if r["span"]["unread"]:
            a, b = r["span"]["unread"][0]
            calls += 1
            extra += call(calls, "read_lines", locator=r["locator"], first=a, last=min(a + 59, b))
    offered = initial + extra
    answer = []
    for r in offered:
        text = r["text"].strip()
        if text:
            answer.append({"text": text[:4000], "refs": [r["id"]]})
    with sessions.begin() as s:
        publish(s, reg.scope, reg, json.dumps(answer or [{"text": "现有资料未说明", "refs": []}]))
    ms = round((perf_counter() - start) * 1000)
    cited = []
    for paragraph in answer:
        key = paragraph["refs"][0]
        ref = (await api("GET", "/api/jobs/references/" + key, 1)).json()
        binding = reg.items[key]
        assert ref["snapshot_id"] == snapshot and ref["version"] == binding["version_id"]
        a, b = ref["first"], ref["last"]
        assert ref["text"].encode() == b"".join(corpus[ref["path"]].splitlines(True)[a - 1 : b])
        assert paragraph["text"] in ref["text"]
        cited.append(span(binding))
    head = [span(reg.items[r["id"]]) for r in initial]
    more = [span(reg.items[r["id"]]) for r in extra]
    points = []
    for path, a, b, anchor, _ in item["points"]:
        assert anchor in b"".join(corpus[path].splitlines(True)[a - 1 : b]).decode()
        version = next((identity(h) for h in hits if h["path"] == path), None)
        target = version, a, b
        report = trace(target, top, head, more, head + more, cited)
        points.append(
            {
                "first": coverage(target, head)[0],
                "single": report["single"],
                "merged": report["merged"],
                "gap": report["gap"],
            }
        )
    # One source and snapshot per corpus. Replace internal version IDs with sample ordinals.
    ordinals = {identity(h): sorted(corpus).index(h["path"]) + 1 for h in hits}

    def safe(spans):
        return [[ordinals[k], a, b] for k, a, b in spans]

    assert 0 <= tools.remaining <= 32768 and calls <= 4
    return {
        "ms": ms,
        "bytes": sum(len(r["text"].encode()) for r in offered),
        "wire": 32768 - tools.remaining,
        "calls": calls,
        "refs": len(cited),
        "points": points,
        "top5": safe(top),
        "initial": safe(head),
        "more": safe(more),
        "sent": safe(head + more),
        "cited": safe(cited),
    }
