"""Inspect node marks and two allowed fields. No object construction, interpolation or includes."""

import re

import yaml
from yaml.nodes import MappingNode, ScalarNode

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
            value, at = mapping(options).get("image", (None, None))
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
        return rows
    except InvalidMapping as exc:
        return issue(exc.args[0])
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        return issue(mark.line + 1 if mark else 1)
