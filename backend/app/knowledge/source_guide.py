"""Local, line-addressed observations. Never run manifest commands."""

import re
from pathlib import PurePosixPath

from app.knowledge.static_facts import extract

CODE = {".py", ".ts", ".tsx", ".js", ".mjs", ".jsx", ".cjs"}
SAMPLE = {"demo", "example", "examples", "sample", "samples", "tests", "test", "fixtures"}


def entries(path, body):
    file = PurePosixPath(path)
    sample = any(part.lower() in SAMPLE for part in (*file.parts, file.stem))
    lines = body.splitlines()
    rows = []

    def add(line, command, declared):
        if re.search(r"\b(?:celery|worker|rq|dramatiq|bullmq)\b", command, re.IGNORECASE):
            role = "后台任务"
        elif re.search(r"\b(?:vite|next|react-scripts|nuxt|createRoot|createApp)\b", command):
            role = "前端"
        elif re.search(
            r"\b(?:uvicorn|gunicorn|flask|FastAPI|Flask|express|NestFactory|django|node)\b", command
        ):
            role = "后端"
        else:
            role = "服务类型待核对"
        rows.append(
            {"role": role, "line": line, "confirmed": declared and not sample, "path": path}
        )

    if file.name == "package.json":
        for item in extract(path, body.encode()):
            if item["kind"] == "entry":
                add(item["line"], lines[item["line"] - 1], True)
        return rows
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith(("#", "//")):
            continue
        if file.suffix in CODE and re.match(
            r"(?:(?:export |const |let |var )*\w+\s*=\s*)?(?:FastAPI|Flask|express|Celery|createRoot|createApp|NestFactory\.create)\s*\(",
            line,
        ):
            add(number, line, False)
        elif (
            file.name == "Procfile"
            and re.match(r"(web|worker):\s*\S", line)
            or file.name.lower() in ("dockerfile", "containerfile")
            and re.match(r"(CMD|ENTRYPOINT)\s+", line, re.IGNORECASE)
        ):
            add(number, line, True)
        elif file.name.endswith((".yaml", ".yml")) and re.match(
            r"(command|entrypoint):\s*\S", line
        ):
            add(number, line, False)
    return rows


def describe(path, body, symbols, allowed):
    file = PurePosixPath(path)
    module = str(file.parent)
    lines = body.splitlines()
    facts = []
    hints = []
    gaps = []
    startup = entries(path, body)
    if "tests" in file.parts or re.search(r"^test_|(?:[._]test|\.spec)$", file.stem):
        hints.append("据命名推测为测试，需核对断言")
    for symbol in symbols:
        name = symbol["name"][:128]
        facts.append({"line": symbol["first"], "text": f"定义 {name}"})
        if allowed:
            for line in range(symbol["first"], min(len(lines), symbol["last"]) + 1):
                match = re.match(r"\s*return\s+(?:await\s+)?([\w.]{1,160})\s*\(", lines[line - 1])
                if match:
                    facts.append({"line": line, "text": f"{name} 中有返回调用 {match[1]} 的语句"})
                    break
    if allowed and file.suffix.lower() in (".md", ".mdx", ".rst"):
        for i, line in enumerate(lines, 1):
            if line.strip():
                facts.append({"line": i, "text": "项目说明摘录 · " + line.strip()[:160]})
                break
    statements = []
    if allowed and file.suffix.lower() in (".md", ".mdx", ".rst"):
        for i, line in enumerate(lines, 1):
            match = re.match(r"^\s*(背景|目标|决策|进展)\s*[：:]\s*(.+)", line)
            if match:
                statements.append({"line": i, "section": match[1], "text": match[2][:320]})
    if not facts and not startup:
        gaps.append("没有可确认的职责")
    return {
        "statements": statements,
        "module": module,
        "path": path,
        "facts": facts,
        "entries": startup,
        "hints": hints,
        "gaps": gaps,
    }


def observe(s, row, allowed):
    from app.db.models import FileVersion, SourceAnalysis
    from app.knowledge.source_versions import read_version

    version = s.get(FileVersion, row.version_id)
    body = read_version(version).decode()
    analysis = s.get(SourceAnalysis, row.analysis_id).result if row.analysis_id else {}
    note = describe(row.path, body, analysis.get("symbols", [])[1:], allowed)
    if any(f["ecosystem"] == "compose" for f in version.facts or ()):
        from app.knowledge.compose_services import public_lines

        allowed_lines = public_lines(body.encode())
        note["entries"] = []
        note["facts"] = [
            {"line": n, "text": "声明服务 " + label}
            for n, label in allowed_lines.items()
            if any(f.get("line") == n and f.get("name") == label for f in version.facts)
        ]
    note.update(
        snapshot=row.request_id,
        version=version.id,
        category=version.category,
        stack=version.facts or [],
    )
    if analysis.get("status") == "partial":
        note["gaps"].append("部分语法未解析")
    return note


def assemble(notes, scope):
    from app.knowledge.guide import SECTIONS

    result = {key: [] for key in (*SECTIONS, "项目结构", "技术栈", "推荐阅读入口")}
    order = []
    languages = set()
    coverage = {}
    claims = {}
    for note in notes:
        path = note["path"]

        def point(text, line, note=note):
            key = f"sg.{scope}.{note['snapshot']}.{note['version']}.{line}"
            return {"text": text, "refs": [key]}

        facts = note["facts"]
        starts = note["entries"]
        line = starts[0]["line"] if starts else facts[0]["line"] if facts else 1
        module = note["module"]
        group = coverage.setdefault(
            (note["snapshot"], module),
            {"module": module, "snapshot": note["snapshot"], "files": 0, "refs": []},
        )
        group["files"] += 1
        group["refs"].extend(point(path, line)["refs"])
        for item in note["statements"]:
            section = item["section"]
            entry = point(item["text"], item["line"])
            entries = claims.setdefault(section, {})
            if item["text"] not in entries:
                entries[item["text"]] = entry
                result[section].append(entry)
        for item in starts:
            label = "启动声明" if item["confirmed"] else "候选入口，需核对"
            result["项目结构"].append(point(f"{path} · {item['role']} · {label}", item["line"]))
        for fact in facts:
            result["项目结构"].append(point(f"{path} · {fact['text']}", fact["line"]))
        for hint in note["hints"]:
            result["项目结构"].append(point(f"{path} · {hint}", 1))
        for gap in note["gaps"]:
            result["缺口与冲突"].append(point(f"{path} · {gap}", 1))
        lang = note["category"]
        if lang in ("python", "javascript", "typescript", "tsx") and lang not in languages:
            languages.add(lang)
            result["技术栈"].append(point(f"{lang} · {path}", line))
        for item in note["stack"]:
            if item["kind"] == "declared":
                result["技术栈"].append(point(f"声明依赖 {item['name']} · {path}", item["line"]))
        priority = 2 if note["hints"] else 0 if starts else 1
        reason = ("核对启动线索", "查看实现或项目说明", "对照测试预期")[priority]
        order.append((priority, path, point(f"{reason} · {path} L{line}", line)))
    for section, items in claims.items():
        if len(items) > 1:
            for text, item in items.items():
                result["缺口与冲突"].append(
                    {**item, "text": f"{section}记录存在差异，需核对冲突 · {text}"}
                )
    result["推荐阅读入口"] = [r for _, _, r in sorted(order, key=lambda v: v[:2])]
    result["阅读顺序"] = result["推荐阅读入口"][:1]
    for rows in result.values():
        if not rows:
            rows.append({"text": "现有资料未说明", "refs": []})
    return {"sections": result, "coverage": list(coverage.values())}
