from uuid import uuid4

from fastapi.testclient import TestClient

from app.conversations.service import ConversationService
from app.core.config import Settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.models import Conversation, Message
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.conversations import ConversationRepository, MessageRepository
from app.db.repositories.documents import DocumentRepository
from app.db.database import create_session_factory
from app.main import create_app


def _seed_evidence(session) -> Conversation:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = DocumentRepository(session, scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="retention.md",
        file_type="text/markdown",
        file_size=24,
        storage_path="test/retention.md",
    )
    DocumentRepository(session, scope).set_processing_state(
        document.id,
        status=DocumentProcessingStatus.READY,
        stage=DocumentProcessingStage.READY,
    )
    ChunkRepository(session, scope).create(
        document_id=document.id,
        chunk_index=0,
        content="Records are retained for seven years.",
        token_count=7,
    )
    conversation = ConversationRepository(session, scope).create()
    session.commit()
    return conversation


def test_streaming_chat_delivers_sse_status_tokens_and_validated_completion(
    session,
    engine,
) -> None:
    conversation = _seed_evidence(session)
    app = create_app(
        settings=Settings(
            _env_file=None,
            llm_provider="mock",
            retrieval_mode="bm25",
        ),
        session_factory=create_session_factory(engine),
    )

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/conversations/{conversation.id}/messages/stream",
            json={"question": "How long are records retained?", "retrieval_mode": "bm25"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: status" in response.text
    assert "event: token" in response.text
    assert "event: complete" in response.text
    assert '"insufficient_evidence": false' in response.text
    assert session.query(Message).filter_by(role="assistant").count() == 1


def test_closing_chat_stream_releases_turn_lease_and_keeps_user_message(
    session,
) -> None:
    conversation = _seed_evidence(session)
    service = ConversationService(
        session,
        settings=Settings(
            _env_file=None,
            llm_provider="mock",
            retrieval_mode="bm25",
        ),
    )
    stream = service.stream_message(
        conversation.id,
        question="How long are records retained?",
        retrieval_mode="bm25",
    )

    assert next(stream).status == "retrieving"
    assert next(stream).status == "generating"
    assert next(stream).event == "token"
    stream.close()

    session.expire_all()
    stored = ConversationRepository(
        session, WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    ).get(conversation.id)
    messages = MessageRepository(
        session, WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    ).list_for_conversation(conversation.id)
    assert stored is not None
    assert stored.active_turn_token is None
    assert [message.role for message in messages] == ["user"]
