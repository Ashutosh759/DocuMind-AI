from __future__ import annotations

from datetime import UTC, datetime
from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.enums import EvaluationStatus
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.repositories.evaluations import EvaluationRepository
from app.evaluation.dataset import load_evaluation_dataset
from app.evaluation.metrics import answer_token_f1, retrieval_metrics
from app.rag.service import RAGService


class EvaluationRunError(RuntimeError):
    pass


class EvaluationService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        workspace_resolver: WorkspaceResolver | None = None,
        rag_service: RAGService | None = None,
        lease_guard: Callable[[], bool] | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.workspace_resolver = workspace_resolver or workspace_resolver_for(self.settings)
        self.rag_service = rag_service
        self.lease_guard = lease_guard

    def run(self, run_id: UUID) -> dict[str, Any]:
        dataset = load_evaluation_dataset()
        scope = self.workspace_resolver.resolve(self.session)
        repository = EvaluationRepository(self.session, scope)
        self.session.rollback()
        with self.session.begin():
            run = repository.get_run(run_id)
            if run is None:
                raise EvaluationRunError("Evaluation run not found")
            run.status = EvaluationStatus.RUNNING.value
            run.started_at = datetime.now(UTC)
            run.configuration = {
                **run.configuration,
                "dataset_version": dataset["version"],
                "retrieval_mode": self.settings.retrieval_mode,
                "retrieval_top_k": self.settings.retrieval_top_k,
                "reranker_enabled": self.settings.reranker_enabled,
            }

        service = self.rag_service or RAGService(
            self.session,
            settings=self.settings,
        )
        self.session.rollback()
        with self.session.begin():
            run = repository.get_run(run_id)
            if run is None:
                raise EvaluationRunError("Evaluation run not found")
            run.configuration = {
                **run.configuration,
                "embedding_model": self.settings.embedding_model,
                "embedding_dimensions": self.settings.embedding_dimensions,
                "generation_provider": service.generation_provider.provider_name,
                "generation_model": service.generation_provider.model_name,
                "reranker_model": self.settings.reranker_model,
                "rrf_constant": self.settings.rrf_constant,
                "context_token_budget": self.settings.context_token_budget,
            }
        totals = {
            "case_count": 0,
            "retrieval_hits": 0,
            "retrieval_measured_cases": 0,
            "citation_valid": 0,
            "citation_measured_cases": 0,
            "answer_f1_sum": 0.0,
            "answer_f1_count": 0,
        }
        try:
            for case in dataset["cases"]:
                self._assert_lease()
                result = service.answer(
                    case["question"],
                    retrieval_mode=self.settings.retrieval_mode,
                    top_k=self.settings.retrieval_top_k,
                    persist_usage=False,
                )
                self._assert_lease()
                sources = [citation.filename for citation in result.retrieved_sources]
                metrics = retrieval_metrics(
                    case.get("expected_source"),
                    sources,
                    k=self.settings.retrieval_top_k,
                )
                f1 = answer_token_f1(
                    case.get("expected_answer"),
                    result.answer if not result.insufficient_evidence else None,
                )
                citation_validity = (
                    result.insufficient_evidence
                    if case.get("expected_answer") is None
                    else (
                        not result.insufficient_evidence
                        and bool(result.citations)
                        and all(
                            citation.source_id
                            in {
                                source.source_id
                                for source in result.retrieved_sources
                            }
                            for citation in result.citations
                        )
                    )
                )
                self.session.rollback()
                with self.session.begin():
                    repository.create_result(
                        evaluation_run_id=run_id,
                        question=case["question"],
                        expected_answer=case.get("expected_answer"),
                        actual_answer=result.answer,
                        expected_source=case.get("expected_source"),
                        retrieved_sources=[
                            {
                                "document_id": str(source.document_id),
                                "filename": source.filename,
                                "chunk_id": str(source.chunk_id),
                            }
                            for source in result.retrieved_sources
                        ],
                        hit_rate=metrics["hit_rate"],
                        faithfulness_score=None,
                        correctness_score=None,
                        precision_at_k=metrics["precision_at_k"],
                        recall_at_k=metrics["recall_at_k"],
                        mrr=metrics["mrr"],
                        ndcg_at_k=metrics["ndcg_at_k"],
                        answer_token_f1=f1,
                        citation_validity=citation_validity,
                    )
                totals["case_count"] += 1
                if metrics["hit_rate"] is not None:
                    totals["retrieval_measured_cases"] += 1
                    totals["retrieval_hits"] += int(metrics["hit_rate"] > 0)
                totals["citation_measured_cases"] += 1
                totals["citation_valid"] += int(citation_validity)
                if f1 is not None:
                    totals["answer_f1_count"] += 1
                    totals["answer_f1_sum"] += f1
            self.session.rollback()
            with self.session.begin():
                repository.complete_run(run_id, status=EvaluationStatus.COMPLETED)
        except Exception as exc:
            self.session.rollback()
            try:
                with self.session.begin():
                    repository.complete_run(run_id, status=EvaluationStatus.FAILED)
            except Exception:
                self.session.rollback()
            raise EvaluationRunError("Evaluation run failed") from exc

        return {
            "dataset_version": dataset["version"],
            "case_count": totals["case_count"],
            "retrieval_hit_rate": (
                totals["retrieval_hits"] / totals["retrieval_measured_cases"]
                if totals["retrieval_measured_cases"]
                else None
            ),
            "citation_validity_rate": (
                totals["citation_valid"] / totals["citation_measured_cases"]
                if totals["citation_measured_cases"]
                else None
            ),
            "mean_answer_token_f1": (
                totals["answer_f1_sum"] / totals["answer_f1_count"]
                if totals["answer_f1_count"]
                else None
            ),
        }

    def _assert_lease(self) -> None:
        if self.lease_guard is not None and not self.lease_guard():
            raise EvaluationRunError("Worker no longer owns the evaluation job")

    def export(self, run_id: UUID) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        scope = self.workspace_resolver.resolve(self.session)
        repository = EvaluationRepository(self.session, scope)
        run = repository.get_run(run_id)
        if run is None:
            raise EvaluationRunError("Evaluation run not found")
        results = repository.list_results(run_id)
        return (
            {
                "id": str(run.id),
                "name": run.name,
                "status": run.status,
                "configuration": run.configuration,
                "started_at": run.started_at.isoformat(),
                "completed_at": run.completed_at.isoformat()
                if run.completed_at
                else None,
            },
            [
                {
                    "question": item.question,
                    "expected_answer": item.expected_answer,
                    "actual_answer": item.actual_answer,
                    "expected_source": item.expected_source,
                    "retrieved_sources": item.retrieved_sources,
                    "hit_rate": float(item.hit_rate)
                    if item.hit_rate is not None
                    else None,
                    "precision_at_k": float(item.precision_at_k)
                    if item.precision_at_k is not None
                    else None,
                    "recall_at_k": float(item.recall_at_k)
                    if item.recall_at_k is not None
                    else None,
                    "mrr": float(item.mrr) if item.mrr is not None else None,
                    "ndcg_at_k": float(item.ndcg_at_k)
                    if item.ndcg_at_k is not None
                    else None,
                    "answer_token_f1": float(item.answer_token_f1)
                    if item.answer_token_f1 is not None
                    else None,
                    "citation_validity": item.citation_validity,
                    "faithfulness_score": float(item.faithfulness_score)
                    if item.faithfulness_score is not None
                    else None,
                    "correctness_score": float(item.correctness_score)
                    if item.correctness_score is not None
                    else None,
                }
                for item in results
            ],
        )
