"""Snapshot facts only. An import never grants a call graph."""


def capabilities(category, summary=None, edges=(), *, excluded=False):
    summary = summary or {}
    supported = not excluded and category != "unsupported"
    supported = supported and (summary.get("status") != "text" or bool(summary["chunks"]))
    structured = summary.get("status") in ("ok", "partial")
    relations = (
        sorted(
            {
                e["kind"]
                for e in edges
                if e["kind"] in {"import", "reference", "call", "model", "route", "uncertain"}
                and e.get("status") != "unresolved"
            }
        )
        if structured
        else []
    )
    level = (
        "relations"
        if relations
        else "structured"
        if structured
        else "text"
        if supported
        else "unsupported"
    )
    return {
        "level": level,
        "search": supported and category not in ("deployment", "dependency"),
        "lines": supported,
        "symbols": bool(summary.get("definitions")),
        "relations": relations,
    }
