from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.core.enums import JobStatus, JobType
from app.db.models import BackgroundJob
from app.db.repositories.jobs import JobConflictError
from app.jobs.service import JobNotFoundError, JobService

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_type: JobType
    status: JobStatus
    document_id: UUID | None
    evaluation_run_id: UUID | None
    payload: dict[str, Any]
    result: dict[str, Any] | None
    attempt_count: int
    max_attempts: int
    lease_expires_at: datetime | None
    next_run_at: datetime
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class JobListResponse(BaseModel):
    items: list[JobResponse]
    limit: int
    offset: int


def get_job_service(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> JobService:
    settings: Settings = request.app.state.settings
    return JobService(session, settings=settings)


@router.get("", response_model=JobListResponse)
def list_jobs(
    service: Annotated[JobService, Depends(get_job_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListResponse:
    return JobListResponse(
        items=[JobResponse.model_validate(job) for job in service.list(limit=limit, offset=offset)],
        limit=limit,
        offset=offset,
    )


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: UUID,
    service: Annotated[JobService, Depends(get_job_service)],
) -> JobResponse:
    return JobResponse.model_validate(service.get(job_id))


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job(
    job_id: UUID,
    service: Annotated[JobService, Depends(get_job_service)],
) -> JobResponse:
    return JobResponse.model_validate(service.cancel(job_id))


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=202)
def retry_job(
    job_id: UUID,
    service: Annotated[JobService, Depends(get_job_service)],
) -> JobResponse:
    return JobResponse.model_validate(service.retry(job_id))


def install_job_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(JobNotFoundError)
    async def job_not_found_handler(
        _request: Request,
        exc: JobNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(JobConflictError)
    async def job_conflict_handler(
        _request: Request,
        exc: JobConflictError,
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})
