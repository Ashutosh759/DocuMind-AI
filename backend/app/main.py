from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from app.api.query import install_rag_exception_handlers, router as rag_router
from app.api.documents import install_document_exception_handlers, router
from app.api.middleware import (
    RequestCorrelationMiddleware,
    UploadRequestSizeLimitMiddleware,
)
from app.cache.embeddings import create_query_embedding_cache
from app.conversations.api import (
    install_conversation_exception_handlers,
    router as conversations_router,
)
from app.collections.api import (
    install_collection_exception_handlers,
    router as collections_router,
)
from app.jobs.api import install_job_exception_handlers, router as jobs_router
from app.evaluation.api import (
    install_evaluation_exception_handlers,
    router as evaluations_router,
)
from app.auth.dependencies import authenticated_workspace_context
from app.auth.supabase import SupabaseTokenVerifier
from app.core.config import Settings, get_settings
from app.core.workspace import DefaultWorkspaceNotProvisionedError
from app.db.database import create_database_engine, create_session_factory
from app.db.repositories.base import RepositoryError
from app.db.repositories.usage import UsageLimitExceeded
from app.observability import configure_observability, configure_request_logging
from app.operations import health_router, maintenance_router, operations_router


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    configured_settings = settings or get_settings()
    embedding_cache = create_query_embedding_cache(configured_settings)
    engine = None
    if session_factory is None:
        engine = create_database_engine(configured_settings)
        session_factory = create_session_factory(engine)
    observability_runtime = None
    worker_stop: Event | None = None
    worker_thread: Thread | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal worker_stop, worker_thread
        if configured_settings.runtime_mode == "hosted_demo" and configured_settings.job_worker_enabled:
            from app.worker import JobWorker

            worker_stop = Event()
            worker = JobWorker(session_factory, settings=configured_settings)
            worker_thread = Thread(
                target=worker.run_forever,
                args=(worker_stop,),
                name="documind-job-worker",
                daemon=True,
            )
            worker_thread.start()
        try:
            yield
        finally:
            if worker_stop is not None:
                worker_stop.set()
            if worker_thread is not None:
                worker_thread.join(timeout=configured_settings.job_lease_seconds)
            embedding_cache.close()
            try:
                if observability_runtime is not None:
                    observability_runtime.shutdown()
            finally:
                if engine is not None:
                    engine.dispose()

    application = FastAPI(
        title="DocuMind AI API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = configured_settings
    application.state.session_factory = session_factory
    application.state.embedding_cache = embedding_cache
    if configured_settings.runtime_mode == "hosted_demo":
        application.state.token_verifier = SupabaseTokenVerifier(configured_settings)
    observability_runtime = configure_observability(
        application,
        configured_settings,
    )
    application.state.observability = observability_runtime
    configure_request_logging()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(configured_settings.cors_allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Cleanup-Secret"],
        expose_headers=["X-Request-ID"],
        max_age=300,
    )
    application.add_middleware(RequestCorrelationMiddleware)
    application.add_middleware(
        UploadRequestSizeLimitMiddleware,
        upload_path=f"{configured_settings.api_v1_prefix}/documents",
        max_request_bytes=(
            configured_settings.max_upload_size_mb * 1024 * 1024 + 1024 * 1024
        ),
    )
    protected = [Depends(authenticated_workspace_context)]
    application.include_router(
        router,
        prefix=f"{configured_settings.api_v1_prefix}/documents",
        dependencies=protected,
    )
    application.include_router(
        rag_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    application.include_router(
        conversations_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    application.include_router(
        collections_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    application.include_router(
        jobs_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    application.include_router(
        evaluations_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    application.include_router(health_router)
    application.include_router(maintenance_router)
    application.include_router(
        operations_router,
        prefix=configured_settings.api_v1_prefix,
        dependencies=protected,
    )
    install_document_exception_handlers(application)
    install_rag_exception_handlers(application)
    install_conversation_exception_handlers(application)
    install_collection_exception_handlers(application)
    install_job_exception_handlers(application)
    install_evaluation_exception_handlers(application)

    @application.exception_handler(DefaultWorkspaceNotProvisionedError)
    async def workspace_not_provisioned_handler(
        _request: Request,
        exc: DefaultWorkspaceNotProvisionedError,
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @application.exception_handler(RepositoryError)
    async def repository_error_handler(
        _request: Request,
        _exc: RepositoryError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"detail": "The database operation could not be completed"},
        )

    @application.exception_handler(UsageLimitExceeded)
    async def usage_limit_handler(
        _request: Request, exc: UsageLimitExceeded
    ) -> JSONResponse:
        return JSONResponse(status_code=429, content={"detail": str(exc)})

    return application


app = create_app()
