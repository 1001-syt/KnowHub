"""Offline extraction over physical lines of a single immutable text version."""

import re

RULE = "zh-1"


def segments(key, text):
    lines = re.split(r"\r\n?|\n", text)
    start = None
    manual = False

    def emit(stop):
        if start is None:
            return
        while stop > start and not lines[stop - 1].strip():
            stop -= 1
        if start >= stop or (
            stop == start + 1
            and re.fullmatch(
                r"#*\s*(?:故障)?(?:复盘|会议纪要|研发记录|已解决工单)", lines[start].strip()
            )
        ):
            return
        pos = start
        while pos < stop:
            end = min(pos + 60, stop)
            while end > pos + 1 and len("\n".join(lines[pos:end]).encode()) > 16000:
                end -= 1
            yield {
                "ref": {"key": key, "first": pos + 1, "last": end},
                "text": "\n".join(lines[pos:end]),
                "manual": manual or pos != start or end != stop,
            }
            pos = end

    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        title = line.lstrip("# ").strip()
        continuation = re.match(
            r"续文|续上|接上|处置|处理|根因|原因|结果|后续|恢复|适用条件|现象", title
        )
        boundary = re.match(
            r"#{1,6}\s+|(?:工单(?:号)?|事件|故障|议题)\s*[#：:一二三四五六七八九十0-9A-Z]|类型[：:]",
            line,
        )
        boundary = boundary or (
            re.search(STATUS, title)
            and re.search(r"模块|20\d\d-\d\d-\d\d", title)
            and "延期讨论" not in title
        )
        unknown = re.match("无归属|其他记录|归属不明|未分类|待划分", title)
        if (
            start is None
            or unknown
            or (boundary and not continuation)
            or (
                not lines[i - 1].strip()
                and not continuation
                and not lines[start].startswith("#")
                and not re.match("工单|事件|议题", lines[start])
            )
        ):
            yield from emit(i)
            start = i
            manual = bool(
                unknown
                or (continuation and not boundary and i == 0 and not title.startswith("现象"))
            )
    yield from emit(len(lines))


def capture(row, field, pattern):
    if field in row["values"]:
        return
    match = re.search(pattern, row["text"], re.MULTILINE)
    if match and (value := match[1].strip(" ：:，,。；;")):
        line = row["ref"]["first"] + row["text"][: match.start(1)].count("\n")
        row["values"][field] = value
        row["proof"][field] = {"key": row["ref"]["key"], "first": line, "last": line}


def incident(row):
    phrase = r"([^，,。；;\n]+)"
    for field, pattern in {
        "condition": r"(?:适用条件|条件)[：:]",
        "symptom": r"(?:现象[：:]|出现了?|用户反馈|用户报告|发生了?)",
        "cause": r"^(?:根因|原因)[：:]",
        "fix": r"(?:处置[：:]|处理[：:]|采取了?|通过|处理方式是)",
        "result": r"(?:结果[：:]|随后|最终)",
        "sequence": r"(?:经过|事件经过)[：:]",
        "module": r"模块[：:]",
        "alias": r"(?:别名|操作说明)[：:]",
        "operation": r"操作[：:]",
    }.items():
        capture(row, field, pattern + phrase)
    capture(row, "condition", r"((?:生产|测试|预发)(?:环境)?(?:高峰期|低峰期)?)")
    capture(row, "symptom", r"([\w.-]{1,20}(?:超时|失败|报错|异常|不可用))")
    capture(
        row,
        "cause",
        r"(?<!未)(?<!不)(?:确认|查明|定位到)(?:故障)?(?:根因|原因)(?:是|为|在于)?" + phrase,
    )
    capture(row, "sequence", r"([^。\n]*后(?:超时|出现|失败)[^。\n]*)")
    capture(row, "fix", r"((?:重启|扩容|回滚|修复|切换|更新)[^，。；\n]+?)(?:后|，|。|$)")
    capture(row, "result", r"((?:已|未)?恢复正常|问题已解决|故障消失|已恢复|未恢复)")
    if re.search("建议|拟采取|计划采取", row["text"]) and not re.search(
        "实际采取|已采取|已执行", row["text"]
    ):
        row["values"].pop("fix", None)
        row["proof"].pop("fix", None)
    return "experience" if "symptom" in row["values"] else "note"


def extract(key, text):
    for seg in segments(key, text):
        row = dict(seg, values={}, proof={})
        if seg["manual"]:
            kind = "note"
        elif re.search("议题|问题[：:]|决定采用|延期讨论", seg["text"]):
            kind = decision(row, text)
        elif re.search(STATUS, seg["text"]) and not re.search("工单|复盘|议题", seg["text"]):
            kind = progress(row)
        elif re.search("复盘|工单|现象|故障|超时|失败|报错|异常|不可用|建议|处置", seg["text"]):
            kind = incident(row)
        else:
            continue
        row.pop("text")
        yield dict(row, kind=kind, state="pending" if kind != "note" else "incomplete", rule=RULE)


DATE = r"(20\d\d-\d\d-\d\d)"


def decision(row, text):
    phrase = r"([^，,。；;\n]+)"
    for key, prefix in {
        "question": r"(?:议题[一二三四五六七八九十0-9]*|问题)[：: ]+",
        "options": r"(?:提出了?|候选[：:]|备选方案[：:]|讨论了)",
        "rejected": r"(?:否决了?|不采纳)",
        "reason": r"(?:因为|理由是|理由[：:]|原因[：:]|考虑到)",
    }.items():
        capture(row, key, prefix + phrase)
    capture(row, "discussion", r"(延期讨论|尚在讨论|待讨论|待定|暂缓|下次再议)")
    if "discussion" not in row["values"]:
        capture(
            row,
            "choice",
            r"(?:^|[，。；\s])(?:最终|一致|会议)?(?:决定[：:]?(?:采用|选用)?|明确采纳|通过了)"
            + phrase,
        )
    capture(row, "effective", r"生效(?:日期|时间)?[为：: ]*" + DATE)
    if m := re.search(r"会议日期[：: ]+" + DATE, text):
        n = text[: m.start()].count("\n") + 1
        row["values"]["date"] = m[1]
        row["proof"]["date"] = {"key": row["ref"]["key"], "first": n, "last": n}
    else:
        capture(row, "date", r"^日期[：:]" + DATE)
    return "decision" if "question" in row["values"] else "note"


STATUS = r"(延期|取消|计划|预计|已合并|实际发布|已发布|已上线|已关闭|未上线)"


def progress(row):
    capture(
        row,
        "module",
        r"(?:模块[：:]|^#*\s*)([\w.-]+?)(?:模块|于20|\s|计划|已上线|已发布|延期|已合并|取消|预计)",
    )
    capture(row, "status", STATUS)
    status = row["values"].get("status")
    if status in ("延期", "计划", "预计"):
        capture(row, "planned", DATE)
    elif status in ("已上线", "已发布", "实际发布") and not re.search(
        "计划|预计|取消|延期|未上线|提交时间|工单关闭", row["text"]
    ):
        capture(row, "actual", DATE)
    return "development" if "module" in row["values"] else "note"
