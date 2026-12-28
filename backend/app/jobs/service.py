from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.models import BackgroundJob
from app.db.repositories.base import EntityNotFoundError
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobConflictError, JobRepository


class JobNotFoundError(LookupError):
    status_code = 404


class JobService:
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

    def enqueue_document_index(self, document_id: UUID) -> BackgroundJob:
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                documents = DocumentRepository(self.session, scope)
                document = documents.get(document_id)
                if document is None:
                    raise JobNotFoundError("Document not found")
                job = JobRepository(self.session, scope).enqueue_document_index(
                    document_id,
                    max_attempts=self.settings.job_max_attempts,
                )
                if job.status == "queued":
                    documents.set_processing_state(
                        document_id,
                        status=DocumentProcessingStatus.PROCESSING,
                        stage=DocumentProcessingStage.QUEUED,
                        error_message=None,
                    )
                return job
        except EntityNotFoundError as exc:
            raise JobNotFoundError("Document not found") from exc

    def get(self, job_id: UUID) -> BackgroundJob:
        scope = self.workspace_resolver.resolve(self.session)
        job = JobRepository(self.session, scope).get(job_id)
        if job is None:
            raise JobNotFoundError("Job not found")
        return job

    def list(self, *, limit: int, offset: int) -> list[BackgroundJob]:
        scope = self.workspace_resolver.resolve(self.session)
        return JobRepository(self.session, scope).list(limit=limit, offset=offset)

    def cancel(self, job_id: UUID) -> BackgroundJob:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            jobs = JobRepository(self.session, scope)
            job = jobs.get(job_id)
            if job is None:
                raise JobNotFoundError("Job not found")
            try:
                jobs.cancel(job_id)
            except JobConflictError:
                raise
            if job.document_id is not None:
                prior = job.payload
                DocumentRepository(self.session, scope).set_processing_state(
                    job.document_id,
                    status=DocumentProcessingStatus(
                        prior.get("previous_processing_status", "ready")
                    ),
                    stage=DocumentProcessingStage(
                        prior.get("previous_processing_stage", "ready")
                    ),
                    error_message=prior.get("previous_error_message"),
                )
            return job

    def retry(self, job_id: UUID) -> BackgroundJob:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            jobs = JobRepository(self.session, scope)
            if jobs.get(job_id) is None:
                raise JobNotFoundError("Job not found")
            return jobs.retry(job_id)
