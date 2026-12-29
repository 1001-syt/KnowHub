"""Inspect node marks and allowed service fields. No object construction, interpolation or includes."""

import re

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

SERVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
IMAGE = re.compile(
    r"(?:[a-z0-9.-]+(?::\d{1,5})?/)?(?:[a-z0-9._-]+/)*[a-z0-9][a-z0-9._-]*"
    r"(?::[\w.-]{1,128})?(?:@sha256:[a-f0-9]{64})?",
    re.ASCII,
)


def issue(line):
    return [{"kind": "issue", "code": "invalid_manifest", "line": line}]


class InvalidMapping(ValueError):
    pass


def mapping(node):
    if not isinstance(node, MappingNode):
        raise InvalidMapping(node.start_mark.line + 1)
    fields = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or key.value in fields:
            raise InvalidMapping(key.start_mark.line + 1)
        fields[key.value] = (value, key.start_mark.line + 1)
    return fields


def extract(path, text):
    try:
        for event in yaml.parse(text, Loader=yaml.BaseLoader):
            if getattr(event, "anchor", None) or getattr(event, "tag", None):
                return issue(event.start_mark.line + 1)
        root = yaml.compose(text, Loader=yaml.BaseLoader)
        if not root:
            return issue(1)
        services = mapping(root).get("services")
        if services is None:
            return issue(1)
        rows = []
        for name, (options, line) in mapping(services[0]).items():
            if not SERVICE.fullmatch(name):
                return issue(line)
            fields = mapping(options)
            deps, _ = fields.get("depends_on", (None, None))
            requires = []
            if isinstance(deps, SequenceNode):
                requires = [
                    (n.value, n.start_mark.line + 1)
                    for n in deps.value
                    if isinstance(n, ScalarNode) and SERVICE.fullmatch(n.value)
                ]
            elif isinstance(deps, MappingNode):
                requires = [
                    (key, num) for key, (_, num) in mapping(deps).items() if SERVICE.fullmatch(key)
                ]
            value, at = fields.get("image", (None, None))
            image = None
            if (
                isinstance(value, ScalarNode)
                and len(value.value) <= 512
                and value.value not in ("null", "~")
                and IMAGE.fullmatch(value.value)
            ):
                image = value.value
            rows.append(
                {"kind": "service", "name": name, "image": image, "line": line, "image_line": at}
            )
            if requires:
                rows[-1]["requires"] = requires
        return rows
    except InvalidMapping as exc:
        return issue(exc.args[0])
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        return issue(mark.line + 1 if mark else 1)


def public_lines(data):
    """Only whole lines which carry exactly the parsed, approved YAML field."""
    from app.knowledge.sensitive import detect

    text = data.decode("utf-8-sig")
    if re.search(r"[\x0b\x0c\x1c-\x1e\x85\u2028\u2029]", text):
        return {}
    lines = re.split(r"\r\n?|\n", text)
    allowed = {}
    for f in extract("", text):
        if f["kind"] != "service":
            continue
        candidates = [(f["line"], f["name"], [f["name"] + ":"])]
        if f["image"]:
            image = f["image"]
            candidates.append(
                (
                    f["image_line"],
                    image,
                    ["image: " + image, 'image: "' + image + '"', "image: '" + image + "'"],
                )
            )
        groups = {}
        for dep, n in f.get("requires", []):
            groups.setdefault(n, []).append(dep)
        for n, deps in groups.items():
            patterns = ["depends_on: [" + ", ".join(deps) + "]"]
            if len(deps) == 1:
                patterns.extend(["- " + deps[0], deps[0] + ":"])
            candidates.append((n, " ".join(deps), patterns))
        for n, label, forms in candidates:
            raw = lines[n - 1].strip()
            if raw in forms and not detect(raw.encode()):
                allowed[n] = label
    return allowed
