from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.core.workspace import LocalWorkspaceResolver
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobLeaseLostError, JobRepository
from app.jobs.service import JobNotFoundError, JobService
from app.main import create_app


def _create_document(session, scope):
    document = DocumentRepository(session, scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="job.md",
        file_type="text/markdown",
        file_size=20,
        storage_path="test/job.md",
    )
    DocumentRepository(session, scope).set_processing_state(
        document.id,
        status=DocumentProcessingStatus.READY,
        stage=DocumentProcessingStage.READY,
    )
    return document


def test_index_job_enqueue_is_scoped_deduplicated_and_cancellable(session) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = _create_document(session, scope)
    session.commit()
    service = JobService(session, settings=Settings(_env_file=None))

    first = service.enqueue_document_index(document.id)
    second = service.enqueue_document_index(document.id)
    assert first.id == second.id
    assert first.status == "queued"

    cancelled = service.cancel(first.id)
    assert cancelled.status == "cancelled"
    session.expire_all()
    restored = DocumentRepository(session, scope).get(document.id)
    assert restored is not None
    assert restored.processing_status == DocumentProcessingStatus.READY.value
    assert restored.processing_stage == DocumentProcessingStage.READY.value


def test_job_claim_renews_and_recovers_expired_worker_lease(session) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = _create_document(session, scope)
    repository = JobRepository(session, scope)
    job = repository.enqueue_document_index(document.id)
    session.commit()

    with session.begin():
        claimed = repository.claim_next(worker_id="worker-one", lease_seconds=30)
        assert claimed is not None
        assert claimed.id == job.id
        assert claimed.attempt_count == 1
        assert repository.renew_lease(
            job.id,
            worker_id="worker-one",
            lease_seconds=30,
        )
    session.expire_all()
    stored = repository.get(job.id)
    assert stored is not None
    stored.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    with session.begin():
        recovered = repository.claim_next(worker_id="worker-two", lease_seconds=30)
        assert recovered is not None
        assert recovered.id == job.id
        assert recovered.attempt_count == 2
        with pytest.raises(JobLeaseLostError):
            repository.complete(job.id, worker_id="worker-one")
        repository.fail(
            job.id,
            worker_id="worker-two",
            error_message="retry test",
            retry_base_seconds=1,
        )
    session.expire_all()
    stored = repository.get(job.id)
    assert stored is not None
    assert stored.status == "queued"
    assert stored.lease_owner is None


def test_failed_job_can_be_retried_with_a_new_attempt_budget(session) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = _create_document(session, scope)
    repository = JobRepository(session, scope)
    job = repository.enqueue_document_index(document.id, max_attempts=1)
    session.commit()

    with session.begin():
        claimed = repository.claim_next(worker_id="worker", lease_seconds=30)
        assert claimed is not None
        repository.fail(
            job.id,
            worker_id="worker",
            error_message="Model unavailable",
            retry_base_seconds=1,
        )
    session.expire_all()
    failed = repository.get(job.id)
    assert failed is not None
    assert failed.status == "failed"
    session.rollback()

    with session.begin():
        retried = repository.retry(job.id)
        assert retried.status == "queued"
        assert retried.attempt_count == 0
        assert retried.error_message is None


def test_job_repository_does_not_expose_foreign_workspace_jobs(session) -> None:
    ensure_default_workspace(session)
    default_scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    foreign_id = uuid4()
    from app.db.repositories.workspaces import WorkspaceRepository

    foreign_scope = WorkspaceScope(workspace_id=foreign_id)
    WorkspaceRepository(session, foreign_scope).create("Foreign")
    foreign_document = _create_document(session, foreign_scope)
    JobRepository(session, foreign_scope).enqueue_document_index(foreign_document.id)
    session.commit()

    local_jobs = JobRepository(session, default_scope)
    assert local_jobs.list() == []
    with pytest.raises(JobNotFoundError):
        JobService(
            session,
            settings=Settings(_env_file=None),
            workspace_resolver=LocalWorkspaceResolver(),
        ).get(uuid4())


def test_index_api_queues_job_and_exposes_workspace_scoped_status(
    session,
    engine,
) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = _create_document(session, scope)
    session.commit()
    app = create_app(
        settings=Settings(_env_file=None),
        session_factory=create_session_factory(engine),
    )

    with TestClient(app) as client:
        queued = client.post(f"/api/v1/documents/{document.id}/index")
        status = client.get(f"/api/v1/jobs/{queued.json()['id']}")

    assert queued.status_code == 202
    assert queued.json()["status"] == "queued"
    assert status.status_code == 200
    assert status.json()["id"] == queued.json()["id"]
