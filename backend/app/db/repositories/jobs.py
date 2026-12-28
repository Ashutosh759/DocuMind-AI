from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.enums import JobStatus, JobType
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.db.models import BackgroundJob, Document, EvaluationRun
from app.db.repositories.base import EntityNotFoundError, RepositoryError, ScopedRepository
from app.db.repositories.documents import DocumentRepository


class JobConflictError(RepositoryError):
    """Raised when a job cannot be changed in its current state."""


class JobLeaseLostError(RepositoryError):
    """Raised when a worker no longer owns a claimed job."""


class JobRepository(ScopedRepository):
    def enqueue_document_index(
        self,
        document_id: UUID,
        *,
        max_attempts: int = 3,
    ) -> BackgroundJob:
        document = self.session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == self.scope.workspace_id,
            )
        )
        if document is None:
            raise EntityNotFoundError(
                f"Document {document_id} was not found in this workspace"
            )
        existing = self.session.scalar(
            select(BackgroundJob).where(
                BackgroundJob.workspace_id == self.scope.workspace_id,
                BackgroundJob.document_id == document_id,
                BackgroundJob.job_type == JobType.DOCUMENT_INDEX.value,
                BackgroundJob.status.in_(
                    [JobStatus.QUEUED.value, JobStatus.RUNNING.value]
                ),
            )
        )
        if existing is not None:
            return existing
        values = {
            "workspace_id": self.scope.workspace_id,
            "document_id": document_id,
            "job_type": JobType.DOCUMENT_INDEX.value,
            "max_attempts": max_attempts,
            "payload": {
                "previous_processing_status": document.processing_status,
                "previous_processing_stage": document.processing_stage,
                "previous_error_message": document.error_message,
            },
        }
        dialect_name = self.session.get_bind().dialect.name
        if dialect_name == "postgresql":
            insert = postgresql_insert(BackgroundJob)
        elif dialect_name == "sqlite":
            insert = sqlite_insert(BackgroundJob)
        else:
            job = BackgroundJob(**values)
            self.session.add(job)
            self._flush("enqueue document indexing")
            return job
        statement = (
            insert.values(**values)
            .on_conflict_do_nothing(
                index_elements=[
                    BackgroundJob.workspace_id,
                    BackgroundJob.document_id,
                ],
                index_where=text(
                    "job_type = 'document_index' AND status IN ('queued', 'running') "
                    "AND document_id IS NOT NULL"
                ),
            )
            .returning(BackgroundJob.id)
        )
        inserted_id = self.session.scalar(statement)
        if inserted_id is not None:
            inserted = self.session.scalar(
                select(BackgroundJob).where(
                    BackgroundJob.id == inserted_id,
                    BackgroundJob.workspace_id == self.scope.workspace_id,
                )
            )
            if inserted is None:
                raise RepositoryError("Created indexing job could not be reloaded")
            return inserted
        active = self.session.scalar(
            select(BackgroundJob).where(
                BackgroundJob.workspace_id == self.scope.workspace_id,
                BackgroundJob.document_id == document_id,
                BackgroundJob.job_type == JobType.DOCUMENT_INDEX.value,
                BackgroundJob.status.in_(
                    [JobStatus.QUEUED.value, JobStatus.RUNNING.value]
                ),
            )
        )
        if active is None:
            raise RepositoryError(
                "An indexing job conflicted but no active workspace job was found"
            )
        return active

    def enqueue_evaluation(
        self,
        evaluation_run_id: UUID,
        *,
        max_attempts: int = 3,
    ) -> BackgroundJob:
        evaluation_run = self.session.scalar(
            select(EvaluationRun.id).where(
                EvaluationRun.id == evaluation_run_id,
                EvaluationRun.workspace_id == self.scope.workspace_id,
            )
        )
        if evaluation_run is None:
            raise EntityNotFoundError(
                f"Evaluation run {evaluation_run_id} was not found in this workspace"
            )
        job = BackgroundJob(
            workspace_id=self.scope.workspace_id,
            evaluation_run_id=evaluation_run_id,
            job_type=JobType.EVALUATION.value,
            max_attempts=max_attempts,
        )
        self.session.add(job)
        self._flush("enqueue evaluation")
        return job

    def get(self, job_id: UUID) -> BackgroundJob | None:
        return self.session.scalar(
            select(BackgroundJob).where(
                BackgroundJob.id == job_id,
                BackgroundJob.workspace_id == self.scope.workspace_id,
            )
        )

    def list(self, *, limit: int = 50, offset: int = 0) -> list[BackgroundJob]:
        statement = (
            select(BackgroundJob)
            .where(BackgroundJob.workspace_id == self.scope.workspace_id)
            .order_by(BackgroundJob.created_at.desc(), BackgroundJob.id)
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(statement))

    def claim_next(
        self, *, worker_id: str, lease_seconds: int, global_claim: bool = False
    ) -> BackgroundJob | None:
        now = datetime.now(UTC)
        workspace_filter = [] if global_claim else [
            BackgroundJob.workspace_id == self.scope.workspace_id
        ]
        self.session.execute(
            update(BackgroundJob)
            .where(
                *workspace_filter,
                BackgroundJob.attempt_count >= BackgroundJob.max_attempts,
                or_(
                    and_(
                        BackgroundJob.status == JobStatus.QUEUED.value,
                        BackgroundJob.next_run_at <= now,
                    ),
                    and_(
                        BackgroundJob.status == JobStatus.RUNNING.value,
                        BackgroundJob.lease_expires_at <= now,
                    ),
                ),
            )
            .values(
                status=JobStatus.FAILED.value,
                completed_at=now,
                lease_owner=None,
                lease_expires_at=None,
                error_message="Worker lease expired after the maximum attempts",
                updated_at=now,
            )
        )
        statement = (
            select(BackgroundJob)
            .where(
                *workspace_filter,
                or_(
                    and_(
                        BackgroundJob.status == JobStatus.QUEUED.value,
                        BackgroundJob.next_run_at <= now,
                        BackgroundJob.attempt_count < BackgroundJob.max_attempts,
                    ),
                    and_(
                        BackgroundJob.status == JobStatus.RUNNING.value,
                        BackgroundJob.lease_expires_at <= now,
                        BackgroundJob.attempt_count < BackgroundJob.max_attempts,
                    ),
                )
            )
            .order_by(BackgroundJob.next_run_at, BackgroundJob.created_at, BackgroundJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = self.session.scalar(statement)
        if job is None:
            self.session.flush()
            return None
        job.status = JobStatus.RUNNING.value
        job.attempt_count += 1
        job.lease_owner = worker_id
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.error_message = None
        job.updated_at = now
        self._flush("claim background job")
        return job

    def renew_lease(
        self,
        job_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
    ) -> bool:
        now = datetime.now(UTC)
        statement = (
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.workspace_id == self.scope.workspace_id,
                BackgroundJob.status == JobStatus.RUNNING.value,
                BackgroundJob.lease_owner == worker_id,
            )
            .values(
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
            .returning(BackgroundJob.id)
        )
        return self.session.scalar(statement) is not None

    def complete(
        self,
        job_id: UUID,
        *,
        worker_id: str,
        result: dict[str, Any] | None = None,
    ) -> BackgroundJob:
        job = self._owned_running_job(job_id, worker_id)
        now = datetime.now(UTC)
        job.status = JobStatus.SUCCEEDED.value
        job.result = result or {}
        job.completed_at = now
        job.lease_owner = None
        job.lease_expires_at = None
        job.updated_at = now
        self._flush("complete background job")
        return job

    def fail(
        self,
        job_id: UUID,
        *,
        worker_id: str,
        error_message: str,
        retry_base_seconds: int,
    ) -> BackgroundJob:
        job = self._owned_running_job(job_id, worker_id)
        now = datetime.now(UTC)
        job.error_message = error_message[:1000]
        job.lease_owner = None
        job.lease_expires_at = None
        job.updated_at = now
        if job.attempt_count < job.max_attempts:
            delay = min(
                retry_base_seconds * (2 ** max(0, job.attempt_count - 1)),
                3600,
            )
            job.status = JobStatus.QUEUED.value
            job.next_run_at = now + timedelta(seconds=delay)
        else:
            job.status = JobStatus.FAILED.value
            job.completed_at = now
        if job.document_id is not None:
            DocumentRepository(self.session, self.scope).set_processing_state(
                job.document_id,
                status=(
                    DocumentProcessingStatus.PROCESSING
                    if job.status == JobStatus.QUEUED.value
                    else DocumentProcessingStatus.FAILED
                ),
                stage=(
                    DocumentProcessingStage.QUEUED
                    if job.status == JobStatus.QUEUED.value
                    else DocumentProcessingStage.FAILED
                ),
                error_message=job.error_message,
            )
        self._flush("fail background job")
        return job

    def cancel(self, job_id: UUID) -> bool:
        job = self.get(job_id)
        if job is None:
            raise EntityNotFoundError(f"Job {job_id} was not found in this workspace")
        if job.status != JobStatus.QUEUED.value:
            raise JobConflictError("Only queued jobs can be cancelled")
        now = datetime.now(UTC)
        job.status = JobStatus.CANCELLED.value
        job.completed_at = now
        job.updated_at = now
        self._flush("cancel background job")
        return True

    def retry(self, job_id: UUID) -> BackgroundJob:
        job = self.get(job_id)
        if job is None:
            raise EntityNotFoundError(f"Job {job_id} was not found in this workspace")
        if job.status != JobStatus.FAILED.value:
            raise JobConflictError("Only failed jobs can be retried")
        now = datetime.now(UTC)
        job.status = JobStatus.QUEUED.value
        job.attempt_count = 0
        job.next_run_at = now
        job.completed_at = None
        job.lease_owner = None
        job.lease_expires_at = None
        job.error_message = None
        job.updated_at = now
        self._flush("retry background job")
        if job.document_id is not None:
            DocumentRepository(self.session, self.scope).set_processing_state(
                job.document_id,
                status=DocumentProcessingStatus.PROCESSING,
                stage=DocumentProcessingStage.QUEUED,
                error_message=None,
            )
        return job

    def _owned_running_job(self, job_id: UUID, worker_id: str) -> BackgroundJob:
        job = self.get(job_id)
        if (
            job is None
            or job.status != JobStatus.RUNNING.value
            or job.lease_owner != worker_id
        ):
            raise JobLeaseLostError(f"Worker no longer owns job {job_id}")
        return job
