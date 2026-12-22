"""Create workspace-scoped DocuMind database foundation.

Revision ID: 0001_database_foundation
Revises:
Create Date: 2026-12-21
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_database_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INITIAL_EMBEDDING_DIMENSIONS = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_workspaces"),
    )
    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_collections_name_not_blank"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_collections_workspace_id_workspaces"),
        sa.PrimaryKeyConstraint("id", name="pk_collections"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_collections_workspace_id_id"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_collections_workspace_name"),
    )
    op.create_index("ix_collections_workspace_created", "collections", ["workspace_id", "created_at"], unique=False)

    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("processing_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("processing_stage", sa.String(length=32), server_default="uploaded", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        sa.CheckConstraint("processing_stage IN ('uploaded', 'extracting_text', 'chunking', 'generating_embeddings', 'indexing', 'ready', 'failed')", name="ck_documents_processing_stage_valid"),
        sa.CheckConstraint("processing_status IN ('pending', 'processing', 'ready', 'failed')", name="ck_documents_processing_status_valid"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_documents_workspace_id_workspaces"),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_documents_workspace_id_id"),
    )
    op.create_index("ix_documents_workspace_created", "documents", ["workspace_id", "created_at"], unique=False)
    op.create_index("ix_documents_workspace_status", "documents", ["workspace_id", "processing_status"], unique=False)

    op.create_table(
        "collection_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="CASCADE", name="fk_collection_documents_collection_id_collections"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE", name="fk_collection_documents_document_id_documents"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_collection_documents_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "collection_id"], ["collections.workspace_id", "collections.id"], ondelete="CASCADE", name="fk_collection_documents_scope_collection"),
        sa.ForeignKeyConstraint(["workspace_id", "document_id"], ["documents.workspace_id", "documents.id"], ondelete="CASCADE", name="fk_collection_documents_scope_document"),
        sa.PrimaryKeyConstraint("id", name="pk_collection_documents"),
        sa.UniqueConstraint("workspace_id", "collection_id", "document_id", name="uq_collection_documents_workspace_collection_document"),
    )
    op.create_index("ix_collection_documents_workspace_document", "collection_documents", ["workspace_id", "document_id"], unique=False)

    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("section_heading", sa.String(length=512), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("embedding", Vector(INITIAL_EMBEDDING_DIMENSIONS), nullable=True),
        sa.CheckConstraint("chunk_index >= 0", name="ck_chunks_chunk_index_nonnegative"),
        sa.CheckConstraint("page_number IS NULL OR page_number > 0", name="ck_chunks_page_number_positive"),
        sa.CheckConstraint("token_count >= 0", name="ck_chunks_token_count_nonnegative"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE", name="fk_chunks_document_id_documents"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_chunks_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "document_id"], ["documents.workspace_id", "documents.id"], ondelete="CASCADE", name="fk_chunks_scope_document"),
        sa.PrimaryKeyConstraint("id", name="pk_chunks"),
        sa.UniqueConstraint("workspace_id", "document_id", "chunk_index", name="uq_chunks_workspace_document_index"),
        sa.UniqueConstraint("workspace_id", "document_id", "id", name="uq_chunks_workspace_document_id"),
    )
    op.create_index("ix_chunks_workspace_document", "chunks", ["workspace_id", "document_id"], unique=False)
    op.create_index(
        "ix_chunks_embedding_cosine",
        "chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_where=sa.text("embedding IS NOT NULL"),
    )

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=255), server_default="New conversation", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="SET NULL", name="fk_conversations_collection_id_collections"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_conversations_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "collection_id"], ["collections.workspace_id", "collections.id"], name="fk_conversations_scope_collection"),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_conversations_workspace_id_id"),
    )
    op.create_index("ix_conversations_workspace_created", "conversations", ["workspace_id", "created_at"], unique=False)

    op.create_table(
        "messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("input_tokens >= 0", name="ck_messages_input_tokens_nonnegative"),
        sa.CheckConstraint("output_tokens >= 0", name="ck_messages_output_tokens_nonnegative"),
        sa.CheckConstraint("role IN ('user', 'assistant', 'system')", name="ck_messages_role_valid"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE", name="fk_messages_conversation_id_conversations"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_messages_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "conversation_id"], ["conversations.workspace_id", "conversations.id"], ondelete="CASCADE", name="fk_messages_scope_conversation"),
        sa.PrimaryKeyConstraint("id", name="pk_messages"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_messages_workspace_id_id"),
    )
    op.create_index("ix_messages_workspace_conversation_created", "messages", ["workspace_id", "conversation_id", "created_at"], unique=False)

    op.create_table(
        "citations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("quoted_evidence", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE", name="fk_citations_document_id_documents"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="CASCADE", name="fk_citations_message_id_messages"),
        sa.ForeignKeyConstraint(["chunk_id"], ["chunks.id"], ondelete="CASCADE", name="fk_citations_chunk_id_chunks"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_citations_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "message_id"], ["messages.workspace_id", "messages.id"], ondelete="CASCADE", name="fk_citations_scope_message"),
        sa.ForeignKeyConstraint(["workspace_id", "document_id"], ["documents.workspace_id", "documents.id"], ondelete="CASCADE", name="fk_citations_scope_document"),
        sa.ForeignKeyConstraint(["workspace_id", "document_id", "chunk_id"], ["chunks.workspace_id", "chunks.document_id", "chunks.id"], ondelete="CASCADE", name="fk_citations_scope_chunk_document"),
        sa.PrimaryKeyConstraint("id", name="pk_citations"),
    )
    op.create_index("ix_citations_workspace_chunk", "citations", ["workspace_id", "chunk_id"], unique=False)
    op.create_index("ix_citations_workspace_message", "citations", ["workspace_id", "message_id"], unique=False)

    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("model_name", sa.String(length=160), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("estimated_cost IS NULL OR estimated_cost >= 0", name="ck_usage_events_cost_nonnegative"),
        sa.CheckConstraint("input_tokens >= 0", name="ck_usage_events_input_tokens_nonnegative"),
        sa.CheckConstraint("latency_ms >= 0", name="ck_usage_events_latency_nonnegative"),
        sa.CheckConstraint("output_tokens >= 0", name="ck_usage_events_output_tokens_nonnegative"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL", name="fk_usage_events_message_id_messages"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_usage_events_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "message_id"], ["messages.workspace_id", "messages.id"], ondelete="SET NULL (message_id)", name="fk_usage_events_scope_message"),
        sa.PrimaryKeyConstraint("id", name="pk_usage_events"),
    )
    op.create_index("ix_usage_events_workspace_created", "usage_events", ["workspace_id", "created_at"], unique=False)

    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("configuration", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="ck_evaluation_runs_status_valid"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_evaluation_runs_workspace_id_workspaces"),
        sa.PrimaryKeyConstraint("id", name="pk_evaluation_runs"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_evaluation_runs_workspace_id_id"),
    )
    op.create_index("ix_evaluation_runs_workspace_created", "evaluation_runs", ["workspace_id", "started_at"], unique=False)

    op.create_table(
        "evaluation_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_run_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("expected_answer", sa.Text(), nullable=True),
        sa.Column("actual_answer", sa.Text(), nullable=True),
        sa.Column("expected_source", sa.Text(), nullable=True),
        sa.Column("retrieved_sources", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("hit_rate", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("faithfulness_score", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("correctness_score", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("correctness_score IS NULL OR correctness_score BETWEEN 0 AND 1", name="ck_evaluation_results_correctness_range"),
        sa.CheckConstraint("faithfulness_score IS NULL OR faithfulness_score BETWEEN 0 AND 1", name="ck_evaluation_results_faithfulness_range"),
        sa.CheckConstraint("hit_rate IS NULL OR hit_rate BETWEEN 0 AND 1", name="ck_evaluation_results_hit_rate_range"),
        sa.ForeignKeyConstraint(["evaluation_run_id"], ["evaluation_runs.id"], ondelete="CASCADE", name="fk_evaluation_results_evaluation_run_id_evaluation_runs"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE", name="fk_evaluation_results_workspace_id_workspaces"),
        sa.ForeignKeyConstraint(["workspace_id", "evaluation_run_id"], ["evaluation_runs.workspace_id", "evaluation_runs.id"], ondelete="CASCADE", name="fk_evaluation_results_scope_run"),
        sa.PrimaryKeyConstraint("id", name="pk_evaluation_results"),
    )
    op.create_index("ix_evaluation_results_workspace_run", "evaluation_results", ["workspace_id", "evaluation_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_evaluation_results_workspace_run", table_name="evaluation_results")
    op.drop_table("evaluation_results")
    op.drop_index("ix_evaluation_runs_workspace_created", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
    op.drop_index("ix_usage_events_workspace_created", table_name="usage_events")
    op.drop_table("usage_events")
    op.drop_index("ix_citations_workspace_message", table_name="citations")
    op.drop_index("ix_citations_workspace_chunk", table_name="citations")
    op.drop_table("citations")
    op.drop_index("ix_messages_workspace_conversation_created", table_name="messages")
    op.drop_table("messages")
    op.drop_index("ix_conversations_workspace_created", table_name="conversations")
    op.drop_table("conversations")
    op.drop_index("ix_chunks_embedding_cosine", table_name="chunks")
    op.drop_index("ix_chunks_workspace_document", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_collection_documents_workspace_document", table_name="collection_documents")
    op.drop_table("collection_documents")
    op.drop_index("ix_documents_workspace_status", table_name="documents")
    op.drop_index("ix_documents_workspace_created", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_collections_workspace_created", table_name="collections")
    op.drop_table("collections")
    op.drop_table("workspaces")
    # Keep the shared pgvector extension; other schemas may depend on it.
