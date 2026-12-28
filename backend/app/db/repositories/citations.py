from uuid import UUID

from sqlalchemy import func, or_, select

from app.db.models import Chunk, Citation, Document, Message
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class CitationRepository(ScopedRepository):
    def create(
        self,
        *,
        message_id: UUID,
        chunk_id: UUID,
        document_id: UUID,
        quoted_evidence: str,
    ) -> Citation:
        message_exists = self.session.scalar(
            select(Message.id).where(
                Message.id == message_id,
                Message.workspace_id == self.scope.workspace_id,
            )
        )
        if message_exists is None:
            raise EntityNotFoundError(f"Message {message_id} was not found in this workspace")

        chunk_exists = self.session.scalar(
            select(Chunk.id).where(
                Chunk.id == chunk_id,
                Chunk.document_id == document_id,
                Chunk.workspace_id == self.scope.workspace_id,
            )
        )
        if chunk_exists is None:
            raise EntityNotFoundError(
                f"Chunk {chunk_id} was not found for document {document_id} "
                "in this workspace"
            )
        document_exists = self.session.scalar(
            select(Document.id).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        )
        if document_exists is None:
            raise EntityNotFoundError(
                f"Document {document_id} was not found in this workspace"
            )

        citation = Citation(
            workspace_id=self.scope.workspace_id,
            message_id=message_id,
            chunk_id=chunk_id,
            document_id=document_id,
            quoted_evidence=quoted_evidence,
        )
        self.session.add(citation)
        self._flush("create citation")
        return citation

    def list_for_message(self, message_id: UUID) -> list[Citation]:
        statement = (
            select(Citation)
            .join(
                Document,
                (Document.id == Citation.document_id)
                & (Document.workspace_id == Citation.workspace_id),
            )
            .where(
                Citation.workspace_id == self.scope.workspace_id,
                Citation.message_id == message_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
            .order_by(Citation.created_at, Citation.id)
        )
        return list(self.session.scalars(statement))
