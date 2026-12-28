from typing import Any, Sequence
from uuid import UUID
from uuid import uuid4

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.enums import DocumentProcessingStatus
from app.db.models import Chunk, CollectionDocument, Document
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class ChunkRepository(ScopedRepository):
    def create(
        self,
        *,
        document_id: UUID,
        chunk_id: UUID | None = None,
        chunk_index: int,
        content: str,
        token_count: int,
        page_number: int | None = None,
        section_heading: str | None = None,
        metadata: dict[str, Any] | None = None,
        embedding: list[float] | None = None,
    ) -> Chunk:
        document_exists = self.session.scalar(
            select(Document.id).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
        )
        if document_exists is None:
            raise EntityNotFoundError(
                f"Document {document_id} was not found in this workspace"
            )

        chunk = Chunk(
            workspace_id=self.scope.workspace_id,
            document_id=document_id,
            chunk_index=chunk_index,
            content=content,
            token_count=token_count,
            page_number=page_number,
            section_heading=section_heading,
            chunk_metadata=metadata or {},
            embedding=embedding,
        )
        if chunk_id is not None:
            chunk.id = chunk_id
        self.session.add(chunk)
        self._flush("create chunk")
        return chunk

    def create_many(
        self,
        *,
        document_id: UUID,
        chunks: Sequence[dict[str, Any]],
    ) -> list[Chunk]:
        document_exists = self.session.scalar(
            select(Document.id).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
        )
        if document_exists is None:
            raise EntityNotFoundError(
                f"Document {document_id} was not found in this workspace"
            )
        entities = [
            Chunk(
                id=values.get("id", uuid4()),
                workspace_id=self.scope.workspace_id,
                document_id=document_id,
                chunk_index=values["chunk_index"],
                content=values["content"],
                token_count=values["token_count"],
                page_number=values.get("page_number"),
                section_heading=values.get("section_heading"),
                chunk_metadata=values.get("metadata") or {},
                embedding=values["embedding"],
            )
            for values in chunks
        ]
        self.session.add_all(entities)
        self._flush("create document chunks")
        return entities

    def delete_for_document(self, document_id: UUID) -> int:
        statement = delete(Chunk).where(
            Chunk.workspace_id == self.scope.workspace_id,
            Chunk.document_id == document_id,
        )
        count = self.session.scalar(
            select(func.count()).select_from(Chunk).where(
                Chunk.workspace_id == self.scope.workspace_id,
                Chunk.document_id == document_id,
            )
        ) or 0
        self.session.execute(statement)
        return count

    def get(self, chunk_id: UUID) -> Chunk | None:
        return self.session.scalar(
            select(Chunk).where(
                Chunk.id == chunk_id,
                Chunk.workspace_id == self.scope.workspace_id,
            )
        )

    def list_for_document(self, document_id: UUID) -> list[Chunk]:
        statement = (
            select(Chunk)
            .where(
                Chunk.workspace_id == self.scope.workspace_id,
                Chunk.document_id == document_id,
            )
            .order_by(Chunk.chunk_index)
        )
        return list(self.session.scalars(statement))

    def lexical_corpus(
        self,
        *,
        collection_id: UUID | None,
        document_id: UUID | None,
        max_chunks: int,
    ) -> list[tuple[Chunk, Document]]:
        statement = (
            select(Chunk, Document)
            .join(
                Document,
                (Document.id == Chunk.document_id)
                & (Document.workspace_id == Chunk.workspace_id),
            )
            .where(
                Chunk.workspace_id == self.scope.workspace_id,
                Document.processing_status == DocumentProcessingStatus.READY.value,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        )
        if document_id is not None:
            statement = statement.where(Document.id == document_id)
        if collection_id is not None:
            association = select(CollectionDocument.document_id).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
            )
            statement = statement.where(Document.id.in_(association))
        rows = list(
            self.session.execute(
                statement.order_by(Chunk.id).limit(max_chunks + 1)
            )
        )
        if len(rows) > max_chunks:
            raise BM25CorpusLimitError(
                f"Filtered corpus exceeds the configured BM25 limit of {max_chunks} chunks"
            )
        return [(chunk, document) for chunk, document in rows]

    def semantic_candidates(
        self,
        *,
        query_embedding: Sequence[float],
        collection_id: UUID | None,
        document_id: UUID | None,
        limit: int,
    ) -> list[tuple[Chunk, Document, float]]:
        if self.session.get_bind().dialect.name != "postgresql":
            raise VectorSearchUnavailableError(
                "Semantic vector retrieval requires PostgreSQL with pgvector"
            )
        distance = Chunk.embedding.cosine_distance(list(query_embedding)).label(
            "cosine_distance"
        )
        statement = (
            select(Chunk, Document, distance)
            .join(
                Document,
                (Document.id == Chunk.document_id)
                & (Document.workspace_id == Chunk.workspace_id),
            )
            .where(
                Chunk.workspace_id == self.scope.workspace_id,
                Chunk.embedding.is_not(None),
                Document.processing_status == DocumentProcessingStatus.READY.value,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        )
        if document_id is not None:
            statement = statement.where(Document.id == document_id)
        if collection_id is not None:
            association = select(CollectionDocument.document_id).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
            )
            statement = statement.where(Document.id.in_(association))
        result = self.session.execute(
            statement.order_by(distance.asc(), Chunk.id.asc()).limit(limit)
        )
        return [
            (chunk, document, float(cosine_distance))
            for chunk, document, cosine_distance in result
        ]

    def context_chunks(
        self,
        *,
        chunk_ids: Sequence[UUID],
        collection_id: UUID | None,
        document_id: UUID | None,
    ) -> list[tuple[Chunk, Document]]:
        if not chunk_ids:
            return []
        statement = (
            select(Chunk, Document)
            .join(
                Document,
                (Document.id == Chunk.document_id)
                & (Document.workspace_id == Chunk.workspace_id),
            )
            .where(
                Chunk.id.in_(chunk_ids),
                Chunk.workspace_id == self.scope.workspace_id,
                Document.processing_status == DocumentProcessingStatus.READY.value,
            )
        )
        if document_id is not None:
            statement = statement.where(Document.id == document_id)
        if collection_id is not None:
            association = select(CollectionDocument.document_id).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
            )
            statement = statement.where(Document.id.in_(association))
        return [
            (chunk, document)
            for chunk, document in self.session.execute(statement)
        ]


class BM25CorpusLimitError(RuntimeError):
    """Raised rather than silently truncating an oversized BM25 corpus."""


class VectorSearchUnavailableError(RuntimeError):
    """Raised when semantic search is attempted without PostgreSQL/pgvector."""
