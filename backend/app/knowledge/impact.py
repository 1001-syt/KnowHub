"""Conservative change impact, exclusively within a pinned source."""

import re
from collections import defaultdict, deque

from app.db.models import SourceRequest
from app.knowledge.source_query import definitions


def affected(graph, path, first, name):
    reverse = defaultdict(list)
    direct = []
    uncertain = []
    for p, rows in graph.items():
        for e in rows:
            if (
                e["kind"] == "reference"
                and e["target"] == path
                and e["definition"] == first
                and e["symbol"] == name
            ):
                direct.append((p, e["line"]))
            elif e["kind"] == "import" and e["target"]:
                reverse[e["target"]].append((p, e["line"]))
            elif e["kind"] == "uncertain" and e["symbol"].split(".")[-1] == name:
                uncertain.append((p, e["line"]))
    for p, line in dict.fromkeys(direct):
        yield "直接引用", p, line
    queue = deque(dict.fromkeys(p for p, _ in direct if p != path))
    seen = {path, *queue}
    while queue:
        for p, line in reverse[queue.popleft()]:
            if p not in seen:
                seen.add(p)
                queue.append(p)
                yield "间接依赖", p, line
    for p, line in dict.fromkeys(uncertain):
        yield "待核实", p, line


def answer(s, job, q, reg):
    if not re.search("影响|波及|impact", q, re.IGNORECASE):
        return
    for name in re.findall(r"[A-Za-z_$][A-Za-z_$0-9]*", q)[:8]:
        hits = definitions(s, job.project_id, job.user_id, name)
        if not hits:
            continue
        if len(hits) > 1:
            hits = [h for h in hits if h["path"] in q]
            if len(hits) != 1:
                return [{"text": "请问要核对哪个来源和路径的定义？", "refs": []}]
        h = hits[0]
        rid = h["snapshot_id"]
        seal = s.get(SourceRequest, rid).seal

        def paragraph(text, p, line, rid=rid, seal=seal):
            proof = reg.offer_source(s, rid, seal["versions"][p], line, line)
            return {"text": text, "refs": [proof["id"]]}

        try:
            rows = [
                paragraph(
                    f"{name} 定义在 {h['path']}。以下仅列本来源静态线索，最多 20 条，不能覆盖所有运行时调用。",
                    h["path"],
                    h["first"],
                )
            ]
            for group, p, line in affected(seal.get("relations", {}), h["path"], h["first"], name):
                rows.append(paragraph(f"{group} · {p} 第 {line} 行", p, line))
                if len(rows) >= 21:
                    break
            return rows
        except ValueError:
            return [{"text": "现有资料未说明", "refs": []}]
