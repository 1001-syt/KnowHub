"""Lexical candidates only. Never infer receiver types from method names."""

from collections import defaultdict

from app.knowledge.source_symbols import field, text


def collect(node, parent, uses, shadows):
    typ = node.type
    if parent and typ in ("import_statement", "import_from_statement"):
        for item in node.children_by_field_name("name"):
            shadows[parent].add(text(field(item, "alias") or item).split(".")[0])
    if typ in ("call", "call_expression") and field(node, "function").type not in (
        "identifier",
        "attribute",
        "member_expression",
    ):
        uses.append(
            {"name": "<dynamic>", "scope": parent, "line": node.start_point.row + 1, "call": True}
        )
    if typ in ("identifier", "shorthand_property_identifier"):
        p = node.parent
        if (
            (p.type == "arrow_function" and node == field(p, "parameter"))
            or p.type
            in (
                "formal_parameters",
                "parameters",
                "required_parameter",
                "optional_parameter",
                "typed_parameter",
                "default_parameter",
                "as_pattern_target",
                "pattern_list",
                "tuple_pattern",
                "list_pattern",
                "object_pattern",
            )
            or (
                p.type
                in (
                    "assignment",
                    "assignment_expression",
                    "augmented_assignment",
                    "for_statement",
                    "variable_declarator",
                    "named_expression",
                )
                and node in (field(p, "left"), field(p, "name"))
            )
        ):
            shadows[parent].add(text(node))
            return
        if p.type in (
            "attribute",
            "member_expression",
            "dotted_name",
            "aliased_import",
            "import_specifier",
            "import_clause",
            "namespace_import",
            "keyword_argument",
        ) or (node == field(p, "name") and not p.type.startswith("jsx_")):
            return
    elif typ not in ("attribute", "member_expression"):
        return
    if node.end_byte - node.start_byte > 256:
        return
    name = text(node)
    if name.count(".") > 1 or "(" in name:
        return
    p = node.parent
    uses.append(
        {
            "name": name,
            "scope": parent,
            "line": node.start_point.row + 1,
            "call": p.type in ("call", "call_expression") and field(p, "function") == node,
        }
    )


def references(analyses, graph, keep):
    names = defaultdict(list)
    for path, data in analyses.items():
        for sym in data["symbols"][1:]:
            names[path, sym["parent"], sym["name"]].append(sym)
            if not sym["parent"]:
                for alias in sym.get("exports", [sym["name"]]):
                    names[path, None, alias].append(sym)
    for path, data in analyses.items():
        if path in keep:
            continue
        imports = defaultdict(list)
        for edge in graph[path]:
            imports[edge["local"]].append(edge)
        for use in data.get("bindings", []):
            base, _, attr = use["name"].partition(".")
            scope = use["scope"]
            owner = data["symbols"][scope]
            target = path
            local_scope = scope
            while local_scope and not names.get((path, local_scope, base)):
                local_scope = data["symbols"][local_scope]["parent"]
            if local_scope and not attr and not use["hidden"]:
                candidates = names[path, local_scope, base]
            elif attr and base in ("self", "this") and owner["kind"].endswith("method"):
                candidates = names.get((path, owner["parent"], attr), [])
            elif use["hidden"]:
                candidates = []
            elif base in imports:
                edge = imports[base][0]
                target = edge["target"]
                key = edge["member"] or attr
                if (
                    len(imports[base]) != 1
                    or (attr and edge["member"])
                    or names.get((path, 0, base))
                ):
                    target = None
                candidates = names.get((target, None, key), [])
            elif not attr:
                candidates = names.get((path, 0, base), [])
            else:
                candidates = []
            if len(candidates) != 1:
                if use["call"]:
                    graph[path].append(
                        {
                            "kind": "uncertain",
                            "target": None,
                            "symbol": use["name"],
                            "line": use["line"],
                            "caller": owner["name"],
                            "origin": owner["first"],
                        }
                    )
                continue
            sym = candidates[0]
            graph[path].append(
                {
                    "kind": "reference",
                    "target": target,
                    "definition": sym["first"],
                    "symbol": sym["name"],
                    "line": use["line"],
                    "caller": owner["name"],
                    "origin": owner["first"],
                }
            )
            if (
                use["call"]
                and scope
                and owner["kind"]
                in ("function", "async_function", "arrow", "method", "async_method")
                and sym.get("implementation", True)
            ):
                graph[path].append(
                    {
                        **graph[path][-1],
                        "kind": "uncertain" if attr and base in ("self", "this") else "call",
                    }
                )
