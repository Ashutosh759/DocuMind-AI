from __future__ import annotations

from threading import Event, Thread
import logging
import signal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.enums import JobType
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.core.workspace import FixedWorkspaceResolver, LocalWorkspaceResolver
from app.db.database import create_database_engine, create_session_factory
from app.db.repositories.jobs import JobRepository

logger = logging.getLogger("documind.worker")


class JobWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        settings: Settings | None = None,
        worker_id: str | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings or get_settings()
        self.workspace_resolver = LocalWorkspaceResolver()
        self.worker_id = (worker_id or f"documind-{uuid4().hex}")[:120]

    def run_once(self) -> bool:
        with self.session_factory() as session:
            with session.begin():
                scope = (
                    WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
                    if self.settings.runtime_mode == "hosted_demo"
                    else self.workspace_resolver.resolve(session)
                )
                job = JobRepository(session, scope).claim_next(
                    worker_id=self.worker_id,
                    lease_seconds=self.settings.job_lease_seconds,
                    global_claim=self.settings.runtime_mode == "hosted_demo",
                )
                if job is None:
                    return False
                job_id = job.id
                job_type = job.job_type
                workspace_id = job.workspace_id
                document_id = job.document_id
                evaluation_run_id = job.evaluation_run_id

        stop_heartbeat = Event()
        heartbeat = Thread(
            target=self._renew_lease,
            args=(job_id, workspace_id, stop_heartbeat),
            name=f"job-lease-{job_id}",
            daemon=True,
        )
        heartbeat.start()
        try:
            result = self._execute(
                job_type=job_type,
                document_id=document_id,
                evaluation_run_id=evaluation_run_id,
                job_id=job_id,
                workspace_id=workspace_id,
            )
        except Exception as exc:
            logger.exception(
                "Background job failed",
                extra={"job_id": str(job_id)},
            )
            self._fail_job(job_id, workspace_id, exc)
        else:
            self._complete_job(job_id, workspace_id, result)
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=5)
        return True

    def run_forever(self, stop_event: Event) -> None:
        while not stop_event.is_set():
            try:
                claimed = self.run_once()
            except Exception:
                logger.exception("Could not claim a background job")
                claimed = False
            if not claimed:
                stop_event.wait(self.settings.job_worker_poll_seconds)

    def _execute(
        self,
        *,
        job_type: str,
        document_id: UUID | None,
        evaluation_run_id: UUID | None,
        job_id: UUID,
        workspace_id: UUID,
    ) -> dict:
        scope_resolver = (
            FixedWorkspaceResolver(WorkspaceScope(workspace_id=workspace_id))
            if self.settings.runtime_mode == "hosted_demo"
            else LocalWorkspaceResolver()
        )
        with self.session_factory() as session:
            if job_type == JobType.DOCUMENT_INDEX.value and document_id is not None:
                from app.ingestion.indexing import DocumentIndexingService

                result = DocumentIndexingService(
                    session,
                    settings=self.settings,
                    workspace_resolver=scope_resolver,
                    lease_guard=lambda: self._extend_job_lease(job_id, workspace_id),
                ).index_document(document_id)
                return {
                    "document_id": str(result.document_id),
                    "chunk_count": result.chunk_count,
                    "embedding_model": result.embedding_model,
                    "elapsed_ms": result.elapsed_ms,
                }
            if job_type == JobType.EVALUATION.value and evaluation_run_id is not None:
                from app.evaluation.service import EvaluationService

                return EvaluationService(
                    session,
                    settings=self.settings,
                    workspace_resolver=scope_resolver,
                    lease_guard=lambda: self._extend_job_lease(job_id, workspace_id),
                ).run(evaluation_run_id)
        raise ValueError(f"Unsupported background job target: {job_type}")

    def _extend_job_lease(self, job_id: UUID, workspace_id: UUID) -> bool:
        with self.session_factory() as session:
            with session.begin():
                scope = WorkspaceScope(workspace_id=workspace_id)
                return JobRepository(session, scope).renew_lease(
                    job_id,
                    worker_id=self.worker_id,
                    lease_seconds=self.settings.job_lease_seconds,
                )

    def _renew_lease(self, job_id: UUID, workspace_id: UUID, stop_event: Event) -> None:
        interval = max(5.0, self.settings.job_lease_seconds / 3)
        while not stop_event.wait(interval):
            try:
                with self.session_factory() as session:
                    with session.begin():
                        scope = WorkspaceScope(workspace_id=workspace_id)
                        renewed = JobRepository(session, scope).renew_lease(
                            job_id,
                            worker_id=self.worker_id,
                            lease_seconds=self.settings.job_lease_seconds,
                        )
                if not renewed:
                    logger.warning("Worker lease is no longer owned for job %s", job_id)
                    return
            except Exception:
                logger.exception("Could not renew worker lease for job %s", job_id)

    def _complete_job(self, job_id: UUID, workspace_id: UUID, result: dict) -> None:
        with self.session_factory() as session:
            with session.begin():
                scope = WorkspaceScope(workspace_id=workspace_id)
                JobRepository(session, scope).complete(
                    job_id,
                    worker_id=self.worker_id,
                    result=result,
                )

    def _fail_job(self, job_id: UUID, workspace_id: UUID, error: Exception) -> None:
        safe_message = (
            str(error)
            if error.__class__.__module__.startswith("app.")
            else f"{type(error).__name__}; inspect worker logs"
        )
        with self.session_factory() as session:
            with session.begin():
                scope = WorkspaceScope(workspace_id=workspace_id)
                JobRepository(session, scope).fail(
                    job_id,
                    worker_id=self.worker_id,
                    error_message=safe_message,
                    retry_base_seconds=self.settings.job_retry_base_seconds,
                )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    engine = create_database_engine(settings)
    worker = JobWorker(create_session_factory(engine), settings=settings)
    stop_event = Event()

    def request_shutdown(_signum, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)
    try:
        worker.run_forever(stop_event)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
