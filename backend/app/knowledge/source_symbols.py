"""Indexes into symbols identify parents within one parse, independent of file paths."""


def field(node, name):
    return node.child_by_field_name(name)


def text(node):
    return node.text.decode() if node else None


def docstring(body):
    first = next((n for n in body.named_children if n.type != "comment"), None)
    if first and first.type == "expression_statement" and first.named_child_count == 1:
        literal = first.named_child(0)
        if literal.type in ("string", "concatenated_string"):
            return text(literal)
    return None


def python_definition(node, parent_kind):
    if node.type not in ("function_definition", "class_definition"):
        return
    kind = "class"
    if node.type == "function_definition":
        kind = "method" if parent_kind == "class" else "function"
        if node.child(0).type == "async":
            kind = "async_" + kind
    start = node.parent if node.parent.type == "decorated_definition" else node
    return start, {
        "kind": kind,
        "name": text(field(node, "name")),
        "parameters": text(field(node, "parameters")),
        "doc": docstring(field(node, "body")),
    }


def extract(source, root, language):
    symbols = [
        dict(
            kind="module",
            name="<module>",
            parent=None,
            doc=docstring(root) if language == "python" else None,
            **source.span(0, len(source.data)),
        )
    ]
    if language == "java":
        from app.knowledge.java_symbols import extract_java

        return extract_java(source, root, symbols)
    aliases = export_aliases(root) if language != "python" else {}
    imports = component_imports(root) if language == "tsx" else {}
    from collections import defaultdict

    from app.knowledge.source_bindings import collect

    shadows = defaultdict(set)
    bindings = []
    uses = []
    comments = []
    errors = []
    boundaries = []
    stack = [(n, 0) for n in reversed(root.named_children)]
    while stack:
        node, parent = stack.pop()
        if node.has_error or (
            node.type in ("function_definition", "class_definition")
            and not field(node, "body").named_child_count
        ):
            errors.append(source.span(node.start_byte, node.end_byte))
            continue
        if node.type in ("block", "statement_block", "class_body"):
            boundaries.extend(n.end_byte for n in node.named_children)
        if node.type == "comment":
            comments.append(source.span(node.start_byte, node.end_byte))
        definition = None
        if language == "python":
            definition = python_definition(node, symbols[parent]["kind"])
        else:
            definition = js_definition(node, aliases)
            if language == "tsx":
                jsx(source, node, symbols, parent, imports, uses)
        if definition:
            extent, attributes = definition
            symbols.append(
                dict(parent=parent, **attributes, **source.span(extent.start_byte, extent.end_byte))
            )
            parent = len(symbols) - 1
        collect(node, parent, bindings, shadows)
        stack.extend((child, parent) for child in reversed(node.named_children))
    if root.has_error and not errors:
        errors.append(source.span(0, len(source.data)))
        return {"symbols": symbols[:1], "uses": [], "errors": errors, "chunks": []}
    from app.knowledge.source_chunks import chunks

    parts = list(chunks(source, symbols, errors, boundaries))
    for use in bindings:
        scope = use["scope"]
        base = use["name"].partition(".")[0]
        use["hidden"] = False
        while scope is not None:
            if base in shadows[scope]:
                use["hidden"] = True
                break
            scope = symbols[scope]["parent"]
    return {
        "bindings": bindings,
        "symbols": symbols,
        "uses": uses,
        "errors": errors,
        "chunks": parts,
        "comments": comments,
    }


JS_KINDS = {
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "function_signature": "signature",
    "method_signature": "method_signature",
    "abstract_method_signature": "method_signature",
    "abstract_class_declaration": "class",
    "function_declaration": "function",
    "generator_function_declaration": "function",
    "class_declaration": "class",
    "method_definition": "method",
}
EXPRESSIONS = {
    "arrow_function": "arrow",
    "function_expression": "function",
    "generator_function": "function",
    "class": "class",
}


def export_aliases(root):
    aliases = {}
    for stmt in root.named_children:
        if stmt.type != "export_statement" or stmt.has_error or field(stmt, "source"):
            continue
        value = field(stmt, "value")
        if value and value.type == "identifier":
            aliases.setdefault(text(value), []).append("default")
        for clause in stmt.named_children:
            if clause.type == "export_clause":
                for item in clause.named_children:
                    if item.type == "export_specifier":
                        name = text(field(item, "name"))
                        aliases.setdefault(name, []).append(text(field(item, "alias")) or name)
    return aliases


def js_definition(node, aliases):
    kind = JS_KINDS.get(node.type)
    declaration = extent = node
    if node.type == "variable_declarator":
        value = field(node, "value")
        if not value or value.type not in EXPRESSIONS or field(node, "name").type != "identifier":
            return
        kind = EXPRESSIONS[value.type]
        declaration = node.parent
        if declaration.named_child_count == 1:
            extent = declaration
    elif node.type in EXPRESSIONS and node.parent.type == "export_statement":
        kind = EXPRESSIONS[node.type]
        value = node
    elif kind:
        value = node
    else:
        return
    name = text(field(node, "name")) or "<default>"
    wrapper = declaration.parent
    exports = []
    if wrapper.type == "export_statement":
        exports.append("default" if any(c.type == "default" for c in wrapper.children) else name)
        wrapper = wrapper.parent
    if wrapper.type == "program":
        exports.extend(aliases.get(name, ()))
    ambient = wrapper.type == "ambient_declaration"
    implemented = (
        not ambient
        and kind in {"function", "arrow", "class", "method"}
        and bool(field(value, "body"))
    )
    return extent, {
        "name": name,
        "kind": kind,
        "exports": exports,
        "generics": text(field(value, "type_parameters")),
        "implementation": implemented,
        "parameters": text(field(value, "parameters") or field(value, "parameter")),
    }


def component_imports(root):
    imports = {}
    for stmt in root.named_children:
        if stmt.type != "import_statement" or stmt.has_error:
            continue
        module = field(stmt, "source")
        if not module:
            continue
        source = text(module)[1:-1]
        for clause in stmt.named_children:
            if clause.type != "import_clause":
                continue
            for entry in clause.named_children:
                if entry.type == "identifier":
                    imports[text(entry)] = ("default", source)
                elif entry.type == "namespace_import":
                    imports[text(entry.named_child(0))] = ("*", source)
                elif entry.type == "named_imports":
                    for item in entry.named_children:
                        if item.type == "import_specifier":
                            name = text(field(item, "name"))
                            imports[text(field(item, "alias")) or name] = (name, source)
    return imports


def jsx(source, node, symbols, parent, imports, uses):
    if node.type not in ("jsx_opening_element", "jsx_self_closing_element"):
        return
    owner = symbols[parent]
    if owner["kind"] == "method" and owner["name"] == "render":
        owner = symbols[owner["parent"]]
    if owner["kind"] in ("function", "arrow", "class") and (
        owner["name"][:1].isupper() or owner["name"] == "<default>"
    ):
        owner["component"] = True
    name = text(field(node, "name"))
    if name and (name[0].isupper() or "." in name) and "-" not in name and ":" not in name:
        imported, module = imports.get(name.split(".")[0], (None, None))
        uses.append(
            dict(
                name=name,
                parent=parent,
                imported=imported,
                source=module,
                **source.span(node.start_byte, node.end_byte),
            )
        )
