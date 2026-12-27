"""Byte offsets are half-open. Physical lines are one-based and inclusive."""

import re
from array import array
from bisect import bisect_right


class SourceText:
    def __init__(self, data: bytes):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"invalid_utf8 at byte {exc.start}") from None
        self.data = data
        self.starts = array("I", [0])
        self.starts.extend(m.end() for m in re.finditer(rb"\r\n?|\n", data) if m.end() < len(data))

    def span(self, start: int, end: int) -> dict:
        if not 0 <= start <= end <= len(self.data) or any(
            i < len(self.data) and self.data[i] & 0xC0 == 0x80 for i in (start, end)
        ):
            raise ValueError("invalid byte range")
        return {
            "start": start,
            "end": end,
            "first": bisect_right(self.starts, start),
            "last": bisect_right(self.starts, max(start, end - 1)),
        }

    def lines(self, first: int, last: int) -> str:
        if not 1 <= first <= last <= len(self.starts):
            raise ValueError("invalid line range")
        end = self.starts[last] if last < len(self.starts) else len(self.data)
        return self.data[self.starts[first - 1] : end].decode("utf-8")
