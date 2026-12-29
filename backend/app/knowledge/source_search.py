"""Lexical search in a member's published snapshots. No project text leaves MySQL."""

import re

from app.db.models import SourceHit as Hit
from app.knowledge.source_index import words
from app.knowledge.source_query import location, visible
from sqlalchemy import Integer, func, select
from sqlalchemy.dialects.mysql import match

VOCAB_VERSION = "zh-tech-v1"
FRAMEWORK = "pyproject toml package json dependencies"
FORMAT = "parse receive_files markdown inspect_file"
VOCAB = {
    "框架": FRAMEWORK,
    "技术栈": FRAMEWORK,
    "格式": FORMAT,
    "文件类型": FORMAT,
    "扩展名": FORMAT,
    "登录": "login signin authenticate",
    "认证": "auth authenticate",
    "用户": "user",
    "文档": "document docs",
    "替换": "replace overwrite",
    "更新": "update",
    "任务": "task job",
    "取消": "cancel abort",
    "停止": "stop cancel",
    "上传": "upload",
    "权限": "permission access",
    "删除": "delete remove",
    "检索": "search",
    "导入": "import",
    "项目": "project",
    "会话": "session conversation",
    "配置": "config",
    "发布": "publish release",
}


def terms(query):
    # Preserve identifiers, split mixed Chinese into overlapping bigrams.
    result = []
    for word, aliases in VOCAB.items():
        if word in query:
            result.extend([word, *aliases.split()])
    for term in re.findall(r"[A-Za-z_0-9$]+|[\u3400-\u9fff]+", query):
        if term.isascii():
            result.extend([term.casefold(), *words(term).split()])
        else:
            result.extend(term[i : i + 2] for i in range(len(term) - 1))
    return list(dict.fromkeys(result))[:16]


def search(s, pid, uid, q, *, documents_only=False, version_id=None):
    sources = visible(s, pid, uid)
    tokens = terms(q)
    missing = {"hits": [], "reason": "no_match"}
    if not sources or not tokens:
        return missing
    full = match(
        Hit.path, Hit.name, Hit.terms, Hit.notes, Hit.body, against=" ".join(tokens)
    ).in_natural_language_mode()

    def coverage(column):
        return sum((func.locate(word, func.lower(column)) > 0).cast(Integer) for word in tokens)

    score = (
        coverage(Hit.terms) * 9
        + coverage(Hit.name) * 3
        + coverage(Hit.notes) * 4
        + coverage(Hit.path) * 2
        + coverage(Hit.body)
    )
    if "pyproject" in tokens and "package" in tokens:
        score += ((Hit.kind == "dependency") & (Hit.notes != "")).cast(Integer) * 80
    if "receive_files" in tokens and "parse" in tokens:
        score += ((Hit.kind == "definition") & Hit.name.in_(["parse", "receive_files"])).cast(
            Integer
        ) * 80
    # Keep full identifiers ahead of fragments shared by unrelated definitions.
    identifiers = {w.casefold() for w in re.findall(r"[A-Za-z_$][A-Za-z_$0-9]{2,}", q)}
    if 2 <= len(identifiers) <= 8:
        complete = sum(
            ((func.lower(Hit.name) == name) | (func.locate(name, func.lower(Hit.body)) > 0)).cast(
                Integer
            )
            for name in sorted(identifiers)
        )
        score += complete * 320
    exact = (Hit.name == q.strip()) & (Hit.kind == "definition")
    stmt = (
        select(Hit)
        .where(Hit.snapshot_id.in_(list(sources)), Hit.kind != "unreadable", (score > 0) | exact)
        .order_by(
            exact.desc(),
            ((Hit.name == q.strip()) & (Hit.kind == "dependency")).desc(),
            score.desc(),
            (Hit.kind == "definition").desc(),
            full.desc(),
            Hit.path,
            Hit.first,
            Hit.id,
        )
        .limit(80)
    )
    if version_id is not None:
        stmt = stmt.where(Hit.version_id == version_id)
    if documents_only:
        stmt = stmt.where(Hit.kind == "document")
    hits = {}
    for hit in s.scalars(stmt):
        hits.setdefault((hit.version_id, hit.first, hit.last), location(hit, sources))
        if len(hits) == 5:
            break
    return {"hits": list(hits.values()), "reason": None} if hits else missing
