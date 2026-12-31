"""Preserve independently supported status claims during model publication."""

import re

from app.db.models import Chunk, Evidence
from sqlalchemy import select

STATUS = {
    "开发": r"已完成开发|开发已完成|开发完成",
    "上线": r"已上线|已正式上线|上线完成",
    "发布": r"已发布|发布完成",
}


def separate(s, row, verified):
    if not row["refs"] or not any(re.search(pattern, row["text"]) for pattern in STATUS.values()):
        return [row]
    originals = {}
    for key in row["refs"]:
        ref = verified[key]
        if isinstance(ref, Evidence):
            originals[key] = s.scalar(
                select(Chunk.body).filter_by(version_id=ref.version_id, position=ref.position)
            )
    if not originals:
        return [row]
    result = []
    subject = ""
    for clause in re.split(r"[，。；、,;\n]+|并且|以及|并(?=已)", row["text"]):
        clause = clause.strip()
        if not clause:
            continue
        status = next((k for k, v in STATUS.items() if re.search(v, clause)), None)
        if not status:
            refs = [k for k, v in originals.items() if clause in v]
            result.append({"text": clause if refs else "该项未核实", "refs": refs})
            continue
        prefix, tail = re.split(STATUS[status], clause, maxsplit=1)
        subject = prefix.strip() or subject
        refs = [
            key
            for key, body in originals.items()
            if any(
                subject in line
                and tail.strip() in line
                and re.search(STATUS[status], line)
                and not re.search("预计|计划|待定|是否|尚未|未上线|取消|[?？]", line)
                for line in body.splitlines()
            )
        ]
        result.append({"text": clause if refs else status + "状态未核实", "refs": refs})
    return result
