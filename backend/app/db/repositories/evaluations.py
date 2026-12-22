from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.enums import EvaluationStatus
from app.db.models import EvaluationResult, EvaluationRun
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class EvaluationRepository(ScopedRepository):
    def create_run(
        self,
        *,
        name: str,
        configuration: dict[str, Any] | None = None,
        status: EvaluationStatus = EvaluationStatus.PENDING,
    ) -> EvaluationRun:
        run = EvaluationRun(
            workspace_id=self.scope.workspace_id,
            name=name,
            configuration=configuration or {},
            status=status.value,
        )
        self.session.add(run)
        self._flush("create evaluation run")
        return run

    def get_run(self, run_id: UUID) -> EvaluationRun | None:
        return self.session.scalar(
            select(EvaluationRun).where(
                EvaluationRun.id == run_id,
                EvaluationRun.workspace_id == self.scope.workspace_id,
            )
        )

    def list_runs(self) -> list[EvaluationRun]:
        statement = (
            select(EvaluationRun)
            .where(EvaluationRun.workspace_id == self.scope.workspace_id)
            .order_by(EvaluationRun.started_at.desc(), EvaluationRun.id)
        )
        return list(self.session.scalars(statement))

    def complete_run(
        self,
        run_id: UUID,
        *,
        status: EvaluationStatus,
        completed_at: datetime | None = None,
    ) -> EvaluationRun:
        run = self.get_run(run_id)
        if run is None:
            raise EntityNotFoundError(
                f"Evaluation run {run_id} was not found in this workspace"
            )
        run.status = status.value
        run.completed_at = completed_at or datetime.now(UTC)
        self._flush("complete evaluation run")
        return run

    def create_result(
        self,
        *,
        evaluation_run_id: UUID,
        question: str,
        expected_answer: str | None = None,
        actual_answer: str | None = None,
        expected_source: str | None = None,
        retrieved_sources: list[dict[str, Any]] | None = None,
        hit_rate: float | None = None,
        faithfulness_score: float | None = None,
        correctness_score: float | None = None,
        precision_at_k: float | None = None,
        recall_at_k: float | None = None,
        mrr: float | None = None,
        ndcg_at_k: float | None = None,
        answer_token_f1: float | None = None,
        citation_validity: bool | None = None,
    ) -> EvaluationResult:
        if self.get_run(evaluation_run_id) is None:
            raise EntityNotFoundError(
                f"Evaluation run {evaluation_run_id} was not found in this workspace"
            )
        result = EvaluationResult(
            workspace_id=self.scope.workspace_id,
            evaluation_run_id=evaluation_run_id,
            question=question,
            expected_answer=expected_answer,
            actual_answer=actual_answer,
            expected_source=expected_source,
            retrieved_sources=retrieved_sources or [],
            hit_rate=hit_rate,
            faithfulness_score=faithfulness_score,
            correctness_score=correctness_score,
            precision_at_k=precision_at_k,
            recall_at_k=recall_at_k,
            mrr=mrr,
            ndcg_at_k=ndcg_at_k,
            answer_token_f1=answer_token_f1,
            citation_validity=citation_validity,
        )
        self.session.add(result)
        self._flush("create evaluation result")
        return result

    def list_results(self, evaluation_run_id: UUID) -> list[EvaluationResult]:
        if self.get_run(evaluation_run_id) is None:
            raise EntityNotFoundError(
                f"Evaluation run {evaluation_run_id} was not found in this workspace"
            )
        statement = (
            select(EvaluationResult)
            .where(
                EvaluationResult.workspace_id == self.scope.workspace_id,
                EvaluationResult.evaluation_run_id == evaluation_run_id,
            )
            .order_by(EvaluationResult.created_at, EvaluationResult.id)
        )
        return list(self.session.scalars(statement))
