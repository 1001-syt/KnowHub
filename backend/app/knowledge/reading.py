"""Inclusive reading windows within an already authorized immutable hit."""

MAX_LINES = 60
MAX_BYTES = 16384


def short_definition(source, first, last):
    return last - first < MAX_LINES and len(source.lines(first, last).encode()) <= MAX_BYTES


def relevant_window(source, first, last, limit, question):
    import re

    tokens = set(re.findall(r"[a-z_$][a-z0-9_$]{2,}|[\u3400-\u9fff]{2,}", question.casefold()))
    target = first
    best = 0
    for i in range(first, last + 1):
        line = source.lines(i, i).strip().casefold()
        if line.startswith(("#", "//", "def ", "async def ", "function ")):
            continue
        score = sum(
            bool(re.search(r"(?<![a-z0-9_$])" + re.escape(t) + r"(?![a-z0-9_$])", line))
            for t in tokens
        )
        if score > best:
            target, best = i, score
    start = max(first, min(target - limit // 2, last - limit + 1))
    # Keep the matching statement even if earlier lines are unusually wide.
    while start < target and len(source.lines(start, target).encode()) > MAX_BYTES:
        start += 1
    return start, min(start + limit - 1, last)


def window(source, hit, rank, query, strategy):
    first, last = hit["first"], hit["last"]
    if strategy == "legacy":
        return first, min(last, first + 11)
    if strategy != "candidate":
        raise ValueError("reading strategy")
    limit = 24 if rank else MAX_LINES
    if hit["kind"] == "definition" and not short_definition(source, first, last):
        return relevant_window(source, first, last, limit, query)
    return first, min(last, first + limit - 1)


def identity(hit):
    return hit["source_id"], hit["snapshot_id"], hit["version_id"]


def missing(key, first, last, seen):
    spans = sorted(k[3:] for k in seen if isinstance(k, tuple) and k[:3] == key)
    gaps = []
    for a, b in spans:
        if a > last:
            break
        if a > first:
            gaps.append((first, a - 1))
        first = max(first, b + 1)
    if first <= last:
        gaps.append((first, last))
    return gaps


def fit(source, first, last, accept):
    """Largest prefix of whole physical lines including serialized overhead."""
    low, high = first, min(last, first + MAX_LINES - 1)
    result = None
    while low <= high:
        mid = (low + high) // 2
        text = source.lines(first, mid)
        if len(text.encode()) <= MAX_BYTES and accept(first, mid, text):
            result = mid
            low = mid + 1
        else:
            high = mid - 1
    return result


def unresolved(question, bodies):
    """Conservative checks for explicitly requested branches, never infer from a name."""
    import re

    text = "\n".join(bodies)
    requirements = [
        (r"停用|禁用", r"(?:if|when|guard).*(?:is_active|disabled|enabled|active)"),
        (r"校验密码|密码校验", r"(?:verify|check_password|authenticate)\w*\s*[(,]"),
        (r"异常分支", r"\b(?:except|raise|throw|catch)\b"),
        (r"返回结果", r"\breturn\b"),
    ]
    return any(
        re.search(ask, question) and not re.search(need, text, re.IGNORECASE)
        for ask, need in requirements
    )


def parts(question):
    import re

    clauses = [
        piece.strip()
        for piece in re.split(r"[，,；;]|(?<=\w)\s+(?:和|与|及)\s+", question.strip("？? "))
        if piece.strip()
    ]
    return clauses[:4] if len(clauses) > 1 else []


def supports(claim, bodies, *, expected=None, actual=None):
    """Accept direct extracts or independently checkable assertions. Fail closed."""
    import re

    if expected != actual or not bodies or not claim.strip():
        return False
    if any(claim.strip() == b.strip() for b in bodies):
        return True
    text = "\n".join(bodies)
    checks = [
        (
            r"(?:校验|验证)密码|密码(?:校验|验证)",
            r"(?:verify_and_update|check_password|verify_password)\b",
        ),
        (
            r"(?:拒绝|禁止)停用(?:用户|账号)(?:登录)?|停用(?:用户|账号)(?:不能|不可)登录",
            r"if [^\n]*not \w+\.is_active:\s+raise HTTPException\(401\)",
        ),
        (r"校验账号", r"validate_python\([^\n]*account"),
        (r"限流", r"\breserve\("),
        (r"(?:注册|挂载)路由", r"\binclude_router\("),
    ]
    if not re.search(r"\w", claim):
        return False
    for part in re.split(r"[，。；、,\n]+|并且|以及", claim):
        if not part.strip():
            continue
        if not any(
            re.fullmatch(label, part.strip()) and re.search(pattern, text)
            for label, pattern in checks
        ):
            return False
    return True
