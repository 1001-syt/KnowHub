"""Order facts by business or provider time. Ingestion times only describe coverage."""

import re
from collections import defaultdict
from datetime import date, datetime

from app.db.models import Chunk, Document, DocumentVersion, Project, SourceHit
from app.knowledge.development import checked_records
from app.knowledge.record_read import stage_for
from app.knowledge.search import scoped
from app.knowledge.source_query import visible
from sqlalchemy import select

DATE = re.compile(r"(?<!\d)(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})日?(?!\d)")
STATUS = re.compile(
    r"计划|预计|预定|延期|完成|已启动|上线|发布|取消|进行中|变更|替换|取代|改为|\breplace(?:d)?\b|\breleased\b",
    re.IGNORECASE,
)
PLAN = re.compile("计划|预计|预定")
LABELS = {
    "issue.open": "问题创建",
    "issue.closed": "问题关闭",
    "issue.reopened": "问题重新打开",
    "merged": "合并",
    "commit": "提交",
    "plan": "计划",
    "change": "文档变更",
}
PROGRESS = re.compile(
    "时间线|项目进展|项目进度|最新进展|最新变更|近期进展|研发进展|进度如何|进展如何|timeline",
    re.IGNORECASE,
)


def notes(text):
    for index, line in enumerate(text.splitlines()):
        line = line.strip()
        if (
            len(line) > 1000
            or not STATUS.search(line)
            or "?" in line
            or "？" in line
            or line.startswith("#")
        ):
            continue
        dates = DATE.findall(line)
        at = None
        if len(dates) == 1:
            try:
                at = date(*map(int, dates[0])).isoformat()
            except ValueError:
                pass
        yield index, {"at": at, "kind": "plan" if PLAN.search(line) else "change", "text": line}


def build(s, pid, uid):
    sources = visible(s, pid, uid)
    revision = s.get(Project, pid).revision
    events, undated, coverage = [], [], []
    plans = defaultdict(set)
    cutoffs = []

    def add(item):
        (events if item["at"] else undated).append(item)
        if item["kind"] == "plan" and item["at"]:
            subject = re.sub(r"[\W_]+", "", DATE.sub("", item["text"])).casefold()
            plans[subject].add(item["at"])

    for rid, source in sources.items():
        stage = stage_for(s, rid)
        observed = stage.created_at.isoformat() + "Z"
        cutoffs.append(observed)
        if not (stage.remote or {}).get("development"):
            continue
        since, until = stage.remote["scope"][-2:]
        coverage.append(
            {
                "name": source["name"],
                "snapshot_id": rid,
                "since": since,
                "until": min(until, observed[:10]),
                "observed": observed,
            }
        )
        for pos, record in enumerate(checked_records(stage)):
            if record["kind"] == "issue":
                changes = [(e["at"], "issue." + e["state"]) for e in record["events"]]
            elif record["kind"] == "commit":
                changes = [(record["at"], "commit")]
            elif record["state"] == "merged":
                changes = [(record["merged_at"], "merged")]
            else:
                continue
            for at, kind in changes:
                if since <= at[:10] <= until:
                    add(
                        {
                            "at": at,
                            "kind": kind,
                            "path": record["repository"],
                            "text": record["title"][:500],
                            "source_id": stage.source_id,
                            "snapshot_id": rid,
                            "position": pos,
                            "url": record["url"],
                            "key": record["key"],
                        }
                    )

    stmt = scoped(select(Document.path, DocumentVersion.published_at, Chunk), uid, pid, revision)
    for path, published, chunk in s.execute(stmt.order_by(Document.path, Chunk.position)):
        cutoffs.append(published.isoformat() + "Z")
        for _, note in notes(chunk.body):
            add({**note, "path": path, "version_id": chunk.version_id, "position": chunk.position})

    hits = select(SourceHit).where(
        SourceHit.snapshot_id.in_(list(sources)), SourceHit.kind == "document"
    )
    for hit in s.scalars(hits.order_by(SourceHit.path, SourceHit.first)):
        for offset, note in notes(hit.body):
            add(
                {
                    **note,
                    "path": hit.path,
                    "snapshot_id": hit.snapshot_id,
                    "version_id": hit.version_id,
                    "line": hit.first + offset,
                }
            )

    events.sort(
        key=lambda e: (
            datetime.fromisoformat(e["at"].rstrip("Z")),
            e["kind"],
            e["path"],
            e.get("key", ""),
        )
    )
    conflicts = [sorted(values) for values in plans.values() if len(values) > 1]
    return {
        "cutoff": max(cutoffs, default=None),
        "coverage": coverage,
        "events": events,
        "undated": undated,
        "conflicts": conflicts,
    }


def reference(s, reg, event):
    rid = event.get("snapshot_id")
    if "url" in event:
        record = checked_records(stage_for(s, rid))[event["position"]]
        return reg.offer_record(event["source_id"], rid, event["position"], record)
    if rid:
        return reg.offer_source(s, rid, event["version_id"], event["line"], event["line"])["id"]
    chunk = s.get(Chunk, (event["version_id"], event["position"]))
    return reg.offer(
        [
            {
                "version_id": chunk.version_id,
                "position": chunk.position,
                "section": chunk.section,
                "sources": chunk.sources,
            }
        ]
    )[0]["id"]


def answer(s, job, question, reg):
    if not PROGRESS.search(question):
        return None
    data = build(s, job.project_id, job.user_id)
    dated, missing = data["events"], data["undated"]
    if "最新变更" in question:
        from app.knowledge.evidence import expand

        terms = re.findall(r"[a-zA-Z]{3,}", expand(question))

        def score(item):
            return sum(word.lower() in item["text"].lower() for word in terms)

        best = max((score(e) for e in dated + missing), default=0)

        def matches(item):
            return not terms or (best and score(item) == best)

        dated = [e for e in dated if matches(e)]
        missing = [e for e in missing if matches(e)]
    chosen = dated[-20:] + missing[:10]
    if not chosen:
        return [{"text": "现有资料未说明", "refs": []}]
    summary = "资料截止 " + data["cutoff"] + "（按可见资料最近收录时间）。提交和合并不代表上线。"
    used = {e.get("snapshot_id") for e in chosen}
    for row in [r for r in data["coverage"] if r["snapshot_id"] in used][:8]:
        summary += f" {row['name']} 的研发记录范围为 {row['since']} 至 {row['until']}。"
    if data["conflicts"]:
        summary += " 相同计划存在日期冲突，无法据上传顺序判断哪项有效。"
    if len(chosen) < len(dated) + len(missing):
        summary += " 仅列部分记录，完整清单见项目时间线。"
    rows = []
    for event in chosen:
        at = event["at"] or "业务日期未说明"
        key = " #" + event["key"][:12] if "key" in event else ""
        text = f"{at} · {LABELS[event['kind']]}{key} · {event['path']} · {event['text']}"
        rows.append({"text": text, "refs": [reference(s, reg, event)]})
    rows[0]["text"] = summary + "\n" + rows[0]["text"]
    return rows
