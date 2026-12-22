import csv
import io
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.evaluations import EvaluationRepository
from app.generation.providers import MockGenerationProvider
from app.main import create_app
from app.evaluation.dataset import load_evaluation_dataset
from app.evaluation.metrics import answer_token_f1, retrieval_metrics
from app.evaluation.service import EvaluationService
from app.rag.service import RAGService


def test_evaluation_metrics_are_deterministic_for_relevant_and_missing_sources() -> None:
    assert answer_token_f1(
        "A manager approves leave.",
        "A manager approves annual leave.",
    ) == pytest.approx(8 / 9)
    assert retrieval_metrics(
        "leave-policy.md",
        ["other.md", "leave-policy.md"],
        k=5,
    ) == {
        "hit_rate": 1.0,
        "precision_at_k": 0.2,
        "recall_at_k": 1.0,
        "mrr": 0.5,
        "ndcg_at_k": 0.6309297535714575,
    }
    assert retrieval_metrics(None, [], k=5)["hit_rate"] is None


def test_evaluation_api_queues_run_and_exports_workspace_scoped_results(
    session,
    engine,
) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    run = EvaluationRepository(session, scope).create_run(
        name="Export",
        configuration={"dataset_version": "synthetic-v1"},
    )
    EvaluationRepository(session, scope).create_result(
        evaluation_run_id=run.id,
        question="What date?",
        expected_answer=None,
        actual_answer="Insufficient evidence.",
        retrieved_sources=[],
        hit_rate=None,
        answer_token_f1=None,
        citation_validity=False,
    )
    session.commit()
    app = create_app(
        settings=Settings(_env_file=None),
        session_factory=create_session_factory(engine),
    )

    with TestClient(app) as client:
        dataset = client.get("/api/v1/evaluations/dataset")
        created = client.post(
            "/api/v1/evaluations",
            json={"name": "Repeatable", "dataset_version": "synthetic-v1"},
        )
        listing = client.get("/api/v1/evaluations")
        json_export = client.get(
            f"/api/v1/evaluations/{run.id}/export?format=json"
        )
        csv_export = client.get(
            f"/api/v1/evaluations/{run.id}/export?format=csv"
        )

    assert dataset.status_code == 200
    assert dataset.json()["version"] == "synthetic-v1"
    assert len(dataset.json()["cases"]) == 4
    assert created.status_code == 202
    assert created.json()["status"] == "pending"
    assert created.json()["job_id"]
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 2
    assert json_export.json()["results"][0]["citation_validity"] is False
    csv_rows = list(csv.DictReader(io.StringIO(csv_export.text)))
    assert len(csv_rows) == 1
    assert csv_rows[0]["question"] == "What date?"


def test_evaluation_service_persists_retrieval_and_abstention_metrics(session) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    evidence = {
        "retention-policy.md": "Records are retained for seven years.",
        "leave-policy.md": "A manager approves annual leave.",
        "archive-guide.md": "The cobalt archive is stored in the west wing.",
    }
    for filename, content in evidence.items():
        document = DocumentRepository(session, scope).create(
            filename=f"{uuid4().hex}.md",
            original_filename=filename,
            file_type="text/markdown",
            file_size=len(content),
            storage_path=f"test/{filename}",
        )
        DocumentRepository(session, scope).set_processing_state(
            document.id,
            status=DocumentProcessingStatus.READY,
            stage=DocumentProcessingStage.READY,
        )
        ChunkRepository(session, scope).create(
            document_id=document.id,
            chunk_index=0,
            content=content,
            token_count=len(content.split()),
        )
    run = EvaluationRepository(session, scope).create_run(name="Synthetic smoke")
    session.commit()

    settings = Settings(
        _env_file=None,
        llm_provider="mock",
        retrieval_mode="bm25",
        retrieval_top_k=3,
    )
    service = EvaluationService(
        session,
        settings=settings,
        rag_service=RAGService(
            session,
            settings=settings,
            generation_provider=MockGenerationProvider(),
        ),
    )
    summary = service.run(run.id)
    run_data, rows = service.export(run.id)

    assert run_data["status"] == "completed"
    assert summary["case_count"] == 4
    assert summary["retrieval_hit_rate"] == 1.0
    assert summary["citation_validity_rate"] == 1.0
    assert len(rows) == 4
    unsupported = next(row for row in rows if row["expected_source"] is None)
    assert unsupported["citation_validity"] is True
    assert unsupported["hit_rate"] is None
