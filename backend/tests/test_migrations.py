import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.scope import WorkspaceScope
from app.db.repositories.chunks import ChunkRepository
from app.retrieval.lexical import BM25Retriever
PROJECT_BACKEND = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "workspaces",
    "collections",
    "documents",
    "collection_documents",
    "chunks",
    "conversations",
    "messages",
    "citations",
    "usage_events",
    "evaluation_runs",
    "evaluation_results",
    "background_jobs",
}


def test_migration_upgrade_and_downgrade_on_dedicated_postgres_database() -> None:
    database_url = os.getenv("DOCUMIND_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set DOCUMIND_TEST_DATABASE_URL to an isolated empty *_test database")

    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("Migration integration tests require PostgreSQL")
    if not url.database or not url.database.endswith("_test"):
        pytest.fail("Refusing migration test: database name must end in _test")

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        existing_tables = set(inspect(engine).get_table_names(schema="public"))
        unexpected_tables = existing_tables - {"alembic_version"}
        if unexpected_tables:
            pytest.fail(
                "Refusing destructive migration test because public schema contains "
                f"non-migration tables: {sorted(unexpected_tables)}"
            )
        if "alembic_version" in existing_tables:
            with engine.connect() as connection:
                applied_revisions = connection.scalar(
                    text("SELECT count(*) FROM alembic_version")
                )
            if applied_revisions:
                pytest.fail(
                    "Refusing migration test because alembic_version contains an "
                    f"applied revision ({applied_revisions})"
                )

        alembic_config = Config(str(PROJECT_BACKEND / "alembic.ini"))
        alembic_config.attributes["database_url"] = database_url
        command.upgrade(alembic_config, "0001_database_foundation")
        legacy_workspace_id = uuid4()
        legacy_conversation_id = uuid4()
        legacy_message_ids = [uuid4(), uuid4()]
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO workspaces (id, name) VALUES (:id, 'Legacy')"),
                {"id": legacy_workspace_id},
            )
            connection.execute(
                text(
                    "INSERT INTO conversations (id, workspace_id, title) "
                    "VALUES (:id, :workspace_id, 'Legacy')"
                ),
                {
                    "id": legacy_conversation_id,
                    "workspace_id": legacy_workspace_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(id, workspace_id, conversation_id, role, content) "
                    "VALUES (:id, :workspace_id, :conversation_id, 'user', 'legacy')"
                ),
                [
                    {
                        "id": message_id,
                        "workspace_id": legacy_workspace_id,
                        "conversation_id": legacy_conversation_id,
                    }
                    for message_id in legacy_message_ids
                ],
            )
        command.upgrade(alembic_config, "head")
        with engine.connect() as connection:
            assert connection.execute(
                text(
                    "SELECT sequence_number FROM messages "
                    "WHERE conversation_id = :conversation_id "
                    "ORDER BY sequence_number"
                ),
                {"conversation_id": legacy_conversation_id},
            ).scalars().all() == [1, 2]
            assert connection.scalar(
                text(
                    "SELECT message_sequence FROM conversations WHERE id = :id"
                ),
                {"id": legacy_conversation_id},
            ) == 2

        inspector = inspect(engine)
        assert EXPECTED_TABLES <= set(inspector.get_table_names(schema="public"))
        with engine.connect() as connection:
            assert connection.execute(
                text(
                    "SELECT bool_and(c.relrowsecurity) FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relname = ANY(:tables)"
                ),
                {"tables": list(EXPECTED_TABLES | {"daily_usage_counters"})},
            ).scalar_one()
            available_browser_roles = connection.execute(
                text(
                    "SELECT rolname FROM pg_roles "
                    "WHERE rolname IN ('anon', 'authenticated')"
                )
            ).scalars().all()
            for role_name in available_browser_roles:
                assert not connection.scalar(
                    text("SELECT has_table_privilege(:role, 'workspaces', 'SELECT')"),
                    {"role": role_name},
                )
        chunks_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys("chunks", schema="public")
        }
        assert "fk_chunks_scope_document" in chunks_fks
        citations_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys("citations", schema="public")
        }
        assert {
            "fk_citations_scope_message",
            "fk_citations_scope_document",
            "fk_citations_scope_chunk_document",
        } <= citations_fks
        collection_document_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys(
                "collection_documents", schema="public"
            )
        }
        assert {
            "fk_collection_documents_scope_collection",
            "fk_collection_documents_scope_document",
        } <= collection_document_fks
        assert "fk_chunks_scope_document" in chunks_fks
        conversations_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys(
                "conversations", schema="public"
            )
        }
        assert "fk_conversations_scope_collection" in conversations_fks
        messages_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys("messages", schema="public")
        }
        assert "fk_messages_scope_conversation" in messages_fks
        evaluation_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys(
                "evaluation_results", schema="public"
            )
        }
        assert "fk_evaluation_results_scope_run" in evaluation_fks
        job_fks = {
            foreign_key["name"]
            for foreign_key in inspector.get_foreign_keys(
                "background_jobs", schema="public"
            )
        }
        assert {
            "fk_background_jobs_scope_document",
            "fk_background_jobs_scope_evaluation_run",
        } <= job_fks
        usage_fks = {
            foreign_key["name"]: foreign_key
            for foreign_key in inspector.get_foreign_keys("usage_events", schema="public")
        }
        assert usage_fks["fk_usage_events_scope_message"]["options"]["ondelete"] == (
            "SET NULL (message_id)"
        )
        chunk_indexes = {
            index["name"] for index in inspector.get_indexes("chunks", schema="public")
        }
        assert "ix_chunks_embedding_cosine" in chunk_indexes
        with engine.connect() as connection:
            index_definition = connection.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND indexname = 'ix_chunks_embedding_cosine'"
                )
            )
        assert index_definition is not None
        assert "USING hnsw" in index_definition
        assert "vector_cosine_ops" in index_definition
        assert "WHERE (embedding IS NOT NULL)" in index_definition
        job_index_definition = None
        with engine.connect() as connection:
            job_index_definition = connection.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' "
                    "AND indexname = 'uq_background_jobs_active_document_index'"
                )
            )
        assert job_index_definition is not None
        assert "UNIQUE INDEX" in job_index_definition
        job_index_predicate = job_index_definition.partition(" WHERE ")[2].lower()
        assert "job_type" in job_index_predicate
        assert "document_index" in job_index_predicate
        assert "status" in job_index_predicate
        assert "queued" in job_index_predicate
        assert "running" in job_index_predicate
        assert "document_id is not null" in job_index_predicate
        embedding_column = next(
            column
            for column in inspector.get_columns("chunks", schema="public")
            if column["name"] == "embedding"
        )
        assert embedding_column["type"].dim == 384
        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )

        workspace_one, workspace_two = uuid4(), uuid4()
        collection_id, collection_two_id = uuid4(), uuid4()
        document_one, document_two = uuid4(), uuid4()
        chunk_id, conversation_id, message_id, usage_event_id = (
            uuid4(),
            uuid4(),
            uuid4(),
            uuid4(),
        )
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO workspaces (id, name) VALUES (:id, :name)"),
                [
                    {"id": workspace_one, "name": "Workspace one"},
                    {"id": workspace_two, "name": "Workspace two"},
                ],
            )
            connection.execute(
                text(
                    "INSERT INTO collections (id, workspace_id, name) "
                    "VALUES (:id, :workspace_id, :name)"
                ),
                [
                    {
                        "id": collection_id,
                        "workspace_id": workspace_one,
                        "name": "Policies",
                    },
                    {
                        "id": collection_two_id,
                        "workspace_id": workspace_two,
                        "name": "Other",
                    },
                ],
            )
            connection.execute(
                text(
                    "INSERT INTO documents "
                    "(id, workspace_id, filename, original_filename, file_type, "
                    "file_size, storage_path) VALUES "
                    "(:id, :workspace_id, :filename, :original_filename, :file_type, "
                    ":file_size, :storage_path)"
                ),
                [
                    {
                        "id": document_one,
                        "workspace_id": workspace_one,
                        "filename": "one.pdf",
                        "original_filename": "one.pdf",
                        "file_type": "application/pdf",
                        "file_size": 10,
                        "storage_path": "one.pdf",
                    },
                    {
                        "id": document_two,
                        "workspace_id": workspace_two,
                        "filename": "two.pdf",
                        "original_filename": "two.pdf",
                        "file_type": "application/pdf",
                        "file_size": 10,
                        "storage_path": "two.pdf",
                    },
                ],
            )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO collection_documents "
                            "(id, workspace_id, collection_id, document_id) "
                            "VALUES (:id, :workspace_id, :collection_id, :document_id)"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "collection_id": collection_id,
                            "document_id": document_two,
                        },
                    )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO background_jobs "
                            "(id, workspace_id, document_id, job_type, status) "
                            "VALUES (:id, :workspace_id, :document_id, "
                            "'document_index', 'queued')"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "document_id": document_two,
                        },
                    )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO chunks "
                            "(id, workspace_id, document_id, chunk_index, content, token_count) "
                            "VALUES (:id, :workspace_id, :document_id, 0, 'bad', 1)"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "document_id": document_two,
                        },
                    )

            conversation_two_id = uuid4()
            message_two_id = uuid4()
            connection.execute(
                text(
                    "INSERT INTO conversations (id, workspace_id, collection_id, title) "
                    "VALUES (:id, :workspace_id, NULL, 'Other')"
                ),
                {"id": conversation_two_id, "workspace_id": workspace_two},
            )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO conversations "
                            "(id, workspace_id, collection_id, title) "
                            "VALUES (:id, :workspace_id, :collection_id, 'Bad')"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "collection_id": collection_two_id,
                        },
                    )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO messages "
                            "(id, workspace_id, conversation_id, sequence_number, role, content) "
                            "VALUES (:id, :workspace_id, :conversation_id, 1, 'user', 'bad')"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "conversation_id": conversation_two_id,
                        },
                    )
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(id, workspace_id, conversation_id, sequence_number, role, content) "
                    "VALUES (:id, :workspace_id, :conversation_id, 1, 'assistant', 'Other')"
                ),
                {
                    "id": message_two_id,
                    "workspace_id": workspace_two,
                    "conversation_id": conversation_two_id,
                },
            )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO usage_events "
                            "(id, workspace_id, message_id, model_name, provider, "
                            "input_tokens, output_tokens, latency_ms) VALUES "
                            "(:id, :workspace_id, :message_id, 'test', 'test', 1, 1, 1)"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "message_id": message_two_id,
                        },
                    )

            evaluation_run_two = uuid4()
            connection.execute(
                text(
                    "INSERT INTO evaluation_runs (id, workspace_id, name) "
                    "VALUES (:id, :workspace_id, 'Other run')"
                ),
                {"id": evaluation_run_two, "workspace_id": workspace_two},
            )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO evaluation_results "
                            "(id, workspace_id, evaluation_run_id, question) "
                            "VALUES (:id, :workspace_id, :evaluation_run_id, 'bad')"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "evaluation_run_id": evaluation_run_two,
                        },
                    )

            connection.execute(
                text(
                    "INSERT INTO collection_documents "
                    "(id, workspace_id, collection_id, document_id) "
                    "VALUES (:id, :workspace_id, :collection_id, :document_id)"
                ),
                {
                    "id": uuid4(),
                    "workspace_id": workspace_one,
                    "collection_id": collection_id,
                    "document_id": document_one,
                },
            )
            connection.execute(
                text(
                    "UPDATE documents SET processing_status = 'ready' "
                    "WHERE id IN (:document_one, :document_two)"
                ),
                {
                    "document_one": document_one,
                    "document_two": document_two,
                },
            )
            close_vector = "[" + ",".join(["1"] + ["0"] * 383) + "]"
            angled_vector = "[" + ",".join(["0.8", "0.6"] + ["0"] * 382) + "]"
            connection.execute(
                text(
                    "INSERT INTO chunks "
                    "(id, workspace_id, document_id, chunk_index, content, token_count, embedding) "
                    "VALUES (:id, :workspace_id, :document_id, :chunk_index, :content, 1, "
                    "CAST(:embedding AS vector))"
                ),
                [
                    {
                        "id": uuid4(),
                        "workspace_id": workspace_one,
                        "document_id": document_one,
                        "chunk_index": 1,
                        "content": "Cobalt evidence near.",
                        "embedding": close_vector,
                    },
                    {
                        "id": uuid4(),
                        "workspace_id": workspace_one,
                        "document_id": document_one,
                        "chunk_index": 2,
                        "content": "Cobalt evidence at an angle.",
                        "embedding": angled_vector,
                    },
                    {
                        "id": uuid4(),
                        "workspace_id": workspace_two,
                        "document_id": document_two,
                        "chunk_index": 0,
                        "content": "Cobalt evidence in another workspace.",
                        "embedding": close_vector,
                    },
                ],
            )
            connection.execute(
                text(
                    "INSERT INTO chunks "
                    "(id, workspace_id, document_id, chunk_index, content, token_count) "
                    "VALUES (:id, :workspace_id, :document_id, 0, 'evidence', 1)"
                ),
                {
                    "id": chunk_id,
                    "workspace_id": workspace_one,
                    "document_id": document_one,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO conversations (id, workspace_id, collection_id, title) "
                    "VALUES (:id, :workspace_id, :collection_id, 'Test')"
                ),
                {
                    "id": conversation_id,
                    "workspace_id": workspace_one,
                    "collection_id": collection_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO messages "
                    "(id, workspace_id, conversation_id, sequence_number, role, content) "
                    "VALUES (:id, :workspace_id, :conversation_id, 1, 'assistant', 'Answer')"
                ),
                {
                    "id": message_id,
                    "workspace_id": workspace_one,
                    "conversation_id": conversation_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO usage_events "
                    "(id, workspace_id, message_id, model_name, provider, input_tokens, "
                    "output_tokens, latency_ms) VALUES "
                    "(:id, :workspace_id, :message_id, 'test-model', 'test', 1, 1, 1)"
                ),
                {
                    "id": usage_event_id,
                    "workspace_id": workspace_one,
                    "message_id": message_id,
                },
            )
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO citations "
                            "(id, workspace_id, message_id, chunk_id, document_id, "
                            "quoted_evidence) VALUES "
                            "(:id, :workspace_id, :message_id, :chunk_id, :document_id, "
                            "'wrong source')"
                        ),
                        {
                            "id": uuid4(),
                            "workspace_id": workspace_one,
                            "message_id": message_id,
                            "chunk_id": chunk_id,
                            "document_id": document_two,
                        },
                    )
            connection.execute(
                text("DELETE FROM messages WHERE id = :id"),
                {"id": message_id},
            )
            usage_row = connection.execute(
                text(
                    "SELECT workspace_id, message_id FROM usage_events WHERE id = :id"
                ),
                {"id": usage_event_id},
            ).one()
            assert usage_row.workspace_id == workspace_one
            assert usage_row.message_id is None
        with Session(engine) as session:
            scope = WorkspaceScope(workspace_id=workspace_one)
            repository = ChunkRepository(session, scope)
            vector_rows = repository.semantic_candidates(
                query_embedding=[1.0] + [0.0] * 383,
                collection_id=None,
                document_id=None,
                limit=10,
            )
            assert [row[0].chunk_index for row in vector_rows] == [1, 2]
            assert all(row[1].workspace_id == workspace_one for row in vector_rows)
            lexical_rows = BM25Retriever().retrieve(
                repository,
                query="Cobalt evidence",
                candidate_count=10,
            )
            assert lexical_rows
            assert all(row.workspace_id == workspace_one for row in lexical_rows)

        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM documents WHERE id = :id"),
                {"id": document_one},
            )
            assert connection.scalar(
                text("SELECT count(*) FROM chunks WHERE id = :id"),
                {"id": chunk_id},
            ) == 0
            assert connection.scalar(
                text(
                    "SELECT count(*) FROM collection_documents "
                    "WHERE document_id = :id"
                ),
                {"id": document_one},
            ) == 0

        command.downgrade(alembic_config, "base")
        remaining_tables = set(inspect(engine).get_table_names(schema="public"))
        assert not EXPECTED_TABLES.intersection(remaining_tables)
        command.upgrade(alembic_config, "head")
        assert EXPECTED_TABLES <= set(inspect(engine).get_table_names(schema="public"))
        command.downgrade(alembic_config, "base")
    finally:
        engine.dispose()
