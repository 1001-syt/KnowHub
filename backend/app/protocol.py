"""Internal wire version 1. Validate before using any message fields."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
Text = Annotated[str, StringConstraints(min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Envelope(Strict):
    version: Literal["1"]
    run_id: Id
    attempt_id: Id


class Run(Envelope):
    kind: Literal["run"]
    user_id: Id
    project_id: Id
    conversation_id: Id
    revision: Id
    question: Text


class Attempt(Envelope):
    kind: Literal["attempt"]
    state: Literal["started", "completed", "failed", "cancelled"]


class Evidence(Envelope):
    kind: Literal["evidence"]
    evidence_id: Id
    document_version: Id
    block_id: Id
    text: Text


class Search(Strict):
    name: Literal["search_project_documents"]
    query: Text


class Read(Strict):
    name: Literal["read_document_sections"]
    section_id: Id


Query = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Line = Annotated[int, Field(ge=1, le=2147483647)]


class Browse(Strict):
    name: Literal["browse_directory"]
    directory: str = Field(max_length=1024)


class Definition(Strict):
    name: Literal["find_definition"]
    symbol: Query


class Relations(Strict):
    name: Literal["query_relations"]
    kind: Literal["import", "reference", "call", "route", "model", "uncertain"]
    query: str = Field(max_length=256)


class SourceSearch(Strict):
    name: Literal["search_source"]
    query: Query


class Development(Strict):
    name: Literal["query_development"]
    source_id: int = Field(ge=0, le=2147483647)
    kind: Literal["commit", "issue", "request", "all"]
    state: Literal["open", "closed", "merged", "committed", "all"]
    since: str = Field(pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")
    until: str = Field(pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")

    @model_validator(mode="after")
    def check_dates(self):
        from datetime import date

        for value in (self.since, self.until):
            if value:
                date.fromisoformat(value)
        if self.until and self.since > self.until:
            raise ValueError("range")
        return self


class RecordRow(Strict):
    id: Id
    source_id: Line
    text: str = Field(max_length=4000)


class Lines(Strict):
    name: Literal["read_lines"]
    locator: Id
    first: Line
    last: Line

    @model_validator(mode="after")
    def check_range(self):
        if not 0 <= self.last - self.first < 60:
            raise ValueError("range")
        return self


class DirectoryRow(Strict):
    path: Text


class HitSpan(Strict):
    first: Line
    last: Line
    unread: list[Annotated[list[Line], Field(min_length=2, max_length=2)]] = Field(max_length=50)


class LocationRow(DirectoryRow):
    basis: Literal["text"] | None = None
    span: HitSpan | None = None
    locator: Id
    first: Line
    last: Line
    symbol: str | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.last < self.first:
            raise ValueError("unordered location")
        if "span" in self.model_fields_set:
            span = self.span
            if not span or not span.first <= self.first <= self.last <= span.last:
                raise ValueError("outside hit")
            excerpt = isinstance(self, ExcerptRow)
            if not excerpt and (span.first, span.last) != (self.first, self.last):
                raise ValueError("location")
            cursor = span.first
            for a, b in span.unread:
                if not cursor <= a <= b <= span.last or (
                    excerpt and a <= self.last and b >= self.first
                ):
                    raise ValueError("unread")
                cursor = b + 1
        return self


class ExcerptRow(LocationRow):
    id: Id
    text: str

    @model_validator(mode="after")
    def bounded(self):
        if self.last - self.first >= 60 or len(self.text.encode()) > 16384:
            raise ValueError("oversized excerpt")
        return self


class SourceResult(Envelope):
    kind: Literal["source_result"]
    request_id: Id
    rows: list[DirectoryRow | LocationRow | ExcerptRow | RecordRow] = Field(max_length=50)


class Tool(Envelope):
    kind: Literal["tool"]
    request_id: Id
    args: Annotated[
        Search | Read | Browse | Definition | Relations | SourceSearch | Lines | Development,
        Field(discriminator="name"),
    ]


class Event(Envelope):
    kind: Literal["event"]
    sequence: int = Field(ge=1, le=9007199254740991)
    event: Literal["status", "delta", "final"]
    text: Text


class Error(Envelope):
    kind: Literal["error"]
    code: Literal["timeout", "rate_limit", "auth", "network", "invalid", "internal"]
    retryable: bool


class Cancel(Envelope):
    kind: Literal["cancel"]
    reason: Literal["user", "access_revoked", "revision_changed", "timeout"]


Message = Annotated[
    Run | Attempt | Evidence | SourceResult | Tool | Event | Error | Cancel,
    Field(discriminator="kind"),
]
WIRE = TypeAdapter(Message)


def parse_message(raw: bytes) -> Message:
    if len(raw) > 65536:
        raise ValueError("message exceeds 64 KiB")
    return WIRE.validate_python(json.loads(raw.decode("utf-8")))
