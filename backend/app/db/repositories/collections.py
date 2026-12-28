from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, or_, select

from app.db.models import Collection, CollectionDocument, Document
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class CollectionRepository(ScopedRepository):
    def create(self, name: str, description: str | None = None) -> Collection:
        collection = Collection(
            workspace_id=self.scope.workspace_id,
            name=name,
            description=description,
        )
        self.session.add(collection)
        self._flush("create collection")
        return collection

    def get(self, collection_id: UUID) -> Collection | None:
        return self.session.scalar(
            select(Collection).where(
                Collection.id == collection_id,
                Collection.workspace_id == self.scope.workspace_id,
            )
        )

    def list(self) -> list[Collection]:
        statement = (
            select(Collection)
            .where(Collection.workspace_id == self.scope.workspace_id)
            .order_by(Collection.created_at, Collection.id)
        )
        return list(self.session.scalars(statement))

    def update(
        self,
        collection_id: UUID,
        *,
        name: str | None = None,
        description: str | None,
        update_description: bool = True,
    ) -> Collection | None:
        collection = self.get(collection_id)
        if collection is None:
            return None
        if name is not None:
            collection.name = name
        if update_description:
            collection.description = description
        self._flush("update collection")
        return collection

    def delete(self, collection_id: UUID) -> bool:
        collection = self.get(collection_id)
        if collection is None:
            return False
        self.session.delete(collection)
        self._flush("delete collection")
        return True

    def add_document(self, collection_id: UUID, document_id: UUID) -> CollectionDocument:
        collection = self.get(collection_id)
        if collection is None:
            raise EntityNotFoundError(
                f"Collection {collection_id} was not found in this workspace"
            )
        document = self.session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
        )
        if document is None:
            raise EntityNotFoundError(
                f"Document {document_id} was not found in this workspace"
            )

        existing = self.session.scalar(
            select(CollectionDocument).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
                CollectionDocument.document_id == document_id,
            )
        )
        if existing is not None:
            return existing
        association = CollectionDocument(
            workspace_id=self.scope.workspace_id,
            collection_id=collection_id,
            document_id=document_id,
        )
        self.session.add(association)
        self._flush("add document to collection")
        return association

    def documents(self, collection_id: UUID) -> list[Document]:
        if self.get(collection_id) is None:
            raise EntityNotFoundError(
                f"Collection {collection_id} was not found in this workspace"
            )
        statement = (
            select(Document)
            .join(
                CollectionDocument,
                (CollectionDocument.document_id == Document.id)
                & (CollectionDocument.workspace_id == Document.workspace_id),
            )
            .where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
                Document.workspace_id == self.scope.workspace_id,
                or_(Document.expires_at.is_(None), Document.expires_at > func.now()),
            )
            .order_by(Document.created_at, Document.id)
        )
        return list(self.session.scalars(statement))

    def remove_document(self, collection_id: UUID, document_id: UUID) -> bool:
        association = self.session.scalar(
            select(CollectionDocument).where(
                CollectionDocument.workspace_id == self.scope.workspace_id,
                CollectionDocument.collection_id == collection_id,
                CollectionDocument.document_id == document_id,
            )
        )
        if association is None:
            return False
        self.session.delete(association)
        self._flush("remove document from collection")
        return True
