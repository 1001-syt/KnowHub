"""Produce separate, line-backed statements for explicit technology questions."""

import re


def classify(kind, line, name):
    package = re.escape(name)
    if not re.search(r"(?<![\w.-])" + package + r"(?![\w.-])", line, re.IGNORECASE):
        return None
    if kind == "dependency":
        return "依赖声明"
    if kind == "chunk" and re.search(
        r"^\s*(?:(?:from|import)\s+"
        + package
        + r"\b|import\s+.*?from\s+['\"]"
        + package
        + r"['\"]|(?:const|let|var)\s+.*?require\(['\"]"
        + package
        + r"['\"]\))",
        line,
        re.IGNORECASE,
    ):
        return "源码导入"
    if (
        kind == "document"
        and re.search(
            r"(生产环境|测试环境|预发环境|production)\s*(?:已发布|已部署|正在运行|deployed)",
            line,
            re.IGNORECASE,
        )
        and not re.search(r"计划|预计|回滚|失败|未|假设|如果|[?？]", line)
    ):
        return "运行记录"


def answer(s, job, q, registry):
    from app.db.models import SourceHit
    from app.knowledge.source_query import visible
    from app.knowledge.source_read import read
    from sqlalchemy import func, select

    if not re.search("技术栈|哪些框架|框架声明|使用什么框架", q):
        return None

    snapshots = visible(s, job.project_id, job.user_id)
    if not snapshots:
        return None
    base = select(SourceHit).where(SourceHit.snapshot_id.in_(list(snapshots)))
    names = re.findall(r"[@a-zA-Z][a-zA-Z0-9_./-]*", q.lower())
    names = [x for x in names if x not in ("python", "web", "node", "js")]
    if not names:
        stmt = base.where(SourceHit.kind == "dependency", SourceHit.notes.contains("框架"))
        names = list(
            dict.fromkeys(
                h.name for h in s.scalars(stmt.order_by(SourceHit.path, SourceHit.first).limit(12))
            )
        )
    found = {}
    for name in names[:4]:
        for kind in ("dependency", "chunk", "document"):
            match = (
                func.lower(SourceHit.name) == name.lower()
                if kind == "dependency"
                else func.lower(SourceHit.body).contains(name.lower(), autoescape=True)
            )
            stmt = (
                base.where(SourceHit.kind == kind, match)
                .order_by(SourceHit.path, SourceHit.first)
                .limit(12)
            )
            for hit in s.scalars(stmt):
                params = hit.snapshot_id, hit.version_id
                try:
                    body = read(
                        s,
                        job.project_id,
                        job.user_id,
                        *params,
                        hit.first,
                        min(hit.last, hit.first + 59),
                    )["text"]
                except ValueError:
                    continue
                for n, line in enumerate(re.split(r"\r\n?|\n", body), hit.first):
                    label = classify(kind, line, name)
                    if not label or len(line) > 3500:
                        continue
                    key = (label, *params, n)
                    if key not in found and len(found) < 12:
                        ref = registry.offer_source(s, *params, n, n)
                        found[key] = {"text": label + " · " + line.strip(), "refs": [ref["id"]]}
                    break
                if len(found) >= 12:
                    return list(found.values())
    return list(found.values()) or [{"text": "现有资料未说明", "refs": []}]
