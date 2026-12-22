from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.scope import WorkspaceScope
from app.db.base import Base
from app.db.models import Document, Workspace
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.workspaces import WorkspaceRepository


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine, autoflush=False, expire_on_commit=False) as session:
        yield session


def create_workspace(session: Session, workspace_id: UUID | None = None) -> Workspace:
    scope = WorkspaceScope(workspace_id=workspace_id or uuid4())
    return WorkspaceRepository(session, scope).create("Test workspace")


def create_document(session: Session, workspace_id: UUID) -> Document:
    scope = WorkspaceScope(workspace_id=workspace_id)
    return DocumentRepository(session, scope).create(
        filename="policy.pdf",
        original_filename="Policy.pdf",
        file_type="application/pdf",
        file_size=100,
        storage_path="test/policy.pdf",
    )
