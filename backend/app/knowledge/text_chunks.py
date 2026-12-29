"""Whole physical lines. Byte ranges belong to the containing SnapshotFile."""

from bisect import bisect_right

from app.knowledge.reading import MAX_BYTES, MAX_LINES
from app.knowledge.source_text import SourceText

RULE = "physical-v1"


def split(data):
    if not data:
        return
    source = SourceText(data)
    starts = source.starts
    starts.append(len(data))
    i = 0
    while i < len(starts) - 1:
        limit = min(i + MAX_LINES, bisect_right(starts, starts[i] + MAX_BYTES, lo=i + 1) - 1)
        end = max(i + 1, limit)
        if end < len(starts) - 1:
            for line in range(end - 1, max(i, end - 10) - 1, -1):
                if not data[starts[line] : starts[line + 1]].strip():
                    end = line + 1
                    break
        yield {
            "first": i + 1,
            "last": end,
            "start": starts[i],
            "end": starts[end],
            "oversize": limit == i,
        }
        i = end
