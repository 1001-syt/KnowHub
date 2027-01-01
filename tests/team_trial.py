"""Private trial data stays outside the release. No provider or publication side effects."""

import re
import unicodedata
from collections import Counter

CATEGORIES = (
    "current_history",
    "implementation_choice",
    "incident",
    "comparison",
    "conflict_missing",
    "revision_access",
)


def pending(rows):
    ids = Counter(r["id"] for r in rows)

    def identity(r):
        return (
            tuple(sorted(r["projects"])),
            tuple(r["context"]),
            re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", r["question"]).casefold()),
        )

    counts = Counter(map(identity, rows))
    issues = {
        r["id"]
        for r in rows
        if r.get("origin") != "team"
        or not all(
            r.get(k)
            for k in ("confirmed_by", "authorization", "projects", "sources", "question", "id")
        )
        or len(set(r["projects"])) != len(r["projects"])
        or (r["category"] == "comparison" and len(r["projects"]) < 2)
        or ids[r["id"]] != 1
        or counts[identity(r)] != 1
        or not identity(r)[-1]
    }
    if Counter(r["category"] for r in rows) != Counter(CATEGORIES * 5):
        issues.add("category_counts")
    if len({p for r in rows for p in r["projects"]}) != 3:
        issues.add("projects")
    return issues


def intake(folder):
    """Only retain draft questions and local references. No answers or named authors."""
    rows = []
    for file in sorted(folder.glob("interview-qa*.md")):
        for i, line in enumerate(file.read_text(encoding="utf8").splitlines(), 1):
            if match := re.match(r"^#{2,4} Q\d+\s*[：:.、]?\s*(.+)", line):
                rows.append(
                    {
                        "id": f"draft-{len(rows) + 1}",
                        "question": match[1],
                        "context": [],
                        "origin": "interview",
                        "projects": ["P1"],
                        "category": "",
                        "sources": [f"{file.name}#{i}"],
                        "authorization": "",
                        "confirmed_by": "",
                    }
                )
    return rows


def digest(raw):
    from hashlib import sha256

    return sha256(raw).hexdigest()


def freeze(folder, rows, verify, reason=""):
    import json

    if pending(rows):
        raise ValueError("incomplete intake")
    for r in rows:
        if (
            not all(
                r.get(k)
                for k in (
                    "annotator",
                    "reviewer",
                    "revision",
                    "status",
                    "versions",
                    "access",
                    "abstain",
                    "acceptable",
                )
            )
            or set(r["revision"]) != set(r["projects"])
            or not isinstance(r.get("required"), list)
            or not isinstance(r.get("forbidden"), list)
            or r.get("disputed", True)
            or r["annotator"] == r["reviewer"]
            or not all(verify(r, ref) for ref in r["acceptable"])
        ):
            raise ValueError(r["id"])
    folder.mkdir(exist_ok=True, parents=True)
    versions = list(folder.glob("*.json"))
    if versions and not reason.strip():
        raise ValueError("change reason required")
    raw = json.dumps(
        {"questions": rows, "reason": reason}, sort_keys=True, ensure_ascii=False
    ).encode()
    version = digest(raw)
    with (folder / f"{version}.json").open("xb") as f:
        f.write(raw)
    return version


def load(folder, version):
    import json

    if not re.fullmatch("[a-f0-9]{64}", version):
        raise ValueError("version")
    raw = (folder / f"{version}.json").read_bytes()
    if digest(raw) != version:
        raise ValueError("changed")
    return json.loads(raw)["questions"]


def paired(questions, runners, mode, retries=0):
    """Runners are separately restored application adapters. None means no matching route."""
    if len(runners) != 2 or mode not in ("offline", "model") or retries < 0:
        raise ValueError("pair")
    result = []
    for version, run in runners.items():
        for q in questions:
            attempts = []
            for _ in range(retries + 1):
                if run is None:
                    attempts.append({"state": "unsupported"})
                    break
                try:
                    # Runners receive the prompt and authorized scope, never the answer key.
                    from copy import deepcopy

                    answer = run(
                        deepcopy(
                            {k: q[k] for k in ("id", "question", "context", "projects", "sources")}
                        )
                    )
                    attempts.append(
                        {
                            "state": answer.get("state", "answered"),
                            "text": answer["text"],
                            "refs": answer["refs"],
                        }
                    )
                    break
                except TimeoutError:
                    attempts.append({"state": "timeout"})
                except PermissionError:
                    attempts.append({"state": "permission"})
                    break
                except RuntimeError:
                    attempts.append({"state": "failed"})
            result.append({"id": q["id"], "version": version, "mode": mode, "attempts": attempts})
    return result


def blind(rows, reviewer, implementers, readable):
    import secrets

    if not reviewer or reviewer in implementers:
        raise ValueError("independent review")
    packet = []
    key = {}
    for r in rows:
        code = secrets.token_hex(12)
        key[code] = r["version"]
        for attempt in r["attempts"]:
            if any(not readable(ref) for ref in attempt.get("refs", [])):
                raise PermissionError
        packet.append({"id": r["id"], "code": code, "attempts": r["attempts"], "mode": r["mode"]})
    secrets.SystemRandom().shuffle(packet)
    return packet, key


def ratio(a, b):
    return a / b if b else None


def facts(reviews):
    correct = total = covered = required = appropriate = missing = 0
    for row in reviews:
        targets = set(row["required"])
        if not targets:
            missing += 1
            appropriate += row.get("appropriate") is True
            continue
        good = [
            c
            for c in row["claims"]
            if all(
                c.get(k) is True
                for k in ("correct", "supported", "project", "version", "environment", "time")
            )
        ]
        correct += len(good)
        total += len(row["claims"])
        covered += len(targets.intersection(c["fact"] for c in good))
        required += len(targets)
    return ratio(correct, total), ratio(covered, required), appropriate, missing


def maintenance(tasks, weekly_minutes, weeks):
    if weeks <= 0 or len(weekly_minutes) != weeks or any(v < 0 for v in weekly_minutes):
        raise ValueError("incomplete observation period")
    observed = [t for t in tasks if t["answerable"]]
    once = sum(bool(t["done"] and not t["followups"] and not t["colleague"]) for t in observed)
    return (
        ratio(once, len(observed)),
        sum(t["followups"] for t in observed),
        sum(weekly_minutes) / weeks,
    )


def waits(records):
    from math import ceil
    from statistics import median

    output = {}
    for label, single in [("single", True), ("cross", False)]:
        times = []
        timeouts = failures = 0
        for row in records:
            if (row["projects"] == 1) != single:
                continue
            if row["state"] == "timeout":
                timeouts += 1
                continue
            first = {}
            for name, t in row["events"]:
                first.setdefault(name, t)
            order = ("submit", "dequeue", "search", "read", "verified_visible")
            if row["state"] != "done" or set(order) - first.keys():
                failures += 1
                continue
            stamps = [first[k] for k in order]
            if stamps != sorted(stamps):
                raise ValueError("inverted timeline")
            times.append(stamps[-1] - stamps[0])
        times.sort()
        output[label] = (
            median(times) if times else None,
            times[ceil(0.95 * len(times)) - 1] if times else None,
            timeouts,
            failures,
        )
    return output


STAGES = ("exists", "indexed", "candidate", "ranked", "read", "verified", "displayed")


def diagnose(trace):
    for i, name in enumerate(STAGES):
        if trace.get(name) is not True:
            first = name if trace.get(name) is False else "insufficient"
            return first, [key for key in STAGES[i + 1 :] if trace.get(key) is False]
    return "ok", []


SIGNOFF = (
    "seven_cases",
    "unified",
    "three_projects",
    "review",
    "feedback",
    "history",
    "revocation",
    "rollback",
    "privacy",
    "unrelated_reuse",
    "obsolete_advice",
    "frozen_team_set",
    "blind_review",
    "real_model",
    "provider_receipt",
    "maintenance",
    "performance",
    "on_site",
    "independent",
)


def release(evidence, reviewer, implementers):
    """A missing check cannot count as successful. Keep earlier open items separate."""
    statuses = {name: evidence.get(name) for name in SIGNOFF}
    if (not reviewer or reviewer in implementers) and statuses["independent"] != "failed":
        statuses["independent"] = None
    passed = [k for k, v in statuses.items() if v == "passed"]
    failed = [k for k, v in statuses.items() if v == "failed"]
    pending = [k for k in statuses if k not in passed + failed]
    return {
        "decision": "stop" if failed else "hold" if pending else "ready",
        "passed": passed,
        "failed": failed,
        "pending": pending,
    }


def scores(packet, key, ratings):
    """Unblind after review only. Preserve first failures even on a successful retry."""
    grouped = {}
    seen = set()
    for row in packet:
        code = row["code"]
        group = (row["mode"], key[code])
        identity = (*group, row["id"])
        if identity in seen:
            raise ValueError("duplicate score")
        seen.add(identity)
        first = row["attempts"][0]["state"]
        entry = grouped.setdefault(group, {"first": Counter(), "reviews": [], "pending": []})
        entry["first"][first] += 1
        if first in ("unsupported", "permission") or code not in ratings:
            entry["pending"].append(row["id"])
            continue
        review = ratings[code]
        if first in ("timeout", "failed"):
            review = dict(review, claims=[], appropriate=False)
        entry["reviews"].append(review)
    for entry in grouped.values():
        entry["facts"] = facts(entry.pop("reviews"))
    return grouped
