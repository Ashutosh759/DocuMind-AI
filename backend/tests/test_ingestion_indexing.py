from io import BytesIO
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.enums import DocumentProcessingStatus
from app.core.scope import WorkspaceScope
from app.core.workspace import LocalWorkspaceResolver
from app.db.bootstrap import ensure_default_workspace
from app.db.models import Chunk
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRepository
from app.documents.service import DocumentService
from app.documents.storage import LocalDocumentStorage
from app.embeddings.providers import EmbeddingError, MockEmbeddings
from app.ingestion.indexing import (
    DocumentIndexingService,
    IndexingDocumentNotFoundError,
    IndexingError,
)


class _WrongDimensionEmbeddings:
    dimensions = 2

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


def _uploaded_markdown(session, settings):
    ensure_default_workspace(session)
    session.commit()
    return DocumentService(session, settings=settings).upload(
        filename="guide.md",
        content_type="text/markdown",
        stream=BytesIO(
            b"# Storage\n\nThe archive is stored in the west wing. "
            b"The archive has restricted access."
        ),
    )


def test_indexing_publishes_all_chunks_atomically_and_is_idempotent(
    session,
    tmp_path,
) -> None:
    settings = Settings(
        _env_file=None,
        upload_storage_path=tmp_path,
        chunk_size_tokens=16,
        chunk_overlap_tokens=3,
    )
    document = _uploaded_markdown(session, settings)
    service = DocumentIndexingService(
        session,
        embeddings=MockEmbeddings(settings.embedding_dimensions),
        settings=settings,
    )

    first = service.index_document(document.id)
    first_chunks = ChunkRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).list_for_document(document.id)
    second = service.index_document(document.id)
    second_chunks = ChunkRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).list_for_document(document.id)
    stored = DocumentRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).get(document.id)

    assert first.chunk_count > 0
    assert second.chunk_count == first.chunk_count
    assert [chunk.id for chunk in first_chunks] == [chunk.id for chunk in second_chunks]
    assert all(
        chunk.embedding is not None
        and len(chunk.embedding) == settings.embedding_dimensions
        for chunk in second_chunks
    )
    assert stored is not None
    assert stored.processing_status == DocumentProcessingStatus.READY.value
    assert stored.processing_stage == "ready"


def test_embedding_failure_marks_document_failed_without_publishing_chunks(
    session,
    tmp_path,
) -> None:
    settings = Settings(_env_file=None, upload_storage_path=tmp_path)
    document = _uploaded_markdown(session, settings)
    service = DocumentIndexingService(
        session,
        embeddings=_WrongDimensionEmbeddings(),
        settings=settings,
    )

    with pytest.raises(IndexingError, match="remains available for retry"):
        service.index_document(document.id)

    stored = DocumentRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).get(document.id)
    assert stored is not None
    assert stored.processing_status == DocumentProcessingStatus.FAILED.value
    assert stored.processing_stage == "failed"
    assert stored.error_message is not None
    assert "retry" in stored.error_message
    assert ChunkRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).list_for_document(document.id) == []
    assert (tmp_path / document.storage_path).is_file()
    assert LocalDocumentStorage(settings).read_extraction(document.storage_path)[0]


def test_indexing_is_workspace_scoped(session, tmp_path) -> None:
    settings = Settings(_env_file=None, upload_storage_path=tmp_path)
    document = _uploaded_markdown(session, settings)
    service = DocumentIndexingService(
        session,
        embeddings=MockEmbeddings(settings.embedding_dimensions),
        settings=settings,
        workspace_resolver=LocalWorkspaceResolver(),
    )
    foreign_id = uuid4()

    with pytest.raises(IndexingDocumentNotFoundError):
        service.index_document(foreign_id)

    assert DocumentRepository(
        session,
        WorkspaceScope(workspace_id=document.workspace_id),
    ).get(document.id) is not None
