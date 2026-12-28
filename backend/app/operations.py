from datetime import UTC, datetime, timedelta
from decimal import Decimal
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import case, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.scope import WorkspaceScope
from app.core.workspace import (
    DefaultWorkspaceNotProvisionedError,
    LocalWorkspaceResolver,
    workspace_resolver_for,
)
from app.db.models import BackgroundJob, DailyUsageCounter, Document, UsageEvent
from app.db.repositories.documents import DocumentRepository
from app.documents.service import DocumentService

health_router = APIRouter(tags=["health"])
operations_router = APIRouter(tags=["operations"])
maintenance_router = APIRouter(tags=["maintenance"])


@maintenance_router.post("/internal/cleanup/expired")
def cleanup_expired_documents(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
    cleanup_secret: Annotated[str | None, Header(alias="X-Cleanup-Secret")] = None,
) -> dict[str, int]:
    configured = request.app.state.settings.cleanup_secret
    if (
        configured is None
        or cleanup_secret is None
        or not secrets.compare_digest(cleanup_secret, configured.get_secret_value())
    ):
        raise HTTPException(status_code=401, detail="Invalid cleanup credential")
    deleted = DocumentService(session, settings=request.app.state.settings).cleanup_expired(
        limit=limit
    )
    return {"deleted": deleted}


class HealthResponse(BaseModel):
    status: str


class UsageSummaryResponse(BaseModel):
    window_hours: int
    total_requests: int
    input_tokens: int
    output_tokens: int
    estimated_cost: Decimal | None
    average_latency_ms: float | None
    cache_hits: int


class DashboardSummaryResponse(BaseModel):
    usage: UsageSummaryResponse
    document_status_counts: dict[str, int]
    job_status_counts: dict[str, int]


class PublicUsageLimitsResponse(BaseModel):
    active_documents: int
    max_active_documents: int
    max_upload_size_mb: int
    max_pdf_pages: int | None
    questions_used_today: int
    max_questions_per_day: int
    document_lifetime_hours: int


@health_router.get("/health/live", response_model=HealthResponse)
def liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@health_router.get("/health/ready", response_model=HealthResponse)
def readiness(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> HealthResponse | JSONResponse:
    try:
        session.execute(text("SELECT 1")).scalar_one()
        if request.app.state.settings.runtime_mode == "local":
            LocalWorkspaceResolver().resolve(session)
    except DefaultWorkspaceNotProvisionedError as exc:
        return JSONResponse(status_code=503, content={"status": "not_ready", "detail": str(exc)})
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "detail": "Database is unavailable"},
        )
    return HealthResponse(status="ready")


def _usage_summary(
    session: Session,
    *,
    scope: WorkspaceScope,
    window_hours: int,
) -> UsageSummaryResponse:
    since = datetime.now(UTC) - timedelta(hours=window_hours)
    row = session.execute(
        select(
            func.count(UsageEvent.id),
            func.coalesce(func.sum(UsageEvent.input_tokens), 0),
            func.coalesce(func.sum(UsageEvent.output_tokens), 0),
            func.sum(UsageEvent.estimated_cost),
            func.avg(UsageEvent.latency_ms),
            func.coalesce(func.sum(case((UsageEvent.cache_hit.is_(True), 1), else_=0)), 0),
        ).where(
            UsageEvent.workspace_id == scope.workspace_id,
            UsageEvent.created_at >= since,
        )
    ).one()
    return UsageSummaryResponse(
        window_hours=window_hours,
        total_requests=row[0],
        input_tokens=row[1],
        output_tokens=row[2],
        estimated_cost=row[3],
        average_latency_ms=float(row[4]) if row[4] is not None else None,
        cache_hits=row[5],
    )


@operations_router.get("/usage/summary", response_model=UsageSummaryResponse)
def usage_summary(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    window_hours: Annotated[int, Query(ge=1, le=720)] = 24,
) -> UsageSummaryResponse:
    scope = workspace_resolver_for(request.app.state.settings).resolve(session)
    return _usage_summary(session, scope=scope, window_hours=window_hours)


@operations_router.get("/usage/limits", response_model=PublicUsageLimitsResponse)
def public_usage_limits(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> PublicUsageLimitsResponse:
    settings = request.app.state.settings
    scope = workspace_resolver_for(settings).resolve(session)
    day = datetime.now(UTC).date().isoformat()
    counter = session.get(
        DailyUsageCounter, f"workspace:{scope.workspace_id}:questions:{day}"
    )
    return PublicUsageLimitsResponse(
        active_documents=DocumentRepository(session, scope).count_active(),
        max_active_documents=settings.max_active_documents,
        max_upload_size_mb=settings.max_upload_size_mb,
        max_pdf_pages=settings.max_pdf_pages,
        questions_used_today=counter.used_units if counter else 0,
        max_questions_per_day=settings.max_questions_per_workspace_per_day,
        document_lifetime_hours=settings.document_lifetime_hours,
    )


@operations_router.get("/dashboard/summary", response_model=DashboardSummaryResponse)
def dashboard_summary(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    window_hours: Annotated[int, Query(ge=1, le=720)] = 24,
) -> DashboardSummaryResponse:
    scope = workspace_resolver_for(request.app.state.settings).resolve(session)
    documents = session.execute(
        select(Document.processing_status, func.count(Document.id))
        .where(Document.workspace_id == scope.workspace_id)
        .group_by(Document.processing_status)
    ).all()
    jobs = session.execute(
        select(BackgroundJob.status, func.count(BackgroundJob.id))
        .where(BackgroundJob.workspace_id == scope.workspace_id)
        .group_by(BackgroundJob.status)
    ).all()
    return DashboardSummaryResponse(
        usage=_usage_summary(session, scope=scope, window_hours=window_hours),
        document_status_counts={status: count for status, count in documents},
        job_status_counts={status: count for status, count in jobs},
    )
