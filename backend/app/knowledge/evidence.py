"""Bound the serialized evidence array in UTF-8 bytes, keeping complete chunks."""

import json
import re

from app.db.models import Chunk, Document
from app.knowledge.search import scoped, search
from sqlalchemy import select, tuple_

# General bilingual technical vocabulary. No answer keys or document paths.
VOCAB = {
    "数据库": "database",
    "校验": "validation",
    "数据模型": "models",
    "依赖": "dependencies",
    "生产": "production",
    "构建": "build built",
    "提供": "served",
    "远程": "remote",
    "最新": "latest",
    "前端": "frontend",
    "后端": "backend",
    "网页": "frontend",
    "容器": "docker",
    "主机": "host",
    "本地": "local",
    "开发": "development",
    "服务器": "server",
    "启动": "start",
    "接口": "api",
    "交互": "interactive",
    "文档": "docs",
    "包管理器": "package",
    "运行": "run",
    "目录": "directory",
    "配置": "configuration",
    "部署": "deployment",
    "贡献": "contributing",
    "邮件": "email",
    "测试": "testing",
    "变更": "changes",
    "连接": "connection",
}


def expand(query):
    words = [v for k, v in VOCAB.items() if k in query]
    return (
        " ".join([*words, query])[:256]
        if words and re.search(r"[a-zA-Z]", query) is None
        else " ".join([query, *words])[:256]
    )


def retrieve(s, uid, pid, revision, query, budget=24000):
    result = search(s, uid, pid, revision, expand(query), 20)
    direct = [(h["version_id"], h["position"]) for h in result["hits"]]
    if not direct or budget < 2:
        return []
    # Give direct matches priority over neighbours. Re-read under the same scope.
    order = dict.fromkeys(direct + [(v, p + d) for v, p in direct for d in (-1, 1)])
    fields = select(
        Document.path, Chunk.version_id, Chunk.position, Chunk.section, Chunk.sources, Chunk.body
    )
    stmt = scoped(fields, uid, pid, result["revision"]).where(
        tuple_(Chunk.version_id, Chunk.position).in_(order)
    )
    rows = {(r.version_id, r.position): dict(r) for r in s.execute(stmt).mappings()}
    evidence = []
    remaining = budget - 2
    for key in order:
        if key not in rows:
            continue
        item = rows[key]
        cost = len(json.dumps(item, ensure_ascii=False).encode()) + (2 if evidence else 0)
        if cost <= remaining:
            evidence.append(item)
            remaining -= cost
    return evidence
