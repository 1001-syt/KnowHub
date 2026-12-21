"""Internal wire version 1. Validate before using any message fields."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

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


class Tool(Envelope):
    kind: Literal["tool"]
    request_id: Id
    args: Annotated[Search | Read, Field(discriminator="name")]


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
    Run | Attempt | Evidence | Tool | Event | Error | Cancel, Field(discriminator="kind")
]
WIRE = TypeAdapter(Message)


def parse_message(raw: bytes) -> Message:
    if len(raw) > 65536:
        raise ValueError("message exceeds 64 KiB")
    return WIRE.validate_python(json.loads(raw.decode("utf-8")))
