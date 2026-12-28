from dataclasses import dataclass
from time import perf_counter
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import WorkspaceScope
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.models import Document
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.usage import DailyUsageRepository
from app.documents.storage import DocumentStorage, create_document_storage
from app.embeddings.providers import (
    EmbeddingError,
    EmbeddingProvider,
    create_embedding_provider,
    validate_embeddings,
)
from app.ingestion.chunking import ChunkInput, DocumentChunker
from app.observability import tracer_for


class IndexingError(RuntimeError):
    """Raised when a document could not be indexed completely."""


class IndexingValidationError(IndexingError):
    """Raised when document content exceeds indexing requirements."""


class IndexingDocumentNotFoundError(LookupError):
    """Raised when the document is outside the current workspace or absent."""


class IndexingLeaseLostError(IndexingError):
    """Raised when a background worker no longer owns its processing lease."""


@dataclass(frozen=True)
class IndexingResult:
    document_id: UUID
    chunk_count: int
    embedding_model: str
    elapsed_ms: float


class DocumentIndexingService:
    def __init__(
        self,
        session: Session,
        embeddings: EmbeddingProvider | None = None,
        *,
        settings: Settings | None = None,
        workspace_resolver: WorkspaceResolver | None = None,
        storage: DocumentStorage | None = None,
        chunker: DocumentChunker | None = None,
        lease_guard: Callable[[], bool] | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.embeddings = embeddings or create_embedding_provider(self.settings)
        self.workspace_resolver = workspace_resolver or workspace_resolver_for(self.settings)
        self.storage = storage or create_document_storage(self.settings)
        self.chunker = chunker or DocumentChunker(
            chunk_size_tokens=self.settings.chunk_size_tokens,
            chunk_overlap_tokens=self.settings.chunk_overlap_tokens,
        )
        self.lease_guard = lease_guard
        self.tracer = tracer_for("documind.ingestion")

    def index_document(self, document_id: UUID) -> IndexingResult:
        started = perf_counter()
        scope = self.workspace_resolver.resolve(self.session)
        self.session.rollback()
        self._assert_lease()
        with self.storage.document_lock(scope.workspace_id, document_id):
            try:
                document = self._mark_processing(document_id)
                with self.tracer.start_as_current_span("ingestion.extract_text"):
                    extracted_text, source_spans = self.storage.read_extraction(
                        document.storage_path
                    )
                with self.tracer.start_as_current_span("ingestion.chunk_document"):
                    chunks = self.chunker.chunk(
                        workspace_id=scope.workspace_id,
                        document_id=document.id,
                        text=extracted_text,
                        source_spans=source_spans,
                    )
                if not chunks:
                    raise IndexingValidationError(
                        "Extracted document has no indexable text"
                    )
                if len(chunks) > self.settings.max_document_chunks:
                    raise IndexingValidationError(
                        f"Document exceeds the configured limit of "
                        f"{self.settings.max_document_chunks} chunks"
                    )
                self._set_stage(
                    scope,
                    document.id,
                    DocumentProcessingStage.GENERATING_EMBEDDINGS,
                )
                if self.settings.runtime_mode == "hosted_demo":
                    day = datetime.now(UTC).date().isoformat()
                    units = sum(chunk.token_count for chunk in chunks)
                    with self.session.begin():
                        DailyUsageRepository(self.session).reserve(
                            f"global:inference:{day}",
                            max(1, units),
                            self.settings.global_daily_inference_budget,
                        )
                with self.tracer.start_as_current_span(
                    "ingestion.generate_embeddings"
                ):
                    vectors = validate_embeddings(
                        self.embeddings.embed_documents(
                            [chunk.content for chunk in chunks]
                        ),
                        expected_dimensions=self.settings.embedding_dimensions,
                    )
                if len(vectors) != len(chunks):
                    raise EmbeddingError(
                        "Embedding provider returned a different number of vectors "
                        "than requested"
                    )
                self._set_stage(
                    scope,
                    document.id,
                    DocumentProcessingStage.INDEXING,
                )
                self._assert_lease()
                with self.tracer.start_as_current_span("ingestion.persist_index"):
                    self._persist_complete_index(
                        scope,
                        document.id,
                        chunks,
                        vectors,
                    )
                return IndexingResult(
                    document_id=document.id,
                    chunk_count=len(chunks),
                    embedding_model=self.settings.embedding_model,
                    elapsed_ms=(perf_counter() - started) * 1000,
                )
            except IndexingDocumentNotFoundError:
                raise
            except IndexingLeaseLostError:
                raise
            except IndexingValidationError:
                self._mark_failed_after_error(scope, document_id)
                raise
            except Exception as exc:
                self._mark_failed_after_error(scope, document_id)
                raise IndexingError(
                    "Document indexing failed; the extracted original remains available "
                    "for retry"
                ) from exc

    def _assert_lease(self) -> None:
        if self.lease_guard is not None and not self.lease_guard():
            raise IndexingLeaseLostError(
                "The background worker no longer owns the indexing job"
            )

    def _mark_failed_after_error(
        self,
        scope: WorkspaceScope,
        document_id: UUID,
    ) -> None:
        self.session.rollback()
        try:
            self._mark_failed(scope, document_id)
        except Exception as state_error:
            raise IndexingError(
                "Indexing failed and the document failure state could not be saved"
            ) from state_error

    def _mark_processing(self, document_id: UUID) -> Document:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            document = DocumentRepository(self.session, scope).get(document_id)
            if document is None:
                raise IndexingDocumentNotFoundError("Document not found")
            repository = DocumentRepository(self.session, scope)
            repository.set_processing_state(
                document.id,
                status=DocumentProcessingStatus.PROCESSING,
                stage=DocumentProcessingStage.CHUNKING,
            )
            return document

    def _set_stage(
        self,
        scope: WorkspaceScope,
        document_id: UUID,
        stage: DocumentProcessingStage,
    ) -> None:
        with self.session.begin():
            repository = DocumentRepository(self.session, scope)
            document = repository.get(document_id)
            if document is None:
                raise IndexingDocumentNotFoundError("Document not found")
            repository.set_processing_state(
                document_id,
                status=DocumentProcessingStatus.PROCESSING,
                stage=stage,
            )

    def _persist_complete_index(
        self,
        scope: WorkspaceScope,
        document_id: UUID,
        chunks: list[ChunkInput],
        vectors: list[list[float]],
    ) -> None:
        with self.session.begin():
            self._assert_lease()
            documents = DocumentRepository(self.session, scope)
            document = documents.get(document_id)
            if document is None:
                raise IndexingDocumentNotFoundError("Document not found")
            if document.processing_status != DocumentProcessingStatus.PROCESSING.value:
                raise IndexingError("Document indexing state changed before commit")
            repository = ChunkRepository(self.session, scope)
            repository.delete_for_document(document_id)
            repository.create_many(
                document_id=document_id,
                chunks=[
                    {
                        "id": chunk.id,
                        "chunk_index": chunk.chunk_index,
                        "content": chunk.content,
                        "token_count": chunk.token_count,
                        "page_number": chunk.page_number,
                        "section_heading": chunk.section_heading,
                        "metadata": chunk.metadata,
                        "embedding": vector,
                    }
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ],
            )
            documents.set_processing_state(
                document_id,
                status=DocumentProcessingStatus.READY,
                stage=DocumentProcessingStage.READY,
            )

    def _mark_failed(self, scope: WorkspaceScope, document_id: UUID) -> None:
        with self.session.begin():
            repository = DocumentRepository(self.session, scope)
            document = repository.get(document_id)
            if document is not None:
                repository.set_processing_state(
                    document_id,
                    status=DocumentProcessingStatus.FAILED,
                    stage=DocumentProcessingStage.FAILED,
                    error_message=(
                        "Indexing failed. Resolve the reported error before retrying."
                    ),
                )
