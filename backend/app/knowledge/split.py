"""IDs are scoped to a version. Section ID is its heading block, or 0 before headings."""

SIZE = 1000


def split(parsed):
    blocks = []
    chunks = []
    stack = []
    for index, block in enumerate(parsed.blocks, 1):
        if block.level:
            while stack and stack[-1][0] >= block.level:
                stack.pop()
            stack.append((block.level, index, block.title))
        section = stack[-1][1] if stack else 0
        title = " / ".join(item[2][:200] for item in stack)
        blocks.append(
            {
                "position": index,
                "section": section,
                "title": title,
                "line": block.line,
                "kind": block.kind,
                "body": block.text,
            }
        )
        if (
            chunks
            and chunks[-1]["section"] == section
            and len(chunks[-1]["body"]) + 2 + len(block.text) <= SIZE
        ):
            chunks[-1]["sources"].append(index)
            chunks[-1]["body"] += "\n\n" + block.text
            continue
        for start in range(0, len(block.text), SIZE):
            chunks.append(
                {
                    "position": len(chunks) + 1,
                    "section": section,
                    "title": title,
                    "sources": [index],
                    "body": block.text[start : start + SIZE],
                }
            )
    return blocks, chunks
