from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.embeddings.providers import EmbeddingError
from app.generation.context import ContextBudgetError
from app.ingestion.indexing import (
    IndexingDocumentNotFoundError,
    IndexingError,
    IndexingValidationError,
)
from app.jobs.api import JobResponse, get_job_service
from app.jobs.service import JobService
from app.rag.schemas import (
    CitationResponse,
    QueryRequest,
    QueryResponse,
    ProviderUsageResponse,
)
from app.rag.service import (
    RAGRequestError,
    RAGScopeNotFoundError,
    RAGService,
    RAGServiceError,
)

router = APIRouter(tags=["rag"])


def get_rag_service(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> RAGService:
    settings: Settings = request.app.state.settings
    return RAGService(
        session,
        settings=settings,
        embedding_cache=request.app.state.embedding_cache,
    )


@router.post(
    "/documents/{document_id}/index",
    response_model=JobResponse,
    status_code=202,
)
def index_document(
    document_id: UUID,
    service: Annotated[JobService, Depends(get_job_service)],
) -> JobResponse:
    return JobResponse.model_validate(service.enqueue_document_index(document_id))


@router.post("/query", response_model=QueryResponse)
def query_documents(
    request: QueryRequest,
    service: Annotated[RAGService, Depends(get_rag_service)],
) -> QueryResponse:
    result = service.answer(
        request.question,
        collection_id=request.collection_id,
        document_id=request.document_id,
        retrieval_mode=request.retrieval_mode,
        rerank=request.rerank,
        candidate_count=request.candidate_count,
        top_k=request.top_k,
    )
    return QueryResponse(
        answer=result.answer,
        citations=[
            CitationResponse.model_validate(citation)
            for citation in result.citations
        ],
        retrieved_sources=[
            CitationResponse.model_validate(source)
            for source in result.retrieved_sources
        ],
        retrieval_mode=result.retrieval_mode,
        insufficient_evidence=result.insufficient_evidence,
        timings_ms=result.timings_ms,
        provider_usage=(
            ProviderUsageResponse(
                provider=result.provider_usage.provider,
                model=result.provider_usage.model,
                input_tokens=result.provider_usage.input_tokens,
                output_tokens=result.provider_usage.output_tokens,
            )
            if result.provider_usage is not None
            else None
        ),
        reranker_fallback=result.reranker_fallback,
        cache_hit=result.cache_hit,
    )


def install_rag_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(IndexingDocumentNotFoundError)
    async def indexing_not_found_handler(_request: Request, exc: IndexingDocumentNotFoundError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(IndexingError)
    async def indexing_error_handler(_request: Request, _exc: IndexingError):
        return JSONResponse(
            status_code=503,
            content={"detail": "Document indexing failed; the original is available for retry"},
        )

    @app.exception_handler(IndexingValidationError)
    async def indexing_validation_error_handler(
        _request: Request,
        exc: IndexingValidationError,
    ):
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc)},
        )

    @app.exception_handler(RAGScopeNotFoundError)
    async def rag_scope_not_found_handler(_request: Request, exc: RAGScopeNotFoundError):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(RAGRequestError)
    async def rag_request_error_handler(_request: Request, exc: RAGRequestError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(EmbeddingError)
    async def embedding_error_handler(_request: Request, _exc: EmbeddingError):
        return JSONResponse(
            status_code=503,
            content={"detail": "The requested RAG operation is unavailable"},
        )

    @app.exception_handler(ContextBudgetError)
    async def context_budget_error_handler(_request: Request, exc: ContextBudgetError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(RAGServiceError)
    async def rag_service_error_handler(_request: Request, exc: RAGServiceError):
        return JSONResponse(status_code=503, content={"detail": str(exc)})
