"""Read approved document versions by physical line, independently of code hits."""

import re
from hashlib import sha256

from app.db.models import DocumentVersion, FileVersion
from app.knowledge import catalog
from app.knowledge.source_versions import read_version
from app.knowledge.storage import Storage
from fastapi import HTTPException


def lines(s, pid, row):
    if "document_id" in row:
        version = s.get(DocumentVersion, row["version_id"])
        try:
            raw = Storage().read(pid, row["document_id"], version.id)
        except OSError:
            raise HTTPException(404) from None
        if sha256(raw).hexdigest() != version.digest:
            raise HTTPException(404)
    else:
        raw = read_version(s.get(FileVersion, row["version_id"]))
    return enumerate(re.split(r"\r\n?|\n", raw.decode("utf8")), 1)


ENVIRONMENTS = {
    "production": "生产",
    "prod": "生产",
    "生产": "生产",
    "test": "测试",
    "测试": "测试",
    "staging": "预发",
    "预发": "预发",
}


def environment(q):
    found = {
        v
        for k, v in ENVIRONMENTS.items()
        if re.search(r"(?<![a-z])" + k + r"(?![a-z])", q, re.IGNORECASE)
    }
    return found.pop() if len(found) == 1 else None


def configuration(q):
    return bool(
        re.search(
            r"配置|参数|[a-z_]\w*\.(?:timeout|limit)|超时(?:值|多久|多少|时间)", q, re.IGNORECASE
        )
    )


def subject(text):
    text = (
        text.casefold()
        .replace("登录", "login")
        .replace("上传", "upload")
        .replace("超时", "timeout")
    )
    return re.sub(r"配置|时间|[._\s-]", "", text)


def settings(s, pid, items, q):
    from datetime import date

    today = date.today().isoformat()
    bounds = {}
    for fact in catalog.entries(s, pid, "fact"):
        d = fact.data
        span = d["ref"]
        bounds[(span["key"], span["first"], span["last"])] = (d["start"], d["end"])
    env = environment(q)
    requested = subject(q)
    for key, row in items.items():
        if row["category"] != "document" or not row["current"] or not catalog.active(row):
            continue
        for n, line in lines(s, pid, row):
            match = re.fullmatch(
                r"\s*(production|prod|生产|test|测试|预发|staging)(?:环境)?[\s:：]*"
                r"([\w.-]+?)\s*(?:[=:：]|为|是)\s*(\d+(?:\.\d+)?|[一二三四五六七八九十百]+)"
                r"\s*(毫秒|分钟|秒|小时|ms|s|min|h|MB|GB|次|%)\s*[。;；]?\s*",
                line,
                re.IGNORECASE,
            )
            if not match:
                continue
            name, topic, value, unit = match.groups()
            name = ENVIRONMENTS[name.casefold()]
            if (env and name != env) or not subject(topic) or subject(topic) not in requested:
                continue
            ref = catalog.read(s, pid, items, {"key": key, "first": n, "last": n})
            start, end = bounds.get((key, n, n), (None, None))
            if (start and start > today) or (end and end < today):
                continue
            if start:
                ref["effective"] = start
            if end:
                ref["expires"] = end
            yield (
                f"{name} {topic} 文档记载值 {value}{unit}",
                {k: v for k, v in ref.items() if k != "uploaded_at"},
            )


def conclusion(topic, line):
    if line.lstrip().startswith(
        ("#", ">", "<!--", "问题：", "候选：", "决定：", "原因：", "现象：", "处理：")
    ) or subject(topic) not in subject(line):
        return False
    if re.match(
        r"\s*(?:production|prod|test|staging|生产|测试|预发)(?:环境)?\s*[\w.-]+\s*[=:：]\s*\d",
        line,
        re.IGNORECASE,
    ):
        return False
    if re.search(r"未确认|待定|拟议|建议|是否|[?？]|草案|未说明|待补充", line):
        return False
    return bool(
        re.search(
            r"(?:使用|启用|采用|设置为|改为|设为|选用|通过|接入(?!指南)|配置为|为|[=:：])\s*[^，。；\s]+",
            line,
        )
    )
