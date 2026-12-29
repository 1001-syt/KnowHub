"""Java declarations only. Keep valid siblings of broken members."""

from app.knowledge.source_chunks import chunks
from app.knowledge.source_symbols import field, text

TYPES = {
    "class_declaration": "class",
    "record_declaration": "record",
    "interface_declaration": "interface",
    "annotation_type_declaration": "annotation",
    "enum_declaration": "enum",
}
MEMBERS = {
    "method_declaration": "method",
    "constructor_declaration": "constructor",
    "compact_constructor_declaration": "constructor",
    "annotation_type_element_declaration": "method",
}


def extract_java(source, root, symbols):
    errors, comments, boundaries = [], [], []
    stack = [(child, 0) for child in reversed(root.named_children)]
    while stack:
        node, parent = stack.pop()
        kind = node.type
        region = source.span(node.start_byte, node.end_byte)
        if kind in ("line_comment", "block_comment"):
            comments.append(region)
            continue
        if node.is_error or node.is_missing or (kind in MEMBERS and node.has_error):
            errors.append(region)
            continue
        if kind in TYPES or kind in MEMBERS:
            name = field(node, "name")
            if not name or name.is_missing or name.has_error or (kind in MEMBERS and not parent):
                errors.append(region)
                continue
            symbols.append(
                dict(
                    parent=parent,
                    name=text(name),
                    kind=TYPES.get(kind) or MEMBERS[kind],
                    parameters=text(field(node, "parameters")),
                    **region,
                )
            )
            parent = len(symbols) - 1
        if kind == "class_body" and node.parent.type in (
            "object_creation_expression",
            "enum_constant",
        ):
            # Anonymous implementations do not belong to the enclosing named class.
            continue
        if kind in ("block", "class_body", "interface_body", "enum_body"):
            boundaries.extend(c.end_byte for c in node.named_children)
        for child in reversed(node.children):
            if child.is_named or child.is_missing:
                stack.append((child, parent))
    if root.has_error and not errors:
        errors.append(source.span(0, len(source.data)))
    return {
        "symbols": symbols,
        "comments": comments,
        "errors": errors,
        "bindings": [],
        "uses": [],
        "chunks": list(chunks(source, symbols, errors, boundaries)),
    }
