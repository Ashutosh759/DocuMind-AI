from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.workspace import LocalWorkspaceResolver
from app.db.models import Document
from app.db.repositories.documents import DocumentRepository
from app.documents.loaders import (
    DocumentLoader,
    DocumentValidationError,
    UploadTooLargeError,
)
from app.documents.storage import (
    DocumentStorageError,
    LocalDocumentStorage,
    StagedDeletion,
    StorageCleanupError,
)

_UPLOAD_READ_SIZE = 64 * 1024


class DocumentNotFoundError(LookupError):
    """Raised when a document is absent from the resolved local workspace."""


class DocumentProcessingFailedError(DocumentValidationError):
    """Raised when extraction fails after a failed document record is persisted."""

    def __init__(self, document_id: UUID, message: str) -> None:
        super().__init__(message)
        self.document_id = document_id


class DocumentService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        workspace_resolver: LocalWorkspaceResolver | None = None,
        storage: LocalDocumentStorage | None = None,
        loader: DocumentLoader | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.workspace_resolver = workspace_resolver or LocalWorkspaceResolver()
        self.storage = storage or LocalDocumentStorage(self.settings)
        self.loader = loader or DocumentLoader(self.settings)

    def upload(
        self,
        *,
        filename: str | None,
        content_type: str | None,
        stream: BinaryIO,
    ) -> Document:
        relative_path: str | None = None
        processing_error_message: str | None = None
        document_id: UUID | None = None
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                data = self._read_limited(stream)
                validated = self.loader.validate_metadata(filename, content_type)
                document_id = uuid4()
                relative_path = self.storage.save_original(
                    workspace_id=scope.workspace_id,
                    document_id=document_id,
                    extension=validated.extension,
                    original=data,
                )
                repository = DocumentRepository(self.session, scope)
                document = repository.create(
                    document_id=document_id,
                    filename=f"{document_id.hex}{validated.extension}",
                    original_filename=validated.original_filename,
                    file_type=validated.media_type,
                    file_size=len(data),
                    storage_path=relative_path,
                )
                repository.set_processing_state(
                    document.id,
                    status=DocumentProcessingStatus.PROCESSING,
                    stage=DocumentProcessingStage.EXTRACTING_TEXT,
                )
                try:
                    extracted = self.loader.extract(filename, content_type, data)
                except DocumentValidationError as exc:
                    processing_error_message = str(exc)
                    repository.set_processing_state(
                        document.id,
                        status=DocumentProcessingStatus.FAILED,
                        stage=DocumentProcessingStage.FAILED,
                        error_message=processing_error_message,
                    )
                else:
                    self.storage.save_extracted_text(
                        relative_path,
                        extracted.content,
                        extracted.source_spans,
                    )
                    repository.set_processing_state(
                        document.id,
                        status=DocumentProcessingStatus.READY,
                        stage=DocumentProcessingStage.READY,
                    )
            if processing_error_message is not None and document_id is not None:
                raise DocumentProcessingFailedError(
                    document_id,
                    processing_error_message,
                )
            return document
        except DocumentProcessingFailedError:
            raise
        except Exception:
            if relative_path is not None:
                try:
                    self.storage.remove_saved(relative_path)
                except DocumentStorageError as cleanup_error:
                    raise StorageCleanupError(
                        "Document upload failed and stored files could not be cleaned up"
                    ) from cleanup_error
            raise

    def list_documents(
        self,
        *,
        processing_status: DocumentProcessingStatus | None,
        collection_id: UUID | None,
        search: str | None,
        sort_by: str,
        descending: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[Document], int]:
        scope = self.workspace_resolver.resolve(self.session)
        repository = DocumentRepository(self.session, scope)
        documents = repository.list(
            processing_status=processing_status,
            collection_id=collection_id,
            search=search,
            sort_by=sort_by,
            descending=descending,
            limit=limit,
            offset=offset,
        )
        total = repository.count(
            processing_status=processing_status,
            collection_id=collection_id,
            search=search,
        )
        return documents, total

    def get_document(self, document_id: UUID) -> tuple[Document, str | None]:
        scope = self.workspace_resolver.resolve(self.session)
        document = DocumentRepository(self.session, scope).get(document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        extracted_text = None
        if document.processing_status == DocumentProcessingStatus.READY.value:
            extracted_text = self.storage.read_extracted_text(document.storage_path)
        return document, extracted_text

    def delete(self, document_id: UUID) -> None:
        scope = self.workspace_resolver.resolve(self.session)
        self.session.rollback()
        deletion: StagedDeletion | None = None
        with self.storage.document_lock(scope.workspace_id, document_id):
            try:
                with self.session.begin():
                    scope = self.workspace_resolver.resolve(self.session)
                    repository = DocumentRepository(self.session, scope)
                    document = repository.get(document_id)
                    if document is None:
                        raise DocumentNotFoundError("Document not found")
                    deletion = self.storage.stage_delete(document.storage_path)
                    if not repository.delete(document_id):
                        raise DocumentNotFoundError("Document not found")
            except Exception:
                if deletion is not None:
                    try:
                        self.storage.restore_deletion(deletion)
                    except DocumentStorageError as restore_error:
                        raise StorageCleanupError(
                            "Database deletion failed and document files could not be restored"
                        ) from restore_error
                raise
        if deletion is None:
            raise StorageCleanupError("Document files were not staged for deletion")
        self.storage.finalize_deletion(deletion)

    def _read_limited(self, stream: BinaryIO) -> bytes:
        max_bytes = self.settings.max_upload_size_mb * 1024 * 1024
        data = bytearray()
        while chunk := stream.read(min(_UPLOAD_READ_SIZE, max_bytes + 1 - len(data))):
            data.extend(chunk)
            if len(data) > max_bytes:
                raise UploadTooLargeError(
                    f"File exceeds the {self.settings.max_upload_size_mb} MB upload limit"
                )
        if not data:
            raise DocumentValidationError("The uploaded file is empty")
        return bytes(data)
