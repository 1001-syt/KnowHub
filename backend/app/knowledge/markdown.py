from dataclasses import dataclass

from markdown_it import MarkdownIt


@dataclass(frozen=True)
class Block:
    kind: str
    text: str
    line: int
    level: int = 0
    title: str = ""


@dataclass(frozen=True)
class Parsed:
    text: str
    blocks: tuple[Block, ...]


def parse(raw: bytes) -> Parsed:
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip() or "\x00" in text:
        raise ValueError("empty or binary")
    tokens = (
        MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).parse(text)
    )
    lines = text.split("\n")
    blocks = []
    kinds = {
        "fence": "code",
        "code_block": "code",
        "ordered_list_open": "list",
        "bullet_list_open": "list",
        "blockquote_open": "quote",
        "table_open": "table",
        "heading_open": "heading",
        "hr": "rule",
    }
    for i, t in enumerate(tokens):
        if t.level or not t.map or t.nesting < 0:
            continue
        start, end = t.map
        kind = kinds.get(t.type, "paragraph")
        heading = kind == "heading"
        blocks.append(
            Block(
                kind,
                "\n".join(lines[start:end]),
                start + 1,
                int(t.tag[1]) if heading else 0,
                tokens[i + 1].content if heading else "",
            )
        )
    if not blocks:
        raise ValueError("no readable blocks")
    return Parsed(text, tuple(blocks))
