"""Partition original byte ranges. Never include a sibling's code or malformed statements."""

from bisect import bisect_right

MAX_LINES = 60
MAX_BYTES = 8192
RULE = "statements-v1"


def split(source, boundaries, start, stop):
    while start < stop:
        line = bisect_right(source.starts, start) - 1
        limit = min(stop, start + MAX_BYTES)
        if line + MAX_LINES < len(source.starts):
            limit = min(limit, source.starts[line + MAX_LINES])
        if limit != stop:
            # Prefer whole statement groups, then physical lines, then UTF-8 boundaries.
            index = bisect_right(boundaries, limit)
            line_end = source.starts[bisect_right(source.starts, limit) - 1]
            if index and boundaries[index - 1] > start:
                limit = boundaries[index - 1]
            elif line_end > start:
                limit = line_end
            else:
                while source.data[limit] & 0xC0 == 0x80:
                    limit -= 1
                if source.data[limit - 1 : limit + 1] == b"\r\n":
                    limit -= 1
        yield source.span(start, limit)
        start = limit


def chunks(source, symbols, errors, boundaries):
    # Definition intervals are properly nested. Closing events precede adjacent openings.
    events = []
    for index, region in enumerate(symbols + errors):
        if region["start"] < region["end"]:
            events.append((region["start"], 1, index))
            events.append((region["end"], 0, -index))
    boundaries.sort()
    active = []
    previous = 0
    for point, opening, index in sorted(events):
        if (
            previous < point
            and active
            and active[-1] < len(symbols)
            and source.data[previous:point].strip()
        ):
            for part in split(source, boundaries, previous, point):
                yield dict(parent=active[-1], **part)
        if opening:
            active.append(index)
        else:
            active.pop()
        previous = point


def version_chunks(analysis, version_id):
    return [dict(part, version_id=version_id) for part in analysis["chunks"]]
