from io import BytesIO

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.documents.service import DocumentService
from app.embeddings.providers import MockEmbeddings
from app.ingestion.indexing import DocumentIndexingService
from app.main import create_app
from app.rag.schemas import QueryRequest


def test_query_http_endpoint_uses_workspace_scoped_pipeline(
    session: Session,
    engine,
    tmp_path,
) -> None:
    ensure_default_workspace(session)
    session.commit()
    settings = Settings(
        _env_file=None,
        upload_storage_path=tmp_path,
        llm_provider="mock",
        retrieval_mode="bm25",
        chunk_size_tokens=32,
        chunk_overlap_tokens=4,
    )
    document = DocumentService(session, settings=settings).upload(
        filename="archive.md",
        content_type="text/markdown",
        stream=BytesIO(
            b"# Archive\n\nThe cobalt archive is stored in the west wing."
        ),
    )
    DocumentIndexingService(
        session,
        embeddings=MockEmbeddings(settings.embedding_dimensions),
        settings=settings,
    ).index_document(document.id)
    factory = create_session_factory(engine)
    app = create_app(settings=settings, session_factory=factory)
    with TestClient(app) as client:
        query = client.post(
            "/api/v1/query",
            json={
                "question": "Where is the cobalt archive stored?",
                "retrieval_mode": "bm25",
            },
        )
        client_workspace = client.post(
            "/api/v1/query",
            json={
                "question": "Where is the archive?",
                "retrieval_mode": "bm25",
                "workspace_id": str(document.workspace_id),
            },
        )

    assert query.status_code == 200
    assert query.json()["retrieval_mode"] == "bm25"
    assert not query.json()["insufficient_evidence"]
    assert query.json()["citations"][0]["document_id"] == str(document.id)
    assert client_workspace.status_code == 422
    assert "workspace_id" not in client_workspace.json()


def test_query_request_rejects_unknown_fields_and_impossible_limits() -> None:
    with pytest.raises(ValidationError, match="workspace_id"):
        QueryRequest.model_validate(
            {"question": "Isolated?", "workspace_id": "00000000-0000-0000-0000-000000000001"}
        )
    with pytest.raises(ValidationError, match="top_k must not exceed"):
        QueryRequest.model_validate(
            {"question": "Isolated?", "candidate_count": 1, "top_k": 2}
        )
