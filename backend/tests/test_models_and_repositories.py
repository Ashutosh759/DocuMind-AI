from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import (
    DocumentProcessingStage,
    DocumentProcessingStatus,
    EvaluationStatus,
    MessageRole,
)
from app.core.scope import WorkspaceScope
from app.core.workspace import (
    DefaultWorkspaceNotProvisionedError,
    LocalWorkspaceResolver,
)
from app.db.bootstrap import ensure_default_workspace
from app.db.models import (
    Chunk,
    Citation,
    Collection,
    CollectionDocument,
    Conversation,
    Document,
    EvaluationResult,
    EvaluationRun,
    Message,
    UsageEvent,
    Workspace,
)
from app.db.repositories.base import EntityNotFoundError
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.citations import CitationRepository
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.conversations import ConversationRepository, MessageRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.evaluations import EvaluationRepository
from app.db.repositories.usage import UsageRepository
from app.db.repositories.workspaces import WorkspaceRepository
from tests.conftest import create_document, create_workspace


def test_models_and_relationships_round_trip(session: Session) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    collection_repo = CollectionRepository(session, scope)
    document_repo = DocumentRepository(session, scope)
    collection = collection_repo.create("Policies", "Policy documents")
    document = document_repo.create(
        filename="leave-policy.pdf",
        original_filename="Leave Policy.pdf",
        file_type="application/pdf",
        file_size=1024,
        storage_path="private/leave-policy.pdf",
    )
    collection_repo.add_document(collection.id, document.id)
    chunk = ChunkRepository(session, scope).create(
        document_id=document.id,
        chunk_index=0,
        content="Annual leave is approved by a manager.",
        token_count=8,
        page_number=2,
        section_heading="Approval",
        metadata={"source": "test"},
        embedding=[0.0] * 384,
    )
    conversation = ConversationRepository(session, scope).create(
        collection_id=collection.id,
        title="Leave policy",
    )
    message = MessageRepository(session, scope).create(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content="A manager approves annual leave.",
        input_tokens=12,
        output_tokens=7,
    )
    CitationRepository(session, scope).create(
        message_id=message.id,
        chunk_id=chunk.id,
        document_id=document.id,
        quoted_evidence="Annual leave is approved by a manager.",
    )
    UsageRepository(session, scope).create(
        message_id=message.id,
        model_name="test-model",
        provider="test",
        input_tokens=12,
        output_tokens=7,
        estimated_cost=Decimal("0.00100000"),
        latency_ms=125,
        cache_hit=False,
    )
    evaluation_repo = EvaluationRepository(session, scope)
    run = evaluation_repo.create_run(
        name="smoke",
        configuration={"retrieval": "hybrid"},
        status=EvaluationStatus.RUNNING,
    )
    evaluation_repo.create_result(
        evaluation_run_id=run.id,
        question="Who approves annual leave?",
        expected_answer="A manager.",
        actual_answer="A manager.",
        expected_source="leave-policy.pdf",
        retrieved_sources=[{"document_id": str(document.id)}],
        hit_rate=1.0,
        faithfulness_score=0.9,
        correctness_score=1.0,
    )
    session.commit()

    stored_workspace = session.get(Workspace, workspace.id)
    stored_collection = session.get(Collection, collection.id)
    stored_document = session.get(Document, document.id)
    stored_conversation = session.get(Conversation, conversation.id)
    assert stored_workspace is not None
    assert stored_collection is not None
    assert stored_document is not None
    assert stored_conversation is not None
    assert stored_collection.collection_documents[0].document.id == document.id
    assert stored_document.chunks[0].chunk_metadata == {"source": "test"}
    assert stored_conversation.messages[0].citations[0].chunk_id == chunk.id
    assert evaluation_repo.list_results(run.id)[0].hit_rate == Decimal("1.0000")


def test_repositories_filter_every_read_by_workspace(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    first_scope = WorkspaceScope(workspace_id=first.id)
    second_scope = WorkspaceScope(workspace_id=second.id)
    first_repo = DocumentRepository(session, first_scope)
    second_repo = DocumentRepository(session, second_scope)
    first_document = first_repo.create(
        filename="first.pdf",
        original_filename="first.pdf",
        file_type="application/pdf",
        file_size=1,
        storage_path="first.pdf",
    )
    second_document = second_repo.create(
        filename="second.pdf",
        original_filename="second.pdf",
        file_type="application/pdf",
        file_size=1,
        storage_path="second.pdf",
    )
    first_chunk = ChunkRepository(session, first_scope).create(
        document_id=first_document.id,
        chunk_index=0,
        content="First",
        token_count=1,
    )
    second_chunk = ChunkRepository(session, second_scope).create(
        document_id=second_document.id,
        chunk_index=0,
        content="Second",
        token_count=1,
    )
    first_collection = CollectionRepository(session, first_scope).create("First")
    second_collection = CollectionRepository(session, second_scope).create("Second")
    first_conversation = ConversationRepository(session, first_scope).create()
    second_conversation = ConversationRepository(session, second_scope).create()
    first_message = MessageRepository(session, first_scope).create(
        conversation_id=first_conversation.id,
        role=MessageRole.USER,
        content="First",
    )
    UsageRepository(session, first_scope).create(
        message_id=first_message.id,
        model_name="test",
        provider="test",
        input_tokens=1,
        output_tokens=1,
        estimated_cost=None,
        latency_ms=1,
        cache_hit=False,
    )
    first_evaluation = EvaluationRepository(session, first_scope).create_run(
        name="First run"
    )
    second_evaluation = EvaluationRepository(session, second_scope).create_run(
        name="Second run"
    )
    session.commit()

    assert first_repo.get(second_document.id) is None
    assert [item.id for item in first_repo.list()] == [first_document.id]
    assert second_repo.get(first_document.id) is None
    assert ChunkRepository(session, first_scope).get(second_chunk.id) is None
    assert ChunkRepository(session, first_scope).list_for_document(second_document.id) == []
    assert CollectionRepository(session, first_scope).get(second_collection.id) is None
    assert [item.id for item in CollectionRepository(session, first_scope).list()] == [
        first_collection.id
    ]
    assert ConversationRepository(session, first_scope).get(second_conversation.id) is None
    assert [item.id for item in ConversationRepository(session, first_scope).list()] == [
        first_conversation.id
    ]
    assert [
        item.id
        for item in MessageRepository(session, first_scope).list_for_conversation(
            first_conversation.id
        )
    ] == [first_message.id]
    with pytest.raises(EntityNotFoundError):
        MessageRepository(session, first_scope).list_for_conversation(
            second_conversation.id
        )
    assert len(UsageRepository(session, first_scope).list()) == 1
    assert UsageRepository(session, second_scope).list() == []
    assert EvaluationRepository(session, first_scope).get_run(second_evaluation.id) is None
    assert [item.id for item in EvaluationRepository(session, first_scope).list_runs()] == [
        first_evaluation.id
    ]


def test_workspace_bootstrap_is_idempotent(session: Session) -> None:
    first = ensure_default_workspace(session)
    session.commit()
    second = ensure_default_workspace(session)
    assert first.id == second.id
    assert first.name == second.name


def test_local_workspace_resolver_uses_only_server_configured_workspace(
    session: Session,
) -> None:
    workspace = ensure_default_workspace(session)
    session.commit()

    resolver = LocalWorkspaceResolver()
    scope = resolver.resolve(session)
    assert scope.workspace_id == workspace.id
    assert resolver.get_workspace(session).id == workspace.id
    with pytest.raises(TypeError):
        resolver.resolve(session, workspace_id=uuid4())


def test_local_workspace_resolver_requires_provisioning(session: Session) -> None:
    with pytest.raises(DefaultWorkspaceNotProvisionedError, match="not provisioned"):
        LocalWorkspaceResolver().resolve(session)


def test_workspace_repository_cannot_read_another_workspace(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    repository = WorkspaceRepository(session, WorkspaceScope(workspace_id=first.id))
    assert repository.get().id == first.id
    assert repository.get_by_id(second.id) is None


def test_document_processing_state_updates_are_scoped(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    document = create_document(session, first.id)
    first_repository = DocumentRepository(
        session, WorkspaceScope(workspace_id=first.id)
    )
    second_repository = DocumentRepository(
        session, WorkspaceScope(workspace_id=second.id)
    )

    updated = first_repository.set_processing_state(
        document.id,
        status=DocumentProcessingStatus.PROCESSING,
        stage=DocumentProcessingStage.EXTRACTING_TEXT,
    )
    assert updated is not None
    assert updated.processing_status == DocumentProcessingStatus.PROCESSING.value
    assert updated.processing_stage == DocumentProcessingStage.EXTRACTING_TEXT.value
    assert second_repository.set_processing_state(
        document.id,
        status=DocumentProcessingStatus.READY,
        stage=DocumentProcessingStage.READY,
    ) is None


def test_collection_repository_rejects_cross_workspace_document(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    collection = CollectionRepository(
        session, WorkspaceScope(workspace_id=first.id)
    ).create("First workspace collection")
    document = create_document(session, second.id)
    session.commit()

    with pytest.raises(EntityNotFoundError, match="not found in this workspace"):
        CollectionRepository(
            session, WorkspaceScope(workspace_id=first.id)
        ).add_document(collection.id, document.id)


def test_database_composite_foreign_key_blocks_cross_workspace_link(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    collection = CollectionRepository(
        session, WorkspaceScope(workspace_id=first.id)
    ).create("First workspace collection")
    document = create_document(session, second.id)
    session.commit()

    session.add(
        CollectionDocument(
            workspace_id=first.id,
            collection_id=collection.id,
            document_id=document.id,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_citation_cannot_link_cross_workspace_chunk_or_document(session: Session) -> None:
    first = create_workspace(session)
    second = create_workspace(session)
    first_scope = WorkspaceScope(workspace_id=first.id)
    first_collection = CollectionRepository(session, first_scope).create("First")
    first_document = create_document(session, first.id)
    second_document = create_document(session, second.id)
    first_chunk = ChunkRepository(session, first_scope).create(
        document_id=first_document.id,
        chunk_index=0,
        content="First workspace evidence.",
        token_count=3,
    )
    second_scope = WorkspaceScope(workspace_id=second.id)
    second_chunk = ChunkRepository(session, second_scope).create(
        document_id=second_document.id,
        chunk_index=0,
        content="Second workspace evidence.",
        token_count=3,
    )
    conversation = ConversationRepository(session, first_scope).create(
        collection_id=first_collection.id
    )
    message = MessageRepository(session, first_scope).create(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content="Answer",
    )
    session.commit()

    with pytest.raises(EntityNotFoundError):
        CitationRepository(session, first_scope).create(
            message_id=message.id,
            chunk_id=second_chunk.id,
            document_id=second_document.id,
            quoted_evidence="Second workspace evidence.",
        )
    session.rollback()

    session.add(
        Citation(
            workspace_id=first.id,
            message_id=message.id,
            chunk_id=first_chunk.id,
            document_id=second_document.id,
            quoted_evidence="Mismatched document evidence.",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_unique_and_check_constraints_are_database_enforced(session: Session) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    collections = CollectionRepository(session, scope)
    collections.create("Unique")
    session.commit()
    session.add(Collection(workspace_id=workspace.id, name="Unique"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    session.add(
        Document(
            workspace_id=workspace.id,
            filename="invalid.pdf",
            original_filename="invalid.pdf",
            file_type="application/pdf",
            file_size=-1,
            storage_path="invalid.pdf",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_document_delete_cascades_chunks_and_collection_association(
    session: Session,
) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    collection = CollectionRepository(session, scope).create("Policies")
    document = create_document(session, workspace.id)
    CollectionRepository(session, scope).add_document(collection.id, document.id)
    chunk = ChunkRepository(session, scope).create(
        document_id=document.id,
        chunk_index=0,
        content="Evidence",
        token_count=1,
    )
    session.commit()

    assert DocumentRepository(session, scope).delete(document.id)
    session.commit()
    assert session.get(Document, document.id) is None
    assert session.scalar(select(Chunk.id).where(Chunk.id == chunk.id)) is None
    assert session.scalar(
        select(CollectionDocument).where(CollectionDocument.document_id == document.id)
    ) is None


def test_workspace_delete_cascades_scoped_records(session: Session) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    collection = CollectionRepository(session, scope).create("Policies")
    document = create_document(session, workspace.id)
    CollectionRepository(session, scope).add_document(collection.id, document.id)
    conversation = ConversationRepository(session, scope).create(
        collection_id=collection.id
    )
    MessageRepository(session, scope).create(
        conversation_id=conversation.id,
        role=MessageRole.USER,
        content="Question",
    )
    session.commit()

    session.delete(workspace)
    session.commit()
    assert session.get(Workspace, workspace.id) is None
    assert session.scalar(
        select(Collection).where(Collection.workspace_id == workspace.id)
    ) is None
    assert session.scalar(
        select(Document).where(Document.workspace_id == workspace.id)
    ) is None
    assert session.scalar(
        select(Conversation).where(Conversation.workspace_id == workspace.id)
    ) is None


def test_collection_delete_unsets_conversation_collection(session: Session) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    collection = CollectionRepository(session, scope).create("Policies")
    conversation = ConversationRepository(session, scope).create(
        collection_id=collection.id
    )
    session.commit()

    session.delete(collection)
    session.commit()
    session.refresh(conversation)
    assert conversation.collection_id is None


def test_message_delete_preserves_usage_event_without_message_link(
    session: Session,
) -> None:
    workspace = create_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    conversation = ConversationRepository(session, scope).create()
    message = MessageRepository(session, scope).create(
        conversation_id=conversation.id,
        role=MessageRole.ASSISTANT,
        content="Answer",
    )
    event = UsageRepository(session, scope).create(
        message_id=message.id,
        model_name="test-model",
        provider="test",
        input_tokens=1,
        output_tokens=1,
        estimated_cost=None,
        latency_ms=20,
        cache_hit=False,
    )
    session.commit()

    session.delete(message)
    session.commit()
    session.refresh(event)
    assert event.message_id is None
    assert session.get(UsageEvent, event.id) is not None
