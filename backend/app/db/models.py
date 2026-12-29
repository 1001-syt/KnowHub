from datetime import UTC, datetime

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyBaseAccessTokenTable
from sqlalchemy import (
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.dialects.mysql import JSON, LONGTEXT
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class User(SQLAlchemyBaseUserTable[int], Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    must_change: Mapped[bool] = mapped_column(default=True)


class LoginToken(SQLAlchemyBaseAccessTokenTable[int], Base):
    __tablename__ = "login_tokens"
    token: Mapped[str] = mapped_column(String(43, collation="utf8mb4_bin"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(
        index=True, default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class LoginLimit(Base):
    __tablename__ = "login_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    until: Mapped[int]
    attempts: Mapped[int]


class Audit(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(48))
    target_id: Mapped[int]
    project_id: Mapped[int | None]
    result: Mapped[str] = mapped_column(String(16), default="success")
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class Project(Base):
    last_deletion_revision: Mapped[int] = mapped_column(server_default="0")
    revision: Mapped[int] = mapped_column(server_default="0")
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(String(1000), default="")
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


class Membership(Base):
    __tablename__ = "memberships"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(Enum("owner", "member"))


class Conversation(Base):
    active_job_id: Mapped[str | None] = mapped_column(String(32))
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    )
    updated_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None, microsecond=0),
        onupdate=lambda: datetime.now(UTC).replace(tzinfo=None, microsecond=0),
    )


class Job(Base):
    last_event: Mapped[int] = mapped_column(server_default="0")
    revision: Mapped[int | None]
    __tablename__ = "jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "revision"],
            ["knowledge_revisions.project_id", "knowledge_revisions.number"],
            name="fk_job_revision",
        ),
        UniqueConstraint("project_id", "user_id", "kind", "request_key"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"))
    kind: Mapped[str] = mapped_column(Enum("answer", "import", "overview", "source"))
    request_key: Mapped[str] = mapped_column(String(128, collation="utf8mb4_bin"))
    state: Mapped[str] = mapped_column(
        Enum("queued", "running", "succeeded", "failed", "cancelled"), default="queued"
    )
    attempt_id: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(default=0)
    reason: Mapped[str | None] = mapped_column(String(64))
    result_ref: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Attempt(Base):
    lease_until: Mapped[datetime] = mapped_column(server_default="2000-01-01 00:00:00")
    deadline: Mapped[datetime] = mapped_column(server_default="2000-01-01 00:00:00")
    __tablename__ = "job_attempts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    state: Mapped[str] = mapped_column(Enum("running", "succeeded", "failed", "cancelled"))
    reason: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    ended_at: Mapped[datetime | None]


class Outbox(Base):
    __tablename__ = "job_outbox"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    sent_at: Mapped[datetime | None]


class Revision(Base):
    snapshots: Mapped[dict | None] = mapped_column(JSON)
    source_pending: Mapped[bool] = mapped_column(server_default="0")
    __tablename__ = "knowledge_revisions"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)


class RevisionEntry(Base):
    __tablename__ = "revision_entries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "number"],
            ["knowledge_revisions.project_id", "knowledge_revisions.number"],
        ),
    )
    project_id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int]


@event.listens_for(Session, "before_flush")
def protect_revisions(session, context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, (Revision, RevisionEntry)):
            raise TypeError("immutable revision")
    pending = {(r.project_id, r.number) for r in session.new if isinstance(r, RevisionEntry)}
    for pid, number in pending:
        if number <= session.get(Project, pid).revision:
            raise ValueError("closed revision")


class JobEvent(Base):
    __tablename__ = "job_events"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("job_attempts.id"))
    kind: Mapped[str] = mapped_column(Enum("status", "delta"))
    text: Mapped[str] = mapped_column(String(8192))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("project_id", "path"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"))
    current_id: Mapped[int | None]
    deleted_at: Mapped[datetime | None]


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    number: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime]
    published_at: Mapped[datetime]


class ImportBatch(Base):
    overview_pending: Mapped[bool] = mapped_column(server_default="0")
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), unique=True)
    uploaded_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )


class ImportItem(Base):
    __tablename__ = "import_items"
    __table_args__ = (UniqueConstraint("batch_id", "path"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"))
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"))
    digest: Mapped[str | None] = mapped_column(String(64))
    stage: Mapped[str | None] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(
        Enum("pending", "parsing", "indexing", "published", "unchanged", "failed"),
        default="pending",
    )
    error: Mapped[str | None] = mapped_column(String(64))
    version_id: Mapped[int | None] = mapped_column(ForeignKey("document_versions.id"))


@event.listens_for(Session, "before_flush")
def protect_versions(session, context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(
            row,
            (
                DocumentVersion,
                Normalized,
                SourceBlock,
                Chunk,
                SourcePolicy,
                FileVersion,
                SourceAnalysis,
                SourceEvidence,
                DevelopmentEvidence,
            ),
        ):
            raise TypeError("immutable version")


class Normalized(Base):
    __tablename__ = "normalized_text"
    version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id"), primary_key=True)
    body: Mapped[str] = mapped_column(LONGTEXT)


class SourceBlock(Base):
    __tablename__ = "source_blocks"
    version_id: Mapped[int] = mapped_column(
        ForeignKey("normalized_text.version_id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    section: Mapped[int]
    title: Mapped[str] = mapped_column(String(1280))
    line: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(LONGTEXT)


class Chunk(Base):
    terms: Mapped[str] = mapped_column(Text)
    __table_args__ = (
        Index(
            "ft_chunks",
            "title",
            "body",
            "terms",
            mysql_prefix="FULLTEXT",
            mysql_with_parser="ngram",
        ),
    )
    __tablename__ = "document_chunks"
    version_id: Mapped[int] = mapped_column(
        ForeignKey("normalized_text.version_id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    section: Mapped[int]
    title: Mapped[str] = mapped_column(String(1280))
    sources: Mapped[list[int]] = mapped_column(JSON)
    body: Mapped[str] = mapped_column(String(1000))


class ModelConfiguration(Base):
    __tablename__ = "model_configurations"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(48))
    address: Mapped[str] = mapped_column(String(256))
    model: Mapped[str] = mapped_column(String(128))
    encrypted_key: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    verified: Mapped[bool] = mapped_column(default=False)
    # MySQL permits multiple NULLs. Only one configuration may be active.
    active: Mapped[bool | None] = mapped_column(unique=True)


class Question(Base):
    __tablename__ = "questions"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_configurations.id"))
    text: Mapped[str] = mapped_column(String(2000))


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("job_attempts.id"))
    version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id"))
    position: Mapped[int]
    blocks: Mapped[list[int]] = mapped_column(JSON)


class Answer(Base):
    __tablename__ = "answers"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    content: Mapped[list[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Guide(Base):
    __tablename__ = "guides"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "revision", "model_id", "prompt", name="uq_guide_configuration"
        ),
    )
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    revision: Mapped[int]
    model_id: Mapped[int] = mapped_column(ForeignKey("model_configurations.id"))
    prompt: Mapped[str] = mapped_column(String(32))
    generated_at: Mapped[datetime]
    uploaded_at: Mapped[datetime]
    published_at: Mapped[datetime]
    content: Mapped[dict] = mapped_column(JSON)


class Point(Base):
    __tablename__ = "guide_points"
    version_id: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    __table_args__ = (
        ForeignKeyConstraint(
            ["version_id", "position"], ["document_chunks.version_id", "document_chunks.position"]
        ),
    )
    excerpt: Mapped[str] = mapped_column(Text)


class Source(Base):
    __tablename__ = "sources"
    comparison: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint("project_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(Enum("directory", "zip", "github", "gitlab"))
    name: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(server_default="1")


class SourcePath(Base):
    __tablename__ = "source_paths"
    __table_args__ = (
        UniqueConstraint("source_id", "path"),
        UniqueConstraint("source_id", "id", name="uq_path_source_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"))


class SourceReader(Base):
    __tablename__ = "source_readers"
    __table_args__ = (
        Index("ix_source_readers_member", "project_id", "user_id"),
        ForeignKeyConstraint(["project_id", "source_id"], ["sources.project_id", "sources.id"]),
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["memberships.project_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
    )
    source_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int]


class SourcePolicy(Base):
    __tablename__ = "source_policies"
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )
    paths_symbols: Mapped[bool] = mapped_column(server_default="0")
    documents: Mapped[bool] = mapped_column(server_default="0")
    code: Mapped[bool] = mapped_column(server_default="0")
    development: Mapped[bool] = mapped_column(server_default="0")


class SourceStage(Base):
    records: Mapped[list | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    remote: Mapped[dict | None] = mapped_column(JSON)
    __tablename__ = "source_stages"
    review: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("source_id", "id", name="uq_stage_source_id"),
        ForeignKeyConstraint(["project_id", "source_id"], ["sources.project_id", "sources.id"]),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int]
    source_id: Mapped[int]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(String(16), default="preview")
    items: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class SourceRequest(Base):
    seal: Mapped[dict | None] = mapped_column(JSON)
    __tablename__ = "source_requests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    stage_id: Mapped[str] = mapped_column(ForeignKey("source_stages.id"), unique=True)
    decisions: Mapped[dict] = mapped_column(JSON)
    token: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime]


class FileVersion(Base):
    __tablename__ = "file_versions"
    __table_args__ = (
        UniqueConstraint("stage_id", "path_id"),
        Index("ix_file_version_path", "source_id", "path_id"),
        ForeignKeyConstraint(
            ["source_id", "stage_id"], ["source_stages.source_id", "source_stages.id"]
        ),
        ForeignKeyConstraint(
            ["source_id", "path_id"], ["source_paths.source_id", "source_paths.id"]
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int]
    stage_id: Mapped[str] = mapped_column(String(32))
    path_id: Mapped[int]
    category: Mapped[str] = mapped_column(String(16))
    size: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    facts: Mapped[list | None] = mapped_column(JSON)


class SourceAnalysis(Base):
    """Immutable, path-independent parse data. Never share it between sources."""

    __tablename__ = "source_analyses"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "digest", "language", "parser", "rule", name="uq_source_analysis"
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    digest: Mapped[str] = mapped_column(String(64))
    language: Mapped[str] = mapped_column(String(16))
    parser: Mapped[str] = mapped_column(String(120))
    rule: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class SnapshotFile(Base):
    """The confirmed request identifies one snapshot. Null means still to archive."""

    __tablename__ = "snapshot_files"
    request_id: Mapped[str] = mapped_column(ForeignKey("source_requests.id"), primary_key=True)
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"), primary_key=True)
    version_id: Mapped[int | None] = mapped_column(ForeignKey("file_versions.id"))
    moved_from: Mapped[str | None] = mapped_column(String(640))
    analysis_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_analyses.id", name="fk_snapshot_analysis")
    )
    analysis: Mapped[dict | None] = mapped_column(JSON)
    parser_error: Mapped[str | None] = mapped_column(String(32))

    indexed_rows: Mapped[int | None]


class SourceHit(Base):
    __tablename__ = "source_hits"
    __table_args__ = (
        Index("ix_hit_name", "snapshot_id", "name", mysql_length={"name": 160}),
        Index("ix_hit_version", "snapshot_id", "version_id"),
        Index(
            "ft_source",
            "path",
            "name",
            "terms",
            "notes",
            "body",
            mysql_prefix="FULLTEXT",
            mysql_with_parser="ngram",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("source_requests.id"))
    version_id: Mapped[int] = mapped_column(ForeignKey("file_versions.id"))
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"))
    name: Mapped[str] = mapped_column(LONGTEXT(collation="utf8mb4_0900_bin"))
    owner: Mapped[str] = mapped_column(LONGTEXT(collation="utf8mb4_0900_bin"))
    terms: Mapped[str] = mapped_column(LONGTEXT(collation="utf8mb4_0900_bin"))
    notes: Mapped[str] = mapped_column(LONGTEXT(collation="utf8mb4_0900_bin"))
    body: Mapped[str] = mapped_column(LONGTEXT(collation="utf8mb4_0900_bin"))
    kind: Mapped[str] = mapped_column(String(32))
    first: Mapped[int]
    last: Mapped[int]


class DevelopmentEvidence(Base):
    __tablename__ = "development_evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("job_attempts.id"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("source_requests.id"))
    position: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))


class SourceEvidence(Base):
    __tablename__ = "source_evidence"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("job_attempts.id"))
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("source_requests.id"))
    version_id: Mapped[int] = mapped_column(ForeignKey("file_versions.id"))
    path: Mapped[str] = mapped_column(String(640, collation="utf8mb4_0900_bin"))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    symbol: Mapped[str | None] = mapped_column(LONGTEXT)
    first: Mapped[int]
    last: Mapped[int]
    start: Mapped[int]
    end: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))


class SourceGuide(Base):
    """One shared generation per effective scope, independent of the first reader."""

    __tablename__ = "source_guides"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "revision"],
            ["knowledge_revisions.project_id", "knowledge_revisions.number"],
        ),
    )
    project_id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), unique=True)
    generated_at: Mapped[datetime | None]
    content: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Repository(Base):
    since: Mapped[str | None] = mapped_column(String(10))
    until: Mapped[str | None] = mapped_column(String(10))
    __tablename__ = "repositories"
    status: Mapped[str] = mapped_column(String(24), default="ready")
    attempts: Mapped[int] = mapped_column(default=0)
    minutes: Mapped[int] = mapped_column(default=0)
    next_at: Mapped[datetime | None]
    success_at: Mapped[datetime | None]
    generation: Mapped[int] = mapped_column(default=1)
    stage: Mapped[str | None] = mapped_column(String(32))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    address: Mapped[str] = mapped_column(String(128))
    repository: Mapped[str] = mapped_column(String(512))
    remote_id: Mapped[str] = mapped_column(String(64))
    branch: Mapped[str] = mapped_column(String(255))
    scope: Mapped[str] = mapped_column(String(640))
    encrypted: Mapped[str] = mapped_column(Text)


class RepositoryGrant(Base):
    __tablename__ = "repository_grants"
    source_id: Mapped[int] = mapped_column(ForeignKey("repositories.source_id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    encrypted: Mapped[str] = mapped_column(Text)


class KnowledgeEntry(Base):
    """Project-scoped annotations. A correction appends a new event."""

    __tablename__ = "knowledge_entries"
    __table_args__ = (Index("ix_knowledge_subject", "project_id", "action", "subject"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(24))
    subject: Mapped[str] = mapped_column(String(128))
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    )
