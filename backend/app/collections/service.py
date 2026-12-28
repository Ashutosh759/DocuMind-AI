from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.scope import WorkspaceScope
from app.core.config import Settings, get_settings
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.models import Collection, CollectionDocument, Document
from app.db.repositories.base import EntityNotFoundError
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.documents import DocumentRepository


class CollectionNotFoundError(LookupError):
    status_code = 404


class CollectionService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        workspace_resolver: WorkspaceResolver | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.workspace_resolver = workspace_resolver or workspace_resolver_for(self.settings)

    def create(self, *, name: str, description: str | None) -> Collection:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            return CollectionRepository(self.session, scope).create(
                name.strip(),
                description.strip() if description else None,
            )

    def list(self) -> list[Collection]:
        scope = self.workspace_resolver.resolve(self.session)
        return CollectionRepository(self.session, scope).list()

    def get(self, collection_id: UUID) -> Collection:
        scope = self.workspace_resolver.resolve(self.session)
        collection = CollectionRepository(self.session, scope).get(collection_id)
        if collection is None:
            raise CollectionNotFoundError("Collection not found")
        return collection

    def get_detail(self, collection_id: UUID) -> tuple[Collection, list[Document]]:
        scope = self.workspace_resolver.resolve(self.session)
        repository = CollectionRepository(self.session, scope)
        collection = repository.get(collection_id)
        if collection is None:
            raise CollectionNotFoundError("Collection not found")
        return collection, repository.documents(collection_id)

    def update(
        self,
        collection_id: UUID,
        *,
        name: str | None,
        description: str | None,
        update_description: bool,
    ) -> Collection:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            collection = CollectionRepository(self.session, scope).update(
                collection_id,
                name=name,
                description=description.strip() if description else None,
                update_description=update_description,
            )
            if collection is None:
                raise CollectionNotFoundError("Collection not found")
            return collection

    def delete(self, collection_id: UUID) -> None:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            if not CollectionRepository(self.session, scope).delete(collection_id):
                raise CollectionNotFoundError("Collection not found")

    def add_document(
        self,
        collection_id: UUID,
        document_id: UUID,
    ) -> CollectionDocument:
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                return CollectionRepository(self.session, scope).add_document(
                    collection_id,
                    document_id,
                )
        except EntityNotFoundError as exc:
            raise CollectionNotFoundError(
                "Collection or document not found in this workspace"
            ) from exc

    def remove_document(
        self,
        collection_id: UUID,
        document_id: UUID,
    ) -> None:
        with self.session.begin():
            scope: WorkspaceScope = self.workspace_resolver.resolve(self.session)
            repository = CollectionRepository(self.session, scope)
            if repository.get(collection_id) is None:
                raise CollectionNotFoundError("Collection not found")
            if DocumentRepository(self.session, scope).get(document_id) is None:
                raise CollectionNotFoundError("Document not found")
            if not repository.remove_document(collection_id, document_id):
                raise CollectionNotFoundError("Collection membership not found")
