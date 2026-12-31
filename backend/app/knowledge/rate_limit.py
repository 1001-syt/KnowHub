"""A search hit is a location. Only an inspected branch can establish behavior."""

import re


def requested(q):
    return bool(re.search(r"限流|请求频率|rate[ _-]?limit", q, re.IGNORECASE))


def inspect_branch(root):
    """Executed only in the sandboxed parser. No cross-function inference."""
    missing = "请求频率及阈值判断"
    if root.has_error:
        return "完整的函数正文"
    for function in root.named_children:
        if function.type not in (
            "function_definition",
            "function_declaration",
            "method_declaration",
            "method_definition",
        ):
            continue
        body = function.child_by_field_name("body")
        if not body:
            continue
        for branch in body.named_children:
            if branch.type in ("return_statement", "throw_statement", "raise_statement"):
                break
            if branch.type != "if_statement":
                continue
            condition = branch.child_by_field_name("condition")
            action = branch.child_by_field_name("consequence")
            if condition is None or action is None:
                continue
            expr = re.sub(r"[\s_]", "", condition.text.decode().casefold()).strip("()")
            if not re.fullmatch(
                r"(?:\w+\.)?(?:requests?per(?:second|minute|hour|window)|requests?rate|rps|qps|rpm|requests?inwindow)(?:\(\))?(?:>=|>)(?:[1-9]\d*|(?:max)?(?:requests|limit|threshold|rps|rpm|qps))",
                expr,
            ):
                continue
            missing = "同一超限分支的处理动作"
            if action.type in ("block", "statement_block"):
                action = next((c for c in action.named_children if "comment" not in c.type), None)
            if action is None or action.type not in (
                "return_statement",
                "raise_statement",
                "throw_statement",
            ):
                continue
            value = re.sub(r"\s", "", action.text.decode()).rstrip(";")
            if re.fullmatch(
                r"(?:return429|return(?:res\.)?status\(429\)(?:\.end\(\))?|(?:raise|throw|return)(?:new)?(?:HTTPException|Response)\((?:status_code=|status=)?429\))",
                value,
            ):
                return ""
    return missing


def assess(refs):
    from pathlib import Path

    from app.knowledge.source_parser import ParserFailure, analyze

    checks = []
    languages = {
        ".py": "python",
        ".js": "javascript",
        ".ts": "typescript",
        ".java": "java",
        ".tsx": "tsx",
    }
    for ref in refs:
        language = languages.get(Path(ref["path"]).suffix)
        missing = "可解析的实现路径"
        if language and ref.get("kind") == "definition":
            try:
                missing = analyze(ref["path"], "rate:" + language, ref["text"].encode(), timeout=3)
            except ParserFailure:
                missing = "完整的实现片段"
        if missing:
            checks.append(
                {
                    "kind": "location",
                    "text": "仅定位到相关源码，限流行为未核实，缺少" + missing,
                    "refs": [ref],
                }
            )
        else:
            checks.append(
                {
                    "kind": "rate_limit",
                    "text": "已核实限流：请求频率触发阈值判断时返回 429，具体比较条件见原文。",
                    "refs": [ref],
                }
            )
    return sorted(checks, key=lambda x: x["kind"] == "location")


def locations(s, pid, uid, items, query, read, extend=True):
    import time

    from app.knowledge.catalog import active
    from app.knowledge.reading import MAX_LINES
    from app.knowledge.source_search import search
    from fastapi import HTTPException

    refs = []
    remaining = 32768
    deadline = time.monotonic() + 90
    for hit in search(s, pid, uid, query)["hits"]:
        key = f"f{hit['version_id']}"
        if items[key]["kind"] != "code" or hit["kind"] not in (
            "definition",
            "text",
            "chunk",
            "comment",
            "file",
        ):
            continue
        if items[key]["status"] and not active(items[key]):
            continue
        row = None
        first = hit["first"]
        windows = [min(hit["last"], first + 11)]
        if extend and hit["kind"] == "definition" and hit["last"] > windows[0]:
            windows.append(min(hit["last"], first + MAX_LINES - 1))
        for last in windows:
            if time.monotonic() >= deadline or remaining <= 0:
                break
            try:
                candidate = read(hit, key, first, last)
            except (ValueError, HTTPException) as exc:
                if isinstance(exc, HTTPException) and exc.status_code != 422:
                    raise
                break
            size = len(candidate["text"].encode())
            if size > remaining:
                break
            remaining -= size
            row = candidate
        if row:
            refs.append(dict(row, kind=hit["kind"]))
    return refs


def ordinary(s, job, q, reg):
    from app.knowledge import catalog

    if not requested(q):
        return
    pid, uid = job.project_id, job.user_id
    items = catalog.catalog(s, pid, uid)

    def read(hit, key, first, last):
        return reg.offer_source(s, hit["snapshot_id"], hit["version_id"], first, last)

    refs = locations(s, pid, uid, items, q + " rate_limit", read)
    if refs:
        return [
            {"text": row["text"], "refs": [r["id"] for r in row["refs"]]} for row in assess(refs)
        ]
