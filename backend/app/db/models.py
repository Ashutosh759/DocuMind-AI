from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import get_settings
from app.db.base import Base

_JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")
_EMBEDDING_TYPE = Vector(get_settings().embedding_dimensions).with_variant(JSON(), "sqlite")


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Workspace(TimestampMixin, Base):
    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)

    collections: Mapped[list["Collection"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Collection.workspace_id",
    )
    documents: Mapped[list["Document"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Document.workspace_id",
    )
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Conversation.workspace_id",
    )
    usage_events: Mapped[list["UsageEvent"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="UsageEvent.workspace_id",
    )
    evaluation_runs: Mapped[list["EvaluationRun"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="EvaluationRun.workspace_id",
    )
    evaluation_results: Mapped[list["EvaluationResult"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="EvaluationResult.workspace_id",
    )


class Collection(TimestampMixin, Base):
    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_collections_workspace_id_id"),
        UniqueConstraint(
            "workspace_id",
            "name",
            name="uq_collections_workspace_name",
        ),
        CheckConstraint("length(trim(name)) > 0", name="name_not_blank"),
        Index("ix_collections_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    workspace: Mapped[Workspace] = relationship(
        back_populates="collections",
        foreign_keys=[workspace_id],
    )
    collection_documents: Mapped[list["CollectionDocument"]] = relationship(
        back_populates="collection",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="CollectionDocument.collection_id",
    )
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="collection",
        passive_deletes=True,
        foreign_keys="Conversation.collection_id",
    )


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_documents_workspace_id_id"),
        CheckConstraint("file_size > 0", name="file_size_positive"),
        CheckConstraint(
            "processing_status IN ('pending', 'processing', 'ready', 'failed')",
            name="processing_status_valid",
        ),
        CheckConstraint(
            "processing_stage IN "
            "('uploaded', 'queued', 'extracting_text', 'chunking', 'generating_embeddings', "
            "'indexing', 'ready', 'failed')",
            name="processing_stage_valid",
        ),
        Index("ix_documents_workspace_status", "workspace_id", "processing_status"),
        Index("ix_documents_workspace_created", "workspace_id", "created_at"),
        Index("ix_documents_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    processing_stage: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="uploaded",
        server_default="uploaded",
    )
    error_message: Mapped[str | None] = mapped_column(Text)

    workspace: Mapped[Workspace] = relationship(
        back_populates="documents",
        foreign_keys=[workspace_id],
    )
    collection_documents: Mapped[list["CollectionDocument"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="CollectionDocument.document_id",
    )
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Chunk.document_id",
    )
    citations: Mapped[list["Citation"]] = relationship(
        back_populates="document",
        passive_deletes=True,
        foreign_keys="Citation.document_id",
    )


class CollectionDocument(Base):
    __tablename__ = "collection_documents"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "collection_id",
            "document_id",
            name="uq_collection_documents_workspace_collection_document",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "collection_id"],
            ["collections.workspace_id", "collections.id"],
            ondelete="CASCADE",
            name="fk_collection_documents_scope_collection",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_collection_documents_scope_document",
        ),
        Index("ix_collection_documents_workspace_document", "workspace_id", "document_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    collection_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    collection: Mapped[Collection] = relationship(
        back_populates="collection_documents",
        foreign_keys=[collection_id],
    )
    document: Mapped[Document] = relationship(
        back_populates="collection_documents",
        foreign_keys=[document_id],
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "document_id",
            "chunk_index",
            name="uq_chunks_workspace_document_index",
        ),
        UniqueConstraint(
            "workspace_id",
            "document_id",
            "id",
            name="uq_chunks_workspace_document_id",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_chunks_scope_document",
        ),
        CheckConstraint("chunk_index >= 0", name="chunk_index_nonnegative"),
        CheckConstraint("token_count >= 0", name="token_count_nonnegative"),
        CheckConstraint("page_number IS NULL OR page_number > 0", name="page_number_positive"),
        Index("ix_chunks_workspace_document", "workspace_id", "document_id"),
        Index(
            "ix_chunks_embedding_cosine",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_where=text("embedding IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer)
    section_heading: Mapped[str | None] = mapped_column(String(512))
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        _JSON_TYPE,
        nullable=False,
        default=dict,
        server_default="{}",
    )
    embedding: Mapped[list[float] | None] = mapped_column(_EMBEDDING_TYPE)

    document: Mapped[Document] = relationship(
        back_populates="chunks",
        foreign_keys=[document_id],
    )
    citations: Mapped[list["Citation"]] = relationship(
        back_populates="chunk",
        passive_deletes=True,
        foreign_keys="Citation.chunk_id",
    )


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_conversations_workspace_id_id"),
        CheckConstraint("message_sequence >= 0", name="message_sequence_nonnegative"),
        CheckConstraint(
            "(active_turn_token IS NULL) = (active_turn_expires_at IS NULL)",
            name="active_turn_lease_consistent",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "collection_id"],
            ["collections.workspace_id", "collections.id"],
            name="fk_conversations_scope_collection",
        ),
        Index("ix_conversations_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    collection_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collections.id", ondelete="SET NULL"),
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="New conversation")
    message_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    active_turn_token: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    active_turn_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    workspace: Mapped[Workspace] = relationship(
        back_populates="conversations",
        foreign_keys=[workspace_id],
    )
    collection: Mapped[Collection | None] = relationship(
        back_populates="conversations",
        foreign_keys=[collection_id],
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Message.conversation_id",
        order_by="Message.sequence_number",
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_messages_workspace_id_id"),
        UniqueConstraint(
            "workspace_id",
            "conversation_id",
            "sequence_number",
            name="uq_messages_conversation_sequence",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_messages_scope_conversation",
        ),
        CheckConstraint("role IN ('user', 'assistant', 'system')", name="role_valid"),
        CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="input_tokens_nonnegative",
        ),
        CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="output_tokens_nonnegative",
        ),
        Index(
            "ix_messages_workspace_conversation_sequence",
            "workspace_id",
            "conversation_id",
            "sequence_number",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    conversation: Mapped[Conversation] = relationship(
        back_populates="messages",
        foreign_keys=[conversation_id],
    )
    citations: Mapped[list["Citation"]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="Citation.message_id",
    )
    usage_events: Mapped[list["UsageEvent"]] = relationship(
        back_populates="message",
        passive_deletes=True,
        foreign_keys="UsageEvent.message_id",
    )


class Citation(Base):
    __tablename__ = "citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="CASCADE",
            name="fk_citations_scope_message",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_citations_scope_document",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "document_id", "chunk_id"],
            ["chunks.workspace_id", "chunks.document_id", "chunks.id"],
            ondelete="CASCADE",
            name="fk_citations_scope_chunk_document",
        ),
        Index("ix_citations_workspace_message", "workspace_id", "message_id"),
        Index("ix_citations_workspace_chunk", "workspace_id", "chunk_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    message_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chunks.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    quoted_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    message: Mapped[Message] = relationship(
        back_populates="citations",
        foreign_keys=[message_id],
    )
    chunk: Mapped[Chunk] = relationship(
        back_populates="citations",
        foreign_keys=[chunk_id],
    )
    document: Mapped[Document] = relationship(
        back_populates="citations",
        foreign_keys=[document_id],
    )


class UsageEvent(Base):
    __tablename__ = "usage_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="SET NULL (message_id)",
            name="fk_usage_events_scope_message",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="input_tokens_nonnegative",
        ),
        CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="output_tokens_nonnegative",
        ),
        CheckConstraint("estimated_cost IS NULL OR estimated_cost >= 0", name="cost_nonnegative"),
        CheckConstraint("latency_ms >= 0", name="latency_nonnegative"),
        Index("ix_usage_events_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    message_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
    )
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    workspace: Mapped[Workspace] = relationship(
        back_populates="usage_events",
        foreign_keys=[workspace_id],
    )
    message: Mapped[Message | None] = relationship(
        back_populates="usage_events",
        foreign_keys=[message_id],
    )


class DailyUsageCounter(Base):
    """Atomic user and global demo budgets; keys include metric and UTC day."""

    __tablename__ = "daily_usage_counters"
    __table_args__ = (
        CheckConstraint("used_units >= 0", name="used_units_nonnegative"),
    )

    counter_key: Mapped[str] = mapped_column(String(220), primary_key=True)
    used_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_evaluation_runs_workspace_id_id"),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="status_valid",
        ),
        Index("ix_evaluation_runs_workspace_created", "workspace_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(
        _JSON_TYPE,
        nullable=False,
        default=dict,
        server_default="{}",
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="pending",
        server_default="pending",
    )

    workspace: Mapped[Workspace] = relationship(
        back_populates="evaluation_runs",
        foreign_keys=[workspace_id],
    )
    results: Mapped[list["EvaluationResult"]] = relationship(
        back_populates="evaluation_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="EvaluationResult.evaluation_run_id",
    )


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "evaluation_run_id"],
            ["evaluation_runs.workspace_id", "evaluation_runs.id"],
            ondelete="CASCADE",
            name="fk_evaluation_results_scope_run",
        ),
        CheckConstraint("hit_rate IS NULL OR hit_rate BETWEEN 0 AND 1", name="hit_rate_range"),
        CheckConstraint(
            "faithfulness_score IS NULL OR faithfulness_score BETWEEN 0 AND 1",
            name="faithfulness_range",
        ),
        CheckConstraint(
            "correctness_score IS NULL OR correctness_score BETWEEN 0 AND 1",
            name="correctness_range",
        ),
        CheckConstraint(
            "precision_at_k IS NULL OR precision_at_k BETWEEN 0 AND 1",
            name="precision_at_k_range",
        ),
        CheckConstraint(
            "recall_at_k IS NULL OR recall_at_k BETWEEN 0 AND 1",
            name="recall_at_k_range",
        ),
        CheckConstraint("mrr IS NULL OR mrr BETWEEN 0 AND 1", name="mrr_range"),
        CheckConstraint(
            "ndcg_at_k IS NULL OR ndcg_at_k BETWEEN 0 AND 1",
            name="ndcg_at_k_range",
        ),
        CheckConstraint(
            "answer_token_f1 IS NULL OR answer_token_f1 BETWEEN 0 AND 1",
            name="answer_token_f1_range",
        ),
        Index("ix_evaluation_results_workspace_run", "workspace_id", "evaluation_run_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    evaluation_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("evaluation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    expected_answer: Mapped[str | None] = mapped_column(Text)
    actual_answer: Mapped[str | None] = mapped_column(Text)
    expected_source: Mapped[str | None] = mapped_column(Text)
    retrieved_sources: Mapped[list[dict[str, Any]]] = mapped_column(
        _JSON_TYPE,
        nullable=False,
        default=list,
        server_default="[]",
    )
    hit_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    faithfulness_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    correctness_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    precision_at_k: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    recall_at_k: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    mrr: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    ndcg_at_k: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    answer_token_f1: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    citation_validity: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    workspace: Mapped[Workspace] = relationship(
        back_populates="evaluation_results",
        foreign_keys=[workspace_id],
    )
    evaluation_run: Mapped[EvaluationRun] = relationship(
        back_populates="results",
        foreign_keys=[evaluation_run_id],
    )


class BackgroundJob(TimestampMixin, Base):
    __tablename__ = "background_jobs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_background_jobs_workspace_id_id"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_background_jobs_scope_document",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "evaluation_run_id"],
            ["evaluation_runs.workspace_id", "evaluation_runs.id"],
            ondelete="CASCADE",
            name="fk_background_jobs_scope_evaluation_run",
        ),
        CheckConstraint(
            "job_type IN ('document_index', 'evaluation')",
            name="job_type_valid",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        CheckConstraint("max_attempts > 0", name="max_attempts_positive"),
        CheckConstraint(
            "(job_type = 'document_index' AND document_id IS NOT NULL "
            "AND evaluation_run_id IS NULL) OR "
            "(job_type = 'evaluation' AND evaluation_run_id IS NOT NULL "
            "AND document_id IS NULL)",
            name="job_target_matches_type",
        ),
        Index(
            "ix_background_jobs_claim",
            "status",
            "next_run_at",
            "lease_expires_at",
            "created_at",
        ),
        Index(
            "uq_background_jobs_active_document_index",
            "workspace_id",
            "document_id",
            unique=True,
            postgresql_where=text(
                "job_type = 'document_index' AND status IN ('queued', 'running') "
                "AND document_id IS NOT NULL"
            ),
            sqlite_where=text(
                "job_type = 'document_index' AND status IN ('queued', 'running') "
                "AND document_id IS NOT NULL"
            ),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    evaluation_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="queued", server_default="queued"
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        _JSON_TYPE, nullable=False, default=dict, server_default="{}"
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(_JSON_TYPE)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default="3"
    )
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
