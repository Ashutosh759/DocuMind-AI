import csv
import io
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.core.enums import EvaluationStatus
from app.db.repositories.evaluations import EvaluationRepository
from app.db.repositories.jobs import JobRepository
from app.evaluation.dataset import load_evaluation_dataset
from app.evaluation.service import EvaluationRunError
from app.core.workspace import workspace_resolver_for

router = APIRouter(prefix="/evaluations", tags=["evaluation"])


class EvaluationRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Synthetic evaluation", min_length=1, max_length=160)
    dataset_version: Literal["synthetic-v1"] = "synthetic-v1"

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("name must not be blank")
        return normalized


class EvaluationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    configuration: dict[str, Any]
    started_at: datetime
    completed_at: datetime | None
    status: EvaluationStatus
    job_id: UUID | None = None


class EvaluationRunListResponse(BaseModel):
    items: list[EvaluationRunResponse]


class EvaluationDatasetResponse(BaseModel):
    version: str
    cases: list[dict[str, Any]]


def get_session_factory(request: Request):
    return request.app.state.session_factory


@router.get("/dataset", response_model=EvaluationDatasetResponse)
def get_dataset() -> EvaluationDatasetResponse:
    dataset = load_evaluation_dataset()
    return EvaluationDatasetResponse(**dataset)


@router.post("", response_model=EvaluationRunResponse, status_code=202)
def create_evaluation(
    body: EvaluationRunCreateRequest,
    session: Annotated[Session, Depends(get_session)],
    request: Request,
) -> EvaluationRunResponse:
    settings: Settings = request.app.state.settings
    if settings.runtime_mode == "hosted_demo":
        raise HTTPException(status_code=404, detail="Evaluation runs are unavailable in public demo mode")
    scope = workspace_resolver_for(settings).resolve(session)
    session.rollback()
    with session.begin():
        evaluation = EvaluationRepository(session, scope).create_run(
            name=body.name.strip(),
            configuration={
                "dataset_version": body.dataset_version,
                "requested_top_k": settings.retrieval_top_k,
                "requested_mode": settings.retrieval_mode,
            },
            status=EvaluationStatus.PENDING,
        )
        job = JobRepository(session, scope).enqueue_evaluation(
            evaluation.id,
            max_attempts=settings.job_max_attempts,
        )
    run_payload = EvaluationRunResponse.model_validate(evaluation).model_dump(
        exclude={"job_id"}
    )
    return EvaluationRunResponse(**run_payload, job_id=job.id)


@router.get("", response_model=EvaluationRunListResponse)
def list_evaluations(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> EvaluationRunListResponse:
    scope = workspace_resolver_for(request.app.state.settings).resolve(session)
    runs = EvaluationRepository(session, scope).list_runs()
    return EvaluationRunListResponse(
        items=[EvaluationRunResponse.model_validate(run) for run in runs]
    )


@router.get("/{run_id}", response_model=EvaluationRunResponse)
def get_evaluation(
    run_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> EvaluationRunResponse:
    scope = workspace_resolver_for(request.app.state.settings).resolve(session)
    run = EvaluationRepository(session, scope).get_run(run_id)
    if run is None:
        raise EvaluationRunError("Evaluation run not found")
    return EvaluationRunResponse.model_validate(run)


@router.get("/{run_id}/export")
def export_evaluation(
    run_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    format: Literal["json", "csv"] = "json",
) -> Response:
    from app.evaluation.service import EvaluationService

    run, rows = EvaluationService(session, settings=request.app.state.settings).export(run_id)
    if format == "json":
        return JSONResponse(content={"run": run, "results": rows})
    output = io.StringIO(newline="")
    columns = [
        "question",
        "expected_answer",
        "actual_answer",
        "expected_source",
        "retrieved_sources",
        "hit_rate",
        "precision_at_k",
        "recall_at_k",
        "mrr",
        "ndcg_at_k",
        "answer_token_f1",
        "citation_validity",
        "faithfulness_score",
        "correctness_score",
    ]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="evaluation-{run_id}.csv"'
        },
    )


def install_evaluation_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(EvaluationRunError)
    async def evaluation_not_found_handler(
        _request: Request,
        exc: EvaluationRunError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})
