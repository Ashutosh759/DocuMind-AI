from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.sql import Select

from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.db.models import CollectionDocument, Document
from app.db.repositories.base import ScopedRepository


class DocumentRepository(ScopedRepository):
    def create(
        self,
        *,
        document_id: UUID | None = None,
        filename: str,
        original_filename: str,
        file_type: str,
        file_size: int,
        storage_path: str,
        expires_at=None,
    ) -> Document:
        document = Document(
            workspace_id=self.scope.workspace_id,
            filename=filename,
            original_filename=original_filename,
            file_type=file_type,
            file_size=file_size,
            storage_path=storage_path,
            expires_at=expires_at,
        )
        if document_id is not None:
            document.id = document_id
        self.session.add(document)
        self._flush("create document")
        return document

    def get(self, document_id: UUID) -> Document | None:
        return self.session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        )

    def get_any(self, document_id: UUID) -> Document | None:
        return self.session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
        )

    def count_active(self) -> int:
        return self.session.scalar(
            select(func.count()).select_from(Document).where(
                Document.workspace_id == self.scope.workspace_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        ) or 0

    @staticmethod
    def expired(session, *, limit: int = 100) -> list[Document]:
        cutoff = datetime.now(UTC)
        return list(session.scalars(
            select(Document)
            .where(Document.expires_at.is_not(None), Document.expires_at <= cutoff)
            .order_by(Document.expires_at, Document.id)
            .limit(limit)
        ))

    def list(
        self,
        *,
        processing_status: DocumentProcessingStatus | None = None,
        collection_id: UUID | None = None,
        search: str | None = None,
        sort_by: str = "created_at",
        descending: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Document]:
        statement = self._filtered_statement(
            processing_status=processing_status,
            collection_id=collection_id,
            search=search,
        )
        sort_columns = {
            "created_at": Document.created_at,
            "updated_at": Document.updated_at,
            "filename": Document.original_filename,
            "file_size": Document.file_size,
            "processing_status": Document.processing_status,
        }
        sort_column = sort_columns.get(sort_by)
        if sort_column is None:
            raise ValueError(f"Unsupported document sort field: {sort_by}")
        ordering = sort_column.desc() if descending else sort_column.asc()
        statement = statement.order_by(ordering, Document.id).limit(limit).offset(offset)
        return list(self.session.scalars(statement))

    def count(
        self,
        *,
        processing_status: DocumentProcessingStatus | None = None,
        collection_id: UUID | None = None,
        search: str | None = None,
    ) -> int:
        statement = self._filtered_statement(
            processing_status=processing_status,
            collection_id=collection_id,
            search=search,
        )
        return self.session.scalar(
            select(func.count()).select_from(statement.subquery())
        ) or 0

    def _filtered_statement(
        self,
        *,
        processing_status: DocumentProcessingStatus | None,
        collection_id: UUID | None,
        search: str | None,
    ) -> Select[tuple[Document]]:
        statement = select(Document).where(
            Document.workspace_id == self.scope.workspace_id,
            or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
        )
        if processing_status is not None:
            statement = statement.where(
                Document.processing_status == processing_status.value
            )
        if collection_id is not None:
            association = select(CollectionDocument.document_id).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
            )
            statement = statement.where(Document.id.in_(association))
        if search:
            escaped_search = (
                search.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            statement = statement.where(
                Document.original_filename.ilike(
                    f"%{escaped_search}%",
                    escape="\\",
                )
            )
        return statement

    def set_processing_state(
        self,
        document_id: UUID,
        *,
        status: DocumentProcessingStatus,
        stage: DocumentProcessingStage,
        error_message: str | None = None,
    ) -> Document | None:
        document = self.get(document_id)
        if document is None:
            return None
        document.processing_status = status.value
        document.processing_stage = stage.value
        document.error_message = error_message
        self._flush("update document processing state")
        return document

    def delete(self, document_id: UUID) -> bool:
        document = self.get_any(document_id)
        if document is None:
            return False
        self.session.delete(document)
        self._flush("delete document")
        return True
