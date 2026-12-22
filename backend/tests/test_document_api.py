from collections.abc import Iterator
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.db.models import Document
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.base import RepositoryIntegrityError
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.workspaces import WorkspaceRepository
from app.main import create_app
from app.documents.service import DocumentService
from tests.test_document_loaders import create_docx, create_pdf


@pytest.fixture
def api_client(
    session: Session,
    engine,
    tmp_path,
) -> Iterator[tuple[TestClient, sessionmaker[Session], Settings]]:
    ensure_default_workspace(session)
    session.commit()
    settings = Settings(
        _env_file=None,
        upload_storage_path=tmp_path,
    )
    factory = create_session_factory(engine)
    with TestClient(create_app(settings=settings, session_factory=factory)) as client:
        yield client, factory, settings


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "expected"),
    [
        ("handbook.pdf", "application/pdf", create_pdf("PDF source text."), "PDF source text."),
        (
            "handbook.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            create_docx("DOCX source text."),
            "DOCX source text.",
        ),
        (
            "handbook.html",
            "text/html",
            b"<p>HTML source text.</p>",
            "HTML source text.",
        ),
        (
            "handbook.md",
            "text/markdown",
            b"# Handbook\n\nMarkdown source text.",
            "Handbook\n\nMarkdown source text.",
        ),
    ],
)
def test_upload_and_document_detail_expose_extraction_without_storage_path(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
    filename: str,
    content_type: str,
    content: bytes,
    expected: str,
) -> None:
    client, _, _ = api_client

    upload = client.post(
        "/api/v1/documents",
        files={"file": (filename, content, content_type)},
    )

    assert upload.status_code == 201
    document = upload.json()
    assert document["original_filename"] == filename
    assert document["processing_status"] == "ready"
    assert "storage_path" not in document

    detail = client.get(f"/api/v1/documents/{document['id']}")

    assert detail.status_code == 200
    assert detail.json()["extracted_text"] == expected
    assert "storage_path" not in detail.json()


def test_rejects_unsupported_and_mismatched_uploads_without_persisting_them(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, factory, settings = api_client

    unsupported = client.post(
        "/api/v1/documents",
        files={"file": ("program.exe", b"no", "application/octet-stream")},
    )
    mismatch = client.post(
        "/api/v1/documents",
        files={"file": ("policy.pdf", b"<p>not a PDF</p>", "text/html")},
    )

    assert unsupported.status_code == 415
    assert mismatch.status_code == 415
    with factory() as session:
        assert session.scalar(select(Document.id)) is None
    assert not any(path.is_file() for path in settings.upload_storage_path.rglob("*"))


def test_extraction_failure_is_persisted_and_returned_with_document_id(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, factory, settings = api_client

    response = client.post(
        "/api/v1/documents",
        files={"file": ("broken.pdf", b"%PDF-1.4 malformed", "application/pdf")},
    )

    assert response.status_code == 422
    document_id = UUID(response.json()["document_id"])
    with factory() as session:
        document = session.get(Document, document_id)
        assert document is not None
        assert document.processing_status == "failed"
        assert document.processing_stage == "failed"
        assert document.error_message
        assert (settings.upload_storage_path / document.storage_path).is_file()
    detail = client.get(f"/api/v1/documents/{document_id}")
    assert detail.status_code == 200
    assert detail.json()["processing_status"] == "failed"
    assert detail.json()["extracted_text"] is None


def test_rejects_uploads_over_configured_limit(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, factory, settings = api_client

    response = client.post(
        "/api/v1/documents",
        files={
            "file": (
                "oversized.md",
                b"x" * (settings.max_upload_size_mb * 1024 * 1024 + 1),
                "text/markdown",
            )
        },
    )

    assert response.status_code == 413
    with factory() as session:
        assert session.scalar(select(Document.id)) is None
    assert not any(path.is_file() for path in settings.upload_storage_path.rglob("*"))


def test_rejects_request_body_over_limit_before_multipart_processing(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
    tmp_path,
) -> None:
    _, factory, _ = api_client
    settings = Settings(
        _env_file=None,
        upload_storage_path=tmp_path / "small-limit",
        max_upload_size_mb=1,
    )
    with TestClient(create_app(settings=settings, session_factory=factory)) as client:
        response = client.post(
            "/api/v1/documents",
            files={
                "file": (
                    "oversized.md",
                    b"x" * (3 * 1024 * 1024),
                    "text/markdown",
                )
            },
        )

    assert response.status_code == 413
    assert not settings.upload_storage_path.exists()


def test_document_list_is_paginated_searchable_and_workspace_scoped(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
    session: Session,
) -> None:
    client, factory, _ = api_client
    first_scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    foreign_workspace = WorkspaceRepository(
        session, WorkspaceScope(workspace_id=uuid4())
    ).create("Other workspace")
    alpha_document = DocumentRepository(session, first_scope).create(
        filename="alpha.md",
        original_filename="Alpha Guide.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="test/alpha.md",
    )
    foreign_document = DocumentRepository(
        session, WorkspaceScope(workspace_id=foreign_workspace.id)
    ).create(
        filename="secret.md",
        original_filename="Secret Guide.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="test/secret.md",
    )
    collection = CollectionRepository(session, first_scope).create("Alpha set")
    CollectionRepository(session, first_scope).add_document(
        collection.id,
        alpha_document.id,
    )
    session.commit()

    listed = client.get(
        "/api/v1/documents",
        params={"search": "alpha", "limit": 1, "offset": 0},
    )
    spoofed = client.get(
        "/api/v1/documents",
        params={"workspace_id": str(foreign_workspace.id)},
    )
    foreign_detail = client.get(f"/api/v1/documents/{foreign_document.id}")
    collection_list = client.get(
        "/api/v1/documents",
        params={"collection_id": str(collection.id)},
    )

    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["original_filename"] == "Alpha Guide.md"
    assert spoofed.status_code == 200
    assert all(
        item["original_filename"] != "Secret Guide.md"
        for item in spoofed.json()["items"]
    )
    assert foreign_detail.status_code == 404
    assert collection_list.status_code == 200
    assert collection_list.json()["total"] == 1
    with factory() as other_session:
        assert other_session.scalar(
            select(Document.id).where(Document.id == foreign_document.id)
        )


def test_upload_ignores_client_supplied_workspace_id(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
    session: Session,
) -> None:
    client, factory, _ = api_client
    foreign_workspace = WorkspaceRepository(
        session, WorkspaceScope(workspace_id=uuid4())
    ).create("Client requested workspace")
    session.commit()

    response = client.post(
        "/api/v1/documents",
        params={"workspace_id": str(foreign_workspace.id)},
        files={"file": ("local.md", b"Local workspace only.", "text/markdown")},
    )

    assert response.status_code == 201
    with factory() as other_session:
        stored_document = other_session.get(Document, UUID(response.json()["id"]))
        assert stored_document is not None
        assert stored_document.workspace_id == LOCAL_WORKSPACE_ID


def test_api_requires_default_workspace_to_be_provisioned(
    engine,
    tmp_path,
) -> None:
    factory = create_session_factory(engine)
    settings = Settings(_env_file=None, upload_storage_path=tmp_path)

    with TestClient(create_app(settings=settings, session_factory=factory)) as client:
        response = client.get("/api/v1/documents")

    assert response.status_code == 503
    assert "not provisioned" in response.json()["detail"]


def test_delete_removes_document_record_and_private_files(
    api_client: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, factory, settings = api_client
    upload = client.post(
        "/api/v1/documents",
        files={"file": ("delete-me.md", b"Private text", "text/markdown")},
    )
    document_id = upload.json()["id"]
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["extracted_text"] == "Private text"

    deleted = client.delete(f"/api/v1/documents/{document_id}")

    assert deleted.status_code == 204
    assert client.get(f"/api/v1/documents/{document_id}").status_code == 404
    with factory() as session:
        assert session.scalar(
            select(Document.id).where(Document.id == UUID(document_id))
        ) is None
    assert not any(
        path.is_file()
        for path in (
            settings.upload_storage_path / str(LOCAL_WORKSPACE_ID)
        ).rglob("*")
    )
    assert not any(
        path.is_file()
        for path in (settings.upload_storage_path / ".trash").rglob("*")
    )


def test_failed_database_insert_cleans_up_uploaded_files(
    session: Session,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ensure_default_workspace(session)
    session.commit()
    settings = Settings(_env_file=None, upload_storage_path=tmp_path)
    service = DocumentService(session, settings=settings)

    def reject_insert(*_args, **_kwargs):
        raise RepositoryIntegrityError("test database rejection")

    monkeypatch.setattr(DocumentRepository, "create", reject_insert)

    with pytest.raises(RepositoryIntegrityError, match="test database rejection"):
        service.upload(
            filename="policy.md",
            content_type="text/markdown",
            stream=BytesIO(b"Valid document text."),
        )

    assert session.scalar(select(Document.id)) is None
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


def test_failed_database_delete_restores_original_and_extracted_files(
    session: Session,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ensure_default_workspace(session)
    session.commit()
    settings = Settings(_env_file=None, upload_storage_path=tmp_path)
    service = DocumentService(session, settings=settings)
    document = service.upload(
        filename="policy.md",
        content_type="text/markdown",
        stream=BytesIO(b"Valid document text."),
    )
    original_path = tmp_path / document.storage_path
    extracted_path = original_path.with_name(
        f"{original_path.stem}.extracted.txt"
    )

    def reject_delete(*_args, **_kwargs):
        raise RepositoryIntegrityError("test database rejection")

    monkeypatch.setattr(DocumentRepository, "delete", reject_delete)

    with pytest.raises(RepositoryIntegrityError, match="test database rejection"):
        service.delete(document.id)

    assert original_path.is_file()
    assert extracted_path.is_file()
    assert session.scalar(
        select(Document.id).where(Document.id == document.id)
    ) == document.id
