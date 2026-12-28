from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.enums import DocumentProcessingStage, DocumentProcessingStatus
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.workspaces import WorkspaceRepository
from app.embeddings.providers import EmbeddingError, MockEmbeddings
from app.generation.providers import MockGenerationProvider
from app.rag.service import (
    RAGRequestError,
    RAGScopeNotFoundError,
    RAGService,
    RAGServiceError,
)
from app.reranking.providers import RerankerError
from app.retrieval.lexical import BM25Retriever


def _create_ready_document(session, text: str, *, scope=None):
    scope = scope or WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    document = DocumentRepository(session, scope).create(
        filename=f"{uuid4().hex}.md",
        original_filename="Evidence.md",
        file_type="text/markdown",
        file_size=len(text),
        storage_path=f"{scope.workspace_id}/evidence.md",
    )
    DocumentRepository(session, scope).set_processing_state(
        document.id,
        status=DocumentProcessingStatus.READY,
        stage=DocumentProcessingStage.READY,
    )
    ChunkRepository(session, scope).create(
        document_id=document.id,
        chunk_index=0,
        content=text,
        token_count=len(text.split()),
        metadata={"source_start": 0, "source_end": len(text)},
        embedding=MockEmbeddings().embed_query(text),
    )
    return document


def test_bm25_generates_only_with_scope_validated_citations(session) -> None:
    ensure_default_workspace(session)
    document = _create_ready_document(
        session,
        "The cobalt archive is stored in the west wing.",
    )
    session.commit()
    generation = MockGenerationProvider()
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
        embeddings=MockEmbeddings(),
        generation_provider=generation,
    )

    result = service.answer("Where is the cobalt archive stored?")

    assert result.retrieval_mode == "bm25"
    assert not result.insufficient_evidence
    assert result.citations[0].document_id == document.id
    assert result.citations[0].quoted_evidence
    assert result.provider_usage is not None
    assert result.provider_usage.input_tokens is None
    assert result.timings_ms["bm25_retrieval"] is not None
    assert generation.calls == 1


def test_query_fails_closed_when_model_invents_a_citation(session) -> None:
    ensure_default_workspace(session)
    _create_ready_document(session, "The cobalt archive is in the west wing.")
    session.commit()
    generation = MockGenerationProvider(
        answer='{"answer":"It is east [S99]","citations":["S99"]}'
    )
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
        generation_provider=generation,
    )

    result = service.answer("Where is the cobalt archive?", retrieval_mode="bm25")

    assert result.insufficient_evidence
    assert not result.citations
    assert "couldn't verify" in result.answer


@pytest.mark.parametrize("streaming", [False, True])
def test_unmatched_named_entity_abstains_before_generation(session, streaming) -> None:
    ensure_default_workspace(session)
    _create_ready_document(
        session,
        "Project timelines record the 2024-04-01 start date for the Cedar Ridge monitoring window.",
    )
    session.commit()
    generation = MockGenerationProvider(
        answer='{"answer":"2024-04-01 [S1]","citations":["S1"]}'
    )
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
        generation_provider=generation,
    )

    if streaming:
        updates = list(service.stream_answer("Project Zephyr launch date?"))
        result = updates[-1].result
        assert updates[-1].event == "complete"
    else:
        result = service.answer("Project Zephyr launch date?")

    assert result is not None
    assert result.insufficient_evidence
    assert not result.citations
    assert result.retrieved_sources
    assert generation.calls == 0


def test_query_does_not_call_generation_without_indexed_evidence(session) -> None:
    ensure_default_workspace(session)
    session.commit()
    generation = MockGenerationProvider()
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
        generation_provider=generation,
    )

    result = service.answer("What does the document say?", retrieval_mode="bm25")

    assert result.insufficient_evidence
    assert not result.citations
    assert generation.calls == 0


def test_query_rejects_foreign_workspace_filters(session) -> None:
    ensure_default_workspace(session)
    foreign_workspace = WorkspaceRepository(
        session, WorkspaceScope(workspace_id=uuid4())
    ).create("Foreign")
    foreign_document = _create_ready_document(
        session,
        "Private foreign evidence.",
        scope=WorkspaceScope(workspace_id=foreign_workspace.id),
    )
    session.commit()
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
    )

    with pytest.raises(RAGScopeNotFoundError):
        service.answer("Private evidence?", document_id=foreign_document.id)


def test_collection_filter_is_applied_by_bm25_repository(session) -> None:
    ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
    in_collection = _create_ready_document(session, "Cobalt evidence in the collection.")
    outside_collection = _create_ready_document(session, "Cobalt evidence elsewhere.")
    collection = CollectionRepository(session, scope).create("Scoped")
    CollectionRepository(session, scope).add_document(collection.id, in_collection.id)
    session.commit()
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
    )

    result = service.answer("Cobalt evidence?", collection_id=collection.id)

    assert {source.document_id for source in result.retrieved_sources} == {
        in_collection.id
    }
    assert outside_collection.id not in {
        source.document_id for source in result.retrieved_sources
    }


def test_query_rejects_invalid_candidate_limits(session) -> None:
    ensure_default_workspace(session)
    service = RAGService(
        session,
        settings=Settings(_env_file=None, retrieval_mode="bm25", llm_provider="mock"),
    )

    with pytest.raises(RAGRequestError, match="top_k must not exceed"):
        service.answer("A question", retrieval_mode="bm25", candidate_count=2, top_k=3)


def test_query_service_rejects_provider_dimension_mismatch(session) -> None:
    with pytest.raises(EmbeddingError, match="do not match"):
        RAGService(
            session,
            settings=Settings(_env_file=None, llm_provider="mock"),
            embeddings=MockEmbeddings(8),
        )


def test_bm25_refuses_to_silently_truncate_corpus(session) -> None:
    ensure_default_workspace(session)
    _create_ready_document(session, "Cobalt evidence one.")
    _create_ready_document(session, "Cobalt evidence two.")
    session.commit()
    service = RAGService(
        session,
        settings=Settings(
            _env_file=None,
            retrieval_mode="bm25",
            llm_provider="mock",
            bm25_max_chunks=1,
        ),
        lexical_retriever=BM25Retriever(max_chunks=1),
    )

    with pytest.raises(RAGServiceError, match="BM25 limit"):
        service.answer("Cobalt", retrieval_mode="bm25")


class _FailingReranker:
    def rerank(self, *_args, **_kwargs):
        raise RerankerError("model unavailable")


def test_reranker_failure_uses_configured_retrieval_fallback(session) -> None:
    ensure_default_workspace(session)
    _create_ready_document(session, "Cobalt evidence in the source.")
    session.commit()
    service = RAGService(
        session,
        settings=Settings(
            _env_file=None,
            retrieval_mode="bm25",
            llm_provider="mock",
            reranker_enabled=True,
            reranker_failure_fallback=True,
        ),
        reranker=_FailingReranker(),
    )

    result = service.answer("Cobalt source", retrieval_mode="bm25")

    assert result.reranker_fallback
    assert result.citations


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("project", ["Orchid", "Zephyr"])
def test_hosted_citation_instruction_keeps_project_guard(session, streaming, project):
    from app.core.workspace import FixedWorkspaceResolver
    from tests.test_public_hosted import hosted_settings

    ensure_default_workspace(session)
    document = _create_ready_document(
        session,
        "The Project Orchid team chose Harbor Room 17 for the prototype review "
        "on 14 March 2027. The review starts at 10 AM.",
    )
    session.commit()
    generation = MockGenerationProvider(
        answer='{"answer":"Harbor Room 17, 14 March 2027 at 10 AM [S1]","citations":["S1"]}'
    )
    service = RAGService(
        session,
        settings=hosted_settings(),
        embeddings=MockEmbeddings(),
        generation_provider=generation,
        workspace_resolver=FixedWorkspaceResolver(WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)),
    )
    question = f"Where and when is the Project {project} prototype review? Cite the memo."
    if streaming:
        result = list(service.stream_answer(question, retrieval_mode="bm25"))[-1].result
    else:
        result = service.answer(question, retrieval_mode="bm25")
    assert result is not None and result.retrieved_sources
    if project == "Orchid":
        assert not result.insufficient_evidence
        assert result.citations[0].document_id == document.id
    else:
        assert result.insufficient_evidence and not result.citations
        assert generation.calls == 0
