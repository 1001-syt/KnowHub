"""Read only literal declarations from an isolated AST."""

import ast
from collections import defaultdict


def literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value


def option(call, key):
    for kw in call.keywords:
        if kw.arg == key or kw.arg is None:
            return literal(kw.value) if kw.arg else None
    return ""


def identifier(node):
    if isinstance(node, ast.Name):
        return node.id


def inspect(tree):
    aliases = {}
    for n in tree.body:
        if isinstance(n, ast.ImportFrom) and not n.level:
            for alias in n.names:
                aliases[alias.asname or alias.name] = f"{n.module}.{alias.name}"
        elif isinstance(n, ast.Import):
            for alias in n.names:
                aliases[alias.asname or alias.name] = alias.name

    def qualified(node):
        if isinstance(node, ast.Attribute):
            return qualified(node.value) + "." + node.attr
        return aliases.get(identifier(node), "")

    # Inline only an explicitly invoked, argument-free factory with a single
    # direct return. Keep its local app identity separate from module names.
    statements = [(n, None) for n in tree.body]
    factories = defaultdict(list)
    for f in tree.body:
        if isinstance(f, ast.FunctionDef):
            factories[f.name].append(f)
    for n in tree.body:
        if (
            not isinstance(n, ast.Assign)
            or not isinstance(n.value, ast.Call)
            or n.value.args
            or n.value.keywords
        ):
            continue
        makers = factories[identifier(n.value.func)]
        if len(makers) != 1:
            continue
        f = makers[0]
        if (
            f.lineno >= n.lineno
            or not f.body
            or f.decorator_list
            or f.args.args
            or f.args.posonlyargs
            or f.args.kwonlyargs
            or not isinstance(f.body[-1], ast.Return)
        ):
            continue
        result = identifier(f.body[-1].value)
        if result and not any(isinstance(x, ast.Return) for x in f.body[:-1]):
            statements.extend((stmt, (f.name, result, n.lineno)) for stmt in f.body[:-1])
    for n, scope in statements:

        def scoped(name, scope=scope):
            return scope[0] + "::" + name if scope and name == scope[1] else name

        if isinstance(n, ast.ClassDef):
            attrs = {
                identifier(a.target if isinstance(a, ast.AnnAssign) else a.targets[0]): a
                for a in n.body
                if isinstance(a, (ast.Assign, ast.AnnAssign))
            }
            table = literal(attrs["__tablename__"].value) if "__tablename__" in attrs else None
            if table and not scope:
                for name, a in attrs.items():
                    c = a.value
                    if (
                        not name
                        or not isinstance(c, ast.Call)
                        or qualified(c.func)
                        not in ("sqlalchemy.Column", "sqlalchemy.orm.mapped_column")
                    ):
                        continue
                    column = (literal(c.args[0]) if c.args else None) or option(c, "name") or name
                    foreign = [
                        literal(x.args[0])
                        for x in c.args
                        if isinstance(x, ast.Call)
                        and qualified(x.func) == "sqlalchemy.ForeignKey"
                        and x.args
                        and literal(x.args[0])
                    ]
                    yield {
                        "kind": "model",
                        "symbol": table + "." + column,
                        "foreign": foreign,
                        "definition": n.lineno,
                        "line": a.lineno,
                        "owner": n.name,
                    }
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.Call):
            cls = qualified(n.value.func)
            prefix = option(n.value, "prefix")
            name = identifier(n.targets[0])
            if scope and (scope[1] != name or cls != "fastapi.FastAPI"):
                continue
            if name and cls in ("fastapi.FastAPI", "fastapi.APIRouter") and prefix is not None:
                yield {
                    "kind": "router",
                    "root": cls == "fastapi.FastAPI",
                    "name": scoped(name),
                    "prefix": prefix,
                }
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call):
            c = n.value
            if (
                isinstance(c.func, ast.Attribute)
                and c.func.attr == "include_router"
                and c.args
                and option(c, "prefix") is not None
            ):
                child = c.args[0]
                value = identifier(child)
                if isinstance(child, ast.Attribute) and identifier(child.value):
                    value = identifier(child.value) + "." + child.attr
                if not value or (scope and identifier(c.func.value) != scope[1]):
                    continue
                yield {
                    "kind": "mount",
                    "parent": scoped(identifier(c.func.value)),
                    "child": value,
                    "at": scope[2] if scope else n.lineno,
                    "prefix": option(c, "prefix"),
                    "line": n.lineno,
                }
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in n.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr
                    in ("get", "put", "patch", "delete", "post", "options", "head", "trace")
                ):
                    url = literal(dec.args[0]) if dec.args else option(dec, "path")
                    if url is not None and url.startswith("/"):
                        yield {
                            "kind": "handler",
                            "parent": scoped(identifier(dec.func.value)),
                            "url": url,
                            "method": dec.func.attr.upper(),
                            "name": n.name,
                            "definition": n.lineno,
                            "line": dec.lineno,
                        }


def routes(graph, analyses):
    routers = {}
    items = defaultdict(list)
    for path, data in analyses.items():
        local_packages = {
            e["spec"].split(".")[0]
            for e in graph[path]
            if e["kind"] == "import" and e["status"] != "external"
        }
        for row in data.get("frameworks", []):
            framework = "sqlalchemy" if row["kind"] == "model" else "fastapi"
            if framework in local_packages:
                continue
            if row["kind"] == "model":
                graph[path].append(dict(row, target=path))
            elif row["kind"] == "router":
                routers[path, row["name"]] = row
            elif row["kind"] in ("mount", "handler"):
                items[path, row["parent"]].append(row)

    def key(path, name):
        base, _, attr = name.partition(".")
        imports = [e for e in graph[path] if e["kind"] == "import" and e["local"] == base]
        if imports:
            edge = imports[0]
            if len(imports) != 1 or attr and edge["member"]:
                return None, None
            return edge["target"], attr or edge["member"]
        return path, name

    stack = [(k, "", [], set(), None) for k, v in routers.items() if v["root"]]
    count = 0
    while stack and count < 10000:
        k, prefix, chain, seen, limit = stack.pop()
        count += 1
        if k in seen or k not in routers or len(chain) > 16:
            continue
        path = k[0]
        prefix += routers[k]["prefix"]
        for row in items[k]:
            count += 1
            if count > 10000:
                return
            if limit is not None and row["line"] >= limit:
                continue
            via = [*chain, [path, row["line"]]]
            if row["kind"] == "mount":
                child = key(path, row["child"])
                if len(stack) >= 10000:
                    return
                stack.append(
                    (
                        child,
                        prefix + row["prefix"],
                        via,
                        seen | {k},
                        row["at"] if child[0] == path else None,
                    )
                )
            else:
                graph[path].append(
                    {
                        "kind": "route",
                        "symbol": row["method"] + " " + prefix + row["url"],
                        "handler": row["name"],
                        "target": path,
                        "definition": row["definition"],
                        "line": row["line"],
                        "registrations": via,
                    }
                )
