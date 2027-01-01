"""Private research never joins the ordinary conversation namespace."""

from app.db.models import Membership, Project
from app.domain.access import memberships
from app.knowledge.source_query import visible
from fastapi import HTTPException


def pin(s, uid, ids):
    from app.knowledge import catalog, inquiry

    pins = []
    for pid in ids:
        project = s.get(Project, pid, with_for_update={"read": True}, populate_existing=True)
        if not project or not s.scalar(
            memberships(uid).where(Membership.project_id == pid).with_for_update(read=True)
        ):
            raise HTTPException(404)
        sources = {str(v["source_id"]): rid for rid, v in visible(s, pid, uid).items()}
        from app.db.models import Audit
        from sqlalchemy import func, select

        stamp = s.scalar(
            select(func.max(Audit.id)).where(
                Audit.project_id == pid,
                (
                    (Audit.target_id == uid)
                    & (
                        Audit.action.like("member.%")
                        | Audit.action.like("owner.%")
                        | Audit.action.like("source.grant.%")
                        | Audit.action.like("source.revoke.%")
                    )
                )
                | Audit.action.in_(("source.disable", "source.enable")),
            )
        )
        pins.append(
            {
                "project_id": pid,
                "revision": project.revision,
                "sources": sources,
                "access": stamp,
                "business_version": inquiry.stamp(s, pid, catalog.catalog(s, pid, uid)),
            }
        )
    return pins


def task(s, tid, uid):
    from app.db.models import KnowledgeEntry

    row = s.get(KnowledgeEntry, tid)
    if not row or row.action != "research" or row.actor_id != uid:
        raise HTTPException(404)
    from sqlalchemy import select

    if s.scalar(select(KnowledgeEntry.id).filter_by(action="stale", subject=str(tid))):
        raise HTTPException(409)
    if pin(s, uid, row.data["projects"]) != row.data["pins"]:
        raise HTTPException(409)
    return row


def candidates(s, uid, scope, question):
    from app.db.models import SourceBlock
    from app.knowledge import catalog
    from app.knowledge.document_facts import configuration
    from app.knowledge.experience import requested
    from app.knowledge.search import search as documents
    from app.knowledge.source_read import read
    from app.knowledge.source_search import search

    pid = scope["project_id"]
    refs = []

    if (configuration(question) or requested(question)) and not any(
        w in question for w in ("实现", "代码", "源码")
    ):
        return {
            "project_id": pid,
            "name": s.get(Project, pid).name,
            "revision": scope["revision"],
            "refs": [],
        }
    for hit in search(s, pid, uid, question)["hits"]:
        try:
            ref = read(
                s,
                pid,
                uid,
                hit["snapshot_id"],
                hit["version_id"],
                hit["first"],
                min(hit["last"], hit["first"] + 11),
            )
        except ValueError:
            continue
        if hit["kind"] == "definition" and hit["last"] > ref["last"]:
            try:
                ref = read(
                    s,
                    pid,
                    uid,
                    hit["snapshot_id"],
                    hit["version_id"],
                    hit["first"],
                    min(hit["last"], hit["first"] + 59),
                )
            except ValueError:
                pass
        refs.append(dict(ref, key=f"f{hit['version_id']}", kind=hit["kind"]))
    if scope["revision"]:
        docs = documents(s, uid, pid, scope["revision"], question, limit=3)["hits"]
        if docs:
            items = catalog.catalog(s, pid, uid)
            for hit in docs:
                vid = hit["version_id"]
                b = s.get(SourceBlock, (vid, hit["sources"][0]))
                span = {
                    "key": f"d{vid}",
                    "first": b.line,
                    "last": b.line + min(12, len(b.body.splitlines())) - 1,
                }
                try:
                    r = catalog.read(s, pid, items, span)
                except HTTPException as exc:
                    if exc.status_code != 422:
                        raise
                    continue
                refs.append({k: v for k, v in r.items() if k != "uploaded_at"})
    return {
        "project_id": pid,
        "name": s.get(Project, pid).name,
        "revision": scope["revision"],
        "refs": refs,
    }


def collect(factory, tid, uid):
    with factory.begin() as s:
        data = task(s, tid, uid).data
    groups = []
    for scope in data["pins"]:
        with factory.begin() as s:
            task(s, tid, uid)
            groups.append(candidates(s, uid, scope, data["question"]))
    with factory.begin() as s:
        task(s, tid, uid)
    return groups


def compare(s, uid, question, groups, options=None):
    from app.knowledge import comparison

    options = options or {}
    clue = options.get("clue", "")
    from app.knowledge import catalog, experience, inquiry, rate_limit
    from app.knowledge.document_facts import configuration

    for group in groups:
        pid = group["project_id"]
        items = catalog.catalog(s, pid, uid)
        refs = group["refs"]
        facts = {
            k: {"text": "资料未说明", "refs": []}
            for k in ("implementation", "condition", "incident", "reuse")
        }

        parts = inquiry.split(question)
        if clue:
            from app.knowledge.document_facts import environment

            for part in parts:
                if environment(clue):
                    part["focus"]["environment"] = environment(clue)
                if dates := inquiry.focus(clue)["dates"]:
                    part["focus"]["dates"] = dates
        if experience.requested(question):
            parts = [
                p
                for p in parts
                if p["kind"] != "experience"
                and (configuration(question) or p["kind"] != "configuration")
            ]
        checks = []
        for row in inquiry.investigate(s, pid, uid, items, parts):
            indices = []
            for ref in row["refs"]:
                original = {k: v for k, v in ref.items() if k != "uploaded_at"}
                if original not in refs:
                    refs.append(original)
                indices.append(refs.index(original))
            checks.append(dict(row, refs=indices))
        group["checks"] = checks
        if configuration(question):
            comparison.validity(s, pid, refs)
            facts.update(comparison.matrix(checks, refs, "configuration"))
            if not experience.requested(question) and not any(
                w in question for w in ("实现", "源码", "代码")
            ):
                group["comparison"] = {"configuration": facts["configuration"]}
                continue
        if any(r["kind"] == "decision" for r in checks) and all(
            r["kind"] == "decision" for r in checks
        ):
            group["comparison"] = comparison.matrix(checks, refs, "decision")
            continue
        for index, ref in enumerate(refs):
            if ref.get("kind") in ("definition", "text") and items[ref["key"]]["kind"] == "code":
                facts["implementation"] = {"text": ref["text"], "refs": [index]}
                break

        if rate_limit.requested(question):
            code = [
                r
                for r in refs
                if items[r["key"]]["kind"] == "code"
                and r.get("kind") in ("definition", "text", "chunk", "comment")
            ]
            checks = rate_limit.assess(code)
            if checks:
                facts["implementation"] = {
                    "text": checks[0]["text"],
                    "refs": [refs.index(r) for r in checks[0]["refs"]],
                }
        if experience.requested(question):
            matches, choices = comparison.select_cases(
                comparison.narrow(experience.listing(s, pid, items), clue),
                question,
                options.get("choices", {}).get(str(pid)),
            )
            if choices:
                group["choices"] = choices
                group["checks"] = []
                group["comparison"] = {"incident": {"text": "请确认本轮要比较的对象", "refs": []}}
                continue
        else:
            matches = experience.listing(s, pid, items, q=question)
        cases = []
        for case in matches:
            indices = []
            for ref in case["refs"]:
                source = catalog.read(s, pid, items, ref)
                original = {k: v for k, v in source.items() if k != "uploaded_at"}
                if original not in refs:
                    refs.append(original)
                indices.append(refs.index(original))
            cases.append(
                {
                    "event_id": case["event_id"],
                    "cause": comparison.confirmed(case.get("cause")),
                    "condition": case.get("condition"),
                    "fix": case.get("fix"),
                    "result": case.get("result"),
                    "observation": " ".join(
                        filter(
                            None,
                            [
                                case["symptom"],
                                case.get("condition"),
                                comparison.confirmed(case.get("cause")),
                            ],
                        )
                    ),
                    "text": comparison.incident(case),
                    "refs": indices,
                }
            )
        if options.get("target") == pid and experience.requested(question):
            group["records"] = comparison.running(s, pid, items, question, refs, clue)
            if group["records"]:
                facts["incident"] = {
                    "text": "\n".join(r["text"] for r in group["records"]),
                    "refs": [i for r in group["records"] for i in r["refs"]],
                }
        if cases:
            group["incidents"] = cases
        if len(matches) == 1:
            case = matches[0]
            indices = cases[0]["refs"]
            for label, field in [
                ("condition", "condition"),
                ("incident", "symptom"),
                ("reuse", "fix"),
            ]:
                if case[field]:
                    facts[label] = {"text": case[field], "refs": indices}
        elif len(matches) > 1:
            facts["incident"] = {"text": experience.clarify(matches), "refs": []}
        elif experience.requested(question) and not group.get("records"):
            facts["incident"]["text"] = "未找到相关经验"
        if experience.requested(question) and not any(
            w in question for w in ("实现", "代码", "源码")
        ):
            facts = {"incident": facts["incident"]}
        group["comparison"] = facts
    if options.get("target"):
        target = next(g for g in groups if g["project_id"] == options["target"])
        observations = target.get("records", []) + [
            {"text": c["observation"], "refs": c["refs"]} for c in target.get("incidents", [])
        ]
        for g in groups:
            if g is not target:
                for case in g.get("incidents", []):
                    case["checks"] = comparison.assess(case, observations)
    return comparison.suggestions(groups, options.get("target"))


def result(s, tid, uid):
    """One permission gate for the stored result and all its representations."""
    from app.db.models import Document, KnowledgeEntry, Source
    from app.domain.repository_access import verified
    from app.jobs.research import outcome
    from sqlalchemy import select

    row = s.get(KnowledgeEntry, tid)
    if not row or row.action != "research" or row.actor_id != uid:
        raise HTTPException(404)
    cached = outcome(s, tid)
    if not cached or cached.action != "result":
        task(s, tid, uid)
        return {"state": cached.action if cached else "queued"}
    for group, scope in zip(cached.data["groups"], row.data["pins"], strict=True):
        pid = scope["project_id"]
        s.get(Project, pid, with_for_update={"read": True})
        if group["project_id"] != pid or not s.scalar(
            memberships(uid).where(Membership.project_id == pid).with_for_update(read=True)
        ):
            raise HTTPException(404)
        allowed = set(
            s.scalars(verified(s, pid, uid).with_only_columns(Source.id).with_for_update(read=True))
        )
        if not {int(k) for k in scope["sources"]} <= allowed:
            raise HTTPException(404)
        for did in group.get("dependencies", []):
            if not s.scalar(
                select(Document.id)
                .filter_by(id=did, project_id=pid, deleted_at=None)
                .with_for_update(read=True)
            ):
                raise HTTPException(404)
        for ref in group["refs"]:
            if ref["project_id"] != pid:
                raise HTTPException(404)
            if ref["source_id"] is not None:
                if ref["source_id"] not in allowed:
                    raise HTTPException(404)
            elif not s.scalar(
                select(Document.id).filter_by(
                    id=ref["document_id"], project_id=pid, deleted_at=None
                )
            ):
                raise HTTPException(404)
    return dict(
        state="done",
        clue=row.data.get("clue"),
        parent=row.data.get("parent"),
        target=row.data.get("target"),
        id=tid,
        question=row.data["question"],
        **cached.data,
    )
