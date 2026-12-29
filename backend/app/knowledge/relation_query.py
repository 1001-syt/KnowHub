"""Read only positions in the member's currently visible published snapshots."""

from app.db.models import SourceRequest
from app.knowledge.relations import walk_calls
from app.knowledge.source_query import visible


def locations(graph, kind, q):
    seen = set()
    for path, edges in graph.items():
        for e in edges:
            if e["kind"] != kind:
                continue
            name = e.get("symbol", e.get("spec", ""))
            target = e.get("target")
            caller = e.get("caller", "")
            if (
                q.casefold()
                not in " ".join(
                    [name, path, target or "", caller, e.get("handler", ""), e.get("owner", "")]
                ).casefold()
            ):
                continue
            if kind == "call":
                root = (path, e["origin"])
                if root in seen:
                    continue
                seen.add(root)
                for step in walk_calls(graph, *root, 5):
                    label = f"第 {step['depth']} 层 · {step['caller']} → {step['symbol']}"
                    yield step["path"], step["line"], label
                    yield step["target"], step["definition"], "定义 · " + step["symbol"]
                continue
            if kind == "route":
                for p, line in e["registrations"]:
                    yield p, line, "注册 · " + name
                yield target, e["definition"], "处理函数 · " + e["handler"]
            elif kind == "model":
                yield (
                    path,
                    e["line"],
                    "源码声明 · " + name + "".join(" → " + f for f in e["foreign"]),
                )
                yield path, e["definition"], "模型 · " + e["owner"]
            elif kind == "import":
                label = {"external": "外部", "local": "本地", "unresolved": "未解析"}[e["status"]]
                yield path, e["line"], label + "导入 · " + name
                if target:
                    yield target, 1, "依赖 · " + target
            elif kind == "reference":
                yield path, e["line"], "引用 · " + name
                yield target, e["definition"], "定义 · " + name
            else:
                yield path, e["line"], "待核实 · " + name


def query(s, pid, uid, kind, q, limit=100, *, version_id=None):
    rows = []
    for rid, source in visible(s, pid, uid).items():
        seal = s.get(SourceRequest, rid).seal
        graph = seal.get("relations", {})
        if version_id is not None:
            graph = {
                p: edges for p, edges in graph.items() if seal["versions"].get(p) == version_id
            }
        for path, line, label in locations(graph, kind, q):
            rows.append(
                dict(
                    **source,
                    snapshot_id=rid,
                    version_id=seal["versions"][path],
                    path=path,
                    symbol=label[:512],
                    owner=None,
                    first=line,
                    last=line,
                )
            )
            if len(rows) >= limit:
                return rows
    return rows
