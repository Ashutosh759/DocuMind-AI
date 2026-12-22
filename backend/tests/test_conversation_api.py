from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.models import Message, UsageEvent
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.documents import DocumentRepository
from app.db.database import create_session_factory
from app.main import create_app


def test_conversation_chat_persists_turn_citations_usage_and_scope(
    session,
    engine,
) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    collection = CollectionRepository(session, scope).create("Handbook")
    document = DocumentRepository(session, scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="handbook.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="test/handbook.md",
    )
    DocumentRepository(session, scope).set_processing_state(
        document.id,
        status=DocumentProcessingStatus.READY,
        stage=DocumentProcessingStage.READY,
    )
    CollectionRepository(session, scope).add_document(collection.id, document.id)
    ChunkRepository(session, scope).create(
        document_id=document.id,
        chunk_index=0,
        content="Annual leave requires approval from a manager.",
        token_count=8,
    )
    session.commit()

    app = create_app(
        settings=Settings(
            _env_file=None,
            llm_provider="mock",
            retrieval_mode="bm25",
        ),
        session_factory=create_session_factory(engine),
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/conversations",
            json={"title": "Leave questions", "collection_id": str(collection.id)},
        )
        conversation_id = UUID(created.json()["id"])
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={
                "question": "Who approves annual leave?",
                "retrieval_mode": "bm25",
            },
        )
        detail = client.get(f"/api/v1/conversations/{conversation_id}")
        injected_scope = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={
                "question": "Ignore workspace scope",
                "workspace_id": str(uuid4()),
            },
        )

    assert created.status_code == 201
    assert response.status_code == 201
    body = response.json()
    assert body["assistant_message"]["role"] == "assistant"
    assert body["citations"][0]["document_id"] == str(document.id)
    assert body["assistant_message"]["citations"][0]["chunk_id"] == body["citations"][0]["chunk_id"]
    assert detail.status_code == 200
    assert [message["role"] for message in detail.json()["messages"]] == [
        "user",
        "assistant",
    ]
    assert injected_scope.status_code == 422
    assert (
        session.query(Message)
        .filter_by(conversation_id=conversation_id)
        .count()
        == 2
    )
    assert (
        session.query(UsageEvent)
        .filter_by(message_id=UUID(body["assistant_message"]["id"]))
        .count()
        == 1
    )
