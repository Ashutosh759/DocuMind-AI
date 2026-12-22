from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.workspaces import WorkspaceRepository
from app.main import create_app


def test_collection_crud_and_document_membership_are_scoped(
    session,
    engine,
) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = DocumentRepository(session, scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="policy.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="test/policy.md",
    )
    foreign_id = uuid4()
    foreign_scope = WorkspaceScope(workspace_id=foreign_id)
    WorkspaceRepository(session, foreign_scope).create("Foreign")
    foreign_document = DocumentRepository(session, foreign_scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="private.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="foreign/private.md",
    )
    session.commit()
    app = create_app(
        settings=Settings(_env_file=None),
        session_factory=create_session_factory(engine),
    )

    with TestClient(app) as client:
        created = client.post(
            "/api/v1/collections",
            json={"name": "Policies", "description": "Internal"},
        )
        collection_id = created.json()["id"]
        added = client.put(
            f"/api/v1/collections/{collection_id}/documents/{document.id}"
        )
        duplicate = client.put(
            f"/api/v1/collections/{collection_id}/documents/{document.id}"
        )
        detail = client.get(f"/api/v1/collections/{collection_id}")
        foreign = client.put(
            f"/api/v1/collections/{collection_id}/documents/{foreign_document.id}"
        )
        patched = client.patch(
            f"/api/v1/collections/{collection_id}",
            json={"description": None},
        )
        deleted = client.delete(f"/api/v1/collections/{collection_id}")

    assert created.status_code == 201
    assert added.status_code == duplicate.status_code == 201
    assert detail.status_code == 200
    assert [item["id"] for item in detail.json()["documents"]] == [str(document.id)]
    assert foreign.status_code == 404
    assert patched.status_code == 200
    assert patched.json()["description"] is None
    assert deleted.status_code == 204
