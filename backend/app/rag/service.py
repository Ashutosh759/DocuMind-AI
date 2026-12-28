from dataclasses import dataclass
import json
import logging
import re
from time import perf_counter
from datetime import UTC, datetime
from collections.abc import Iterator, Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.cache.embeddings import (
    QueryEmbeddingCache,
    create_query_embedding_cache,
    query_embedding_cache_key,
)
from app.observability import tracer_for
from app.core.config import Settings, get_settings
from app.core.scope import WorkspaceScope
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.repositories.chunks import (
    BM25CorpusLimitError,
    ChunkRepository,
    VectorSearchUnavailableError,
)
from app.db.repositories.collections import CollectionRepository
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.usage import DailyUsageRepository, UsageRepository
from app.embeddings.providers import (
    EmbeddingError,
    EmbeddingProvider,
    create_embedding_provider,
    validate_embeddings,
)
from app.generation.context import (
    BuiltContext,
    ContextBuilder,
    ContextSource,
)
from app.generation.providers import (
    SYSTEM_INSTRUCTIONS,
    ConversationTurn,
    GenerationError,
    GenerationOutput,
    GenerationProvider,
    MockGenerationProvider,
    OpenAICompatibleProvider,
    _parse_generation_content,
)
from app.reranking.providers import (
    Reranker,
    RerankerError,
    SentenceTransformerCrossEncoder,
)
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.lexical import BM25Retriever
from app.retrieval.types import RetrievedChunk
from app.retrieval.vector import VectorRetriever

RetrievalMode = Literal["vector", "bm25", "hybrid"]
logger = logging.getLogger(__name__)
_QUESTION_STARTERS = frozenset(
    {
        "are", "can", "could", "did", "do", "does", "explain", "find",
        "give", "how", "is", "list", "please", "show", "summarize", "tell",
        "what", "when", "where", "which", "who", "why", "would",
    }
)


class RAGRequestError(ValueError):
    """Raised when a query or scope filter is invalid."""

    status_code = 422


class RAGScopeNotFoundError(LookupError):
    """Raised when a requested document/collection is outside the workspace."""

    status_code = 404


class RAGServiceError(RuntimeError):
    """Raised when an external RAG component fails."""


@dataclass(frozen=True)
class ValidatedCitation:
    source_id: str
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int | None
    section_heading: str | None
    quoted_evidence: str


@dataclass(frozen=True)
class ProviderUsage:
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class PreparedRAGRequest:
    question: str
    context: BuiltContext
    source_by_id: dict[str, ValidatedCitation]
    workspace_scope: WorkspaceScope
    mode: RetrievalMode
    timings_ms: dict[str, float | None]
    reranker_fallback: bool
    started: float
    cache_hit: bool = False


@dataclass(frozen=True)
class RAGResult:
    answer: str
    citations: tuple[ValidatedCitation, ...]
    retrieved_sources: tuple[ValidatedCitation, ...]
    retrieval_mode: RetrievalMode
    insufficient_evidence: bool
    timings_ms: dict[str, float | None]
    provider_usage: ProviderUsage | None
    reranker_fallback: bool
    cache_hit: bool = False


@dataclass(frozen=True)
class RAGStreamUpdate:
    event: Literal["status", "token", "complete"]
    status: Literal["retrieving", "generating"] | None = None
    text: str | None = None
    result: RAGResult | None = None


class RAGService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        embeddings: EmbeddingProvider | None = None,
        generation_provider: GenerationProvider | None = None,
        reranker: Reranker | None = None,
        workspace_resolver: WorkspaceResolver | None = None,
        lexical_retriever: BM25Retriever | None = None,
        vector_retriever: VectorRetriever | None = None,
        context_builder: ContextBuilder | None = None,
        embedding_cache: QueryEmbeddingCache | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.embeddings = embeddings or create_embedding_provider(self.settings)
        if self.embeddings.dimensions != self.settings.embedding_dimensions:
            raise EmbeddingError(
                "Embedding provider dimensions do not match configured database dimensions"
            )
        self.vector_retriever = vector_retriever or VectorRetriever(self.embeddings)
        self.lexical_retriever = lexical_retriever or BM25Retriever(
            max_chunks=self.settings.bm25_max_chunks
        )
        self.generation_provider = generation_provider or OpenAICompatibleProvider(
            self.settings
        )
        if self.settings.llm_provider == "mock" and generation_provider is None:
            self.generation_provider = MockGenerationProvider()
        self.reranker = reranker or SentenceTransformerCrossEncoder(self.settings)
        self.workspace_resolver = workspace_resolver or workspace_resolver_for(self.settings)
        self.context_builder = context_builder or ContextBuilder(
            context_token_budget=self.settings.context_token_budget,
            output_token_budget=self.settings.generation_max_output_tokens,
        )
        self.embedding_cache = embedding_cache or create_query_embedding_cache(
            self.settings
        )

    def answer(
        self,
        question: str,
        *,
        collection_id: UUID | None = None,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank: bool | None = None,
        candidate_count: int | None = None,
        top_k: int | None = None,
        history: Sequence[ConversationTurn] = (),
        persist_usage: bool = True,
    ) -> RAGResult:
        scope = self.workspace_resolver.resolve(self.session)
        self._reserve_hosted_usage(scope.workspace_id, question, reserve_question=True)
        prepared = self._prepare(
            question,
            collection_id=collection_id,
            document_id=document_id,
            retrieval_mode=retrieval_mode,
            rerank=rerank,
            candidate_count=candidate_count,
            top_k=top_k,
        )
        if not prepared.context.sources or self._has_unmatched_named_entity(
            prepared.question, prepared.context.sources
        ):
            return self._insufficient_result(prepared)

        self.session.rollback()
        generation_started = perf_counter()
        try:
            with tracer_for("documind.rag").start_as_current_span(
                "rag.llm_generation"
            ):
                generated = self.generation_provider.generate(
                    question=prepared.question,
                    context=prepared.context,
                    sources=prepared.context.sources,
                    max_output_tokens=self.settings.generation_max_output_tokens,
                    temperature=self.settings.llm_temperature,
                    history=history,
                )
        except GenerationError as exc:
            raise RAGServiceError("Answer generation is unavailable") from exc
        prepared.timings_ms["llm_generation"] = (
            perf_counter() - generation_started
        ) * 1000
        result = self._finish_generation(prepared, generated)
        if persist_usage and result.provider_usage is not None:
            self._record_usage(prepared, result.provider_usage)
        return result

    def stream_answer(
        self,
        question: str,
        *,
        collection_id: UUID | None = None,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank: bool | None = None,
        candidate_count: int | None = None,
        top_k: int | None = None,
        history: Sequence[ConversationTurn] = (),
    ) -> Iterator[RAGStreamUpdate]:
        scope = self.workspace_resolver.resolve(self.session)
        self._reserve_hosted_usage(scope.workspace_id, question, reserve_question=True)
        yield RAGStreamUpdate(event="status", status="retrieving")
        prepared = self._prepare(
            question,
            collection_id=collection_id,
            document_id=document_id,
            retrieval_mode=retrieval_mode,
            rerank=rerank,
            candidate_count=candidate_count,
            top_k=top_k,
        )
        if not prepared.context.sources or self._has_unmatched_named_entity(
            prepared.question, prepared.context.sources
        ):
            result = self._insufficient_result(prepared)
            yield RAGStreamUpdate(event="complete", result=result)
            return

        self.session.rollback()
        yield RAGStreamUpdate(event="status", status="generating")
        generation_started = perf_counter()
        streamed_text: list[str] = []
        final_output: GenerationOutput | None = None
        try:
            events = self.generation_provider.generate_stream(
                question=prepared.question,
                context=prepared.context,
                sources=prepared.context.sources,
                max_output_tokens=self.settings.generation_max_output_tokens,
                temperature=self.settings.llm_temperature,
                history=history,
            )
            for event in events:
                if event.text:
                    streamed_text.append(event.text)
                    yield RAGStreamUpdate(event="token", text=event.text)
                if event.output is not None:
                    final_output = event.output
        except GenerationError as exc:
            raise RAGServiceError("Answer generation is unavailable") from exc
        prepared.timings_ms["llm_generation"] = (
            perf_counter() - generation_started
        ) * 1000
        if final_output is None:
            final_output = _parse_generation_content("".join(streamed_text))
        result = self._finish_generation(prepared, final_output)
        yield RAGStreamUpdate(event="complete", result=result)

    def retrieve(
        self,
        question: str,
        *,
        collection_id: UUID | None = None,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank: bool | None = None,
        candidate_count: int | None = None,
        top_k: int | None = None,
    ) -> tuple[ValidatedCitation, ...]:
        scope = self.workspace_resolver.resolve(self.session)
        self._reserve_hosted_usage(scope.workspace_id, question, reserve_question=False)
        prepared = self._prepare(
            question,
            collection_id=collection_id,
            document_id=document_id,
            retrieval_mode=retrieval_mode,
            rerank=rerank,
            candidate_count=candidate_count,
            top_k=top_k,
        )
        return tuple(
            prepared.source_by_id[source.source_id]
            for source in prepared.context.sources
            if source.source_id in prepared.source_by_id
        )

    def _reserve_hosted_usage(
        self, workspace_id: UUID, question: str, *, reserve_question: bool
    ) -> None:
        if self.settings.runtime_mode != "hosted_demo":
            return
        day = datetime.now(UTC).date().isoformat()
        self.session.rollback()
        with self.session.begin():
            repository = DailyUsageRepository(self.session)
            if reserve_question:
                repository.reserve(
                    f"workspace:{workspace_id}:questions:{day}",
                    1,
                    self.settings.max_questions_per_workspace_per_day,
                )
            estimated_units = min(
                self.settings.global_daily_inference_budget,
                max(1, len(question.encode("utf-8")) // 3)
                + self.settings.context_token_budget
                + self.settings.generation_max_output_tokens,
            )
            repository.reserve(
                f"global:inference:{day}",
                estimated_units,
                self.settings.global_daily_inference_budget,
            )

    def _prepare(
        self,
        question: str,
        *,
        collection_id: UUID | None,
        document_id: UUID | None,
        retrieval_mode: RetrievalMode | None,
        rerank: bool | None,
        candidate_count: int | None,
        top_k: int | None,
    ) -> PreparedRAGRequest:
        started = perf_counter()
        timings: dict[str, float | None] = {
            "query_embedding": None,
            "vector_retrieval": None,
            "bm25_retrieval": None,
            "fusion": None,
            "reranking": None,
            "context_construction": None,
            "llm_generation": None,
            "citation_validation": None,
        }
        tracer = tracer_for("documind.rag")
        normalized_question = question.strip()
        if not normalized_question:
            raise RAGRequestError("Question must not be empty")
        if len(normalized_question) > self.settings.max_question_characters:
            raise RAGRequestError(
                f"Question must not exceed {self.settings.max_question_characters} characters"
            )
        configured_mode = (
            retrieval_mode
            if retrieval_mode is not None
            else self.settings.retrieval_mode
        )
        if configured_mode == "vector":
            mode: RetrievalMode = "vector"
        elif configured_mode == "bm25":
            mode = "bm25"
        elif configured_mode == "hybrid":
            mode = "hybrid"
        else:
            raise RAGRequestError("Unsupported retrieval mode")
        candidates_limit = (
            self.settings.retrieval_candidate_count
            if candidate_count is None
            else candidate_count
        )
        final_top_k = self.settings.retrieval_top_k if top_k is None else top_k
        if not 1 <= candidates_limit <= 100:
            raise RAGRequestError("Candidate count must be between 1 and 100")
        if not 1 <= final_top_k <= 50:
            raise RAGRequestError("top_k must be between 1 and 50")
        if final_top_k > candidates_limit:
            raise RAGRequestError("top_k must not exceed candidate count")

        scope_started = perf_counter()
        scope = self.workspace_resolver.resolve(self.session)
        if collection_id is not None and CollectionRepository(
            self.session, scope
        ).get(collection_id) is None:
            raise RAGScopeNotFoundError("Collection not found")
        if document_id is not None and DocumentRepository(
            self.session, scope
        ).get(document_id) is None:
            raise RAGScopeNotFoundError("Document not found")
        timings["scope_resolution"] = (perf_counter() - scope_started) * 1000
        repository = ChunkRepository(self.session, scope)

        query_embedding = None
        cache_hit = False
        if mode in {"vector", "hybrid"}:
            try:
                embedding_started = perf_counter()
                cache_key = query_embedding_cache_key(
                    workspace_id=scope.workspace_id,
                    model_name=self.settings.embedding_model,
                    dimensions=self.settings.embedding_dimensions,
                    query=normalized_question,
                )
                cached_vector = self.embedding_cache.get(cache_key)
                if cached_vector is not None:
                    try:
                        query_embedding = validate_embeddings(
                            [cached_vector],
                            expected_dimensions=self.settings.embedding_dimensions,
                        )[0]
                        cache_hit = True
                    except EmbeddingError:
                        logger.warning("Ignoring invalid cached query embedding")
                        self.embedding_cache.delete(cache_key)
                if query_embedding is None:
                    with tracer.start_as_current_span("rag.query_embedding"):
                        query_embedding = self.vector_retriever.embed_query(
                            normalized_question
                        )
                    self.embedding_cache.set(cache_key, query_embedding)
                timings["query_embedding"] = (perf_counter() - embedding_started) * 1000
            except EmbeddingError as exc:
                raise RAGServiceError("Query embedding is unavailable") from exc

        vector_results: list[RetrievedChunk] = []
        if mode in {"vector", "hybrid"}:
            try:
                vector_started = perf_counter()
                with tracer.start_as_current_span("rag.vector_retrieval"):
                    vector_results = self.vector_retriever.retrieve(
                        repository,
                        query_embedding=query_embedding or [],
                        candidate_count=candidates_limit,
                        collection_id=collection_id,
                        document_id=document_id,
                    )
                timings["vector_retrieval"] = (
                    perf_counter() - vector_started
                ) * 1000
            except VectorSearchUnavailableError as exc:
                raise RAGServiceError(str(exc)) from exc

        lexical_results: list[RetrievedChunk] = []
        if mode in {"bm25", "hybrid"}:
            lexical_started = perf_counter()
            try:
                with tracer.start_as_current_span("rag.bm25_retrieval"):
                    lexical_results = self.lexical_retriever.retrieve(
                        repository,
                        query=normalized_question,
                        candidate_count=candidates_limit,
                        collection_id=collection_id,
                        document_id=document_id,
                    )
            except BM25CorpusLimitError as exc:
                raise RAGServiceError(str(exc)) from exc
            timings["bm25_retrieval"] = (perf_counter() - lexical_started) * 1000

        if mode == "hybrid":
            fusion_started = perf_counter()
            with tracer.start_as_current_span("rag.rank_fusion"):
                candidates = reciprocal_rank_fusion(
                    vector_results,
                    lexical_results,
                    constant=self.settings.rrf_constant,
                )
            timings["fusion"] = (perf_counter() - fusion_started) * 1000
        else:
            candidates = vector_results if mode == "vector" else lexical_results

        if self.settings.runtime_mode == "hosted_demo":
            should_rerank = False
        elif rerank is None:
            should_rerank = self.settings.reranker_enabled
        else:
            should_rerank = rerank
        fallback_used = False
        if should_rerank and candidates:
            rerank_started = perf_counter()
            try:
                with tracer.start_as_current_span("rag.reranking"):
                    candidates = self.reranker.rerank(
                        normalized_question,
                        candidates[: self.settings.reranker_candidate_limit],
                        top_k=final_top_k,
                    )
                timings["reranking"] = (perf_counter() - rerank_started) * 1000
            except RerankerError as exc:
                timings["reranking"] = (perf_counter() - rerank_started) * 1000
                if not self.settings.reranker_failure_fallback:
                    raise RAGServiceError("Cross-encoder reranking failed") from exc
                fallback_used = True
                candidates = candidates[:final_top_k]
        else:
            candidates = candidates[:final_top_k]

        context_started = perf_counter()
        with tracer.start_as_current_span("rag.context_construction"):
            context = self.context_builder.build(
                question=normalized_question,
                system_prompt=SYSTEM_INSTRUCTIONS,
                candidates=candidates,
            )
        timings["context_construction"] = (
            perf_counter() - context_started
        ) * 1000
        citation_started = perf_counter()
        with tracer.start_as_current_span("rag.citation_validation"):
            context, source_by_id = self._validate_context(
                context,
                repository,
                collection_id=collection_id,
                document_id=document_id,
            )
        timings["citation_validation"] = (
            perf_counter() - citation_started
        ) * 1000

        return PreparedRAGRequest(
            question=normalized_question,
            context=context,
            source_by_id=source_by_id,
            workspace_scope=scope,
            mode=mode,
            timings_ms=timings,
            reranker_fallback=fallback_used,
            started=started,
            cache_hit=cache_hit,
        )

    def _finish_generation(
        self,
        prepared: PreparedRAGRequest,
        generated: GenerationOutput,
    ) -> RAGResult:
        validation_started = perf_counter()
        citations, safe_answer, insufficient = self._validate_generated_citations(
            generated,
            prepared.source_by_id,
        )
        prepared.timings_ms["citation_validation"] = (
            prepared.timings_ms["citation_validation"] or 0.0
        ) + (
            (perf_counter() - validation_started) * 1000
        )
        retrieved_sources = tuple(
            prepared.source_by_id[source.source_id]
            for source in prepared.context.sources
            if source.source_id in prepared.source_by_id
        )
        usage = ProviderUsage(
            provider=self.generation_provider.provider_name,
            model=self.generation_provider.model_name,
            input_tokens=generated.input_tokens,
            output_tokens=generated.output_tokens,
        )
        return self._result(
            answer=safe_answer,
            citations=tuple(citations),
            sources=retrieved_sources,
            mode=prepared.mode,
            insufficient=insufficient,
            timings=prepared.timings_ms,
            usage=usage,
            fallback=prepared.reranker_fallback,
            started=prepared.started,
            cache_hit=prepared.cache_hit,
        )

    def _has_unmatched_named_entity(
        self,
        question: str,
        sources: Sequence[ContextSource],
    ) -> bool:
        """Abstain when a capitalized name in the question is absent from evidence."""
        if self.settings.runtime_mode == "hosted_demo":
            # Ignore the imperative verb only, retaining any names in its object.
            question = re.sub(
                r"(^|[.!?]\s+)Cite(?=\s+(?:the|your|a|an|sources?|evidence)\b)",
                r"\1cite",
                question,
            )
        names = {
            token.casefold()
            for token in re.findall(r"\b[A-Z][a-z][A-Za-z0-9-]*\b", question)
            if token.casefold() not in _QUESTION_STARTERS
        }
        if not names:
            return False
        evidence = " ".join(
            f"{source.filename} {source.section_heading or ''} {source.content}"
            for source in sources
        ).casefold()
        return any(
            re.search(rf"(?<!\w){re.escape(name)}(?!\w)", evidence) is None
            for name in names
        )

    @staticmethod
    def _insufficient_result(prepared: PreparedRAGRequest) -> RAGResult:
        sources = tuple(
            prepared.source_by_id[source.source_id]
            for source in prepared.context.sources
            if source.source_id in prepared.source_by_id
        )
        return RAGService._result(
            answer="I couldn't find indexed evidence that answers this question.",
            citations=(),
            sources=sources,
            mode=prepared.mode,
            insufficient=True,
            timings=prepared.timings_ms,
            usage=None,
            fallback=prepared.reranker_fallback,
            started=prepared.started,
            cache_hit=prepared.cache_hit,
        )

    def _record_usage(
        self,
        prepared: PreparedRAGRequest,
        usage: ProviderUsage,
    ) -> None:
        self.session.rollback()
        with self.session.begin():
            UsageRepository(self.session, prepared.workspace_scope).create(
                model_name=usage.model,
                provider=usage.provider,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                estimated_cost=None,
                latency_ms=max(
                    0, int(prepared.timings_ms.get("llm_generation") or 0)
                ),
                cache_hit=prepared.cache_hit,
            )

    @staticmethod
    def _validate_context(
        context: BuiltContext,
        repository: ChunkRepository,
        *,
        collection_id: UUID | None,
        document_id: UUID | None,
    ) -> tuple[BuiltContext, dict[str, ValidatedCitation]]:
        rows = repository.context_chunks(
            chunk_ids=[source.chunk_id for source in context.sources],
            collection_id=collection_id,
            document_id=document_id,
        )
        trusted = {
            chunk.id: (chunk, document)
            for chunk, document in rows
        }
        validated_sources: list[ContextSource] = []
        source_map: dict[str, ValidatedCitation] = {}
        for source in context.sources:
            record = trusted.get(source.chunk_id)
            if record is None:
                continue
            chunk, document = record
            if (
                chunk.workspace_id != repository.scope.workspace_id
                or chunk.document_id != document.id
                or document.workspace_id != repository.scope.workspace_id
            ):
                continue
            validated_sources.append(source)
            source_map[source.source_id] = ValidatedCitation(
                source_id=source.source_id,
                chunk_id=chunk.id,
                document_id=document.id,
                filename=document.original_filename,
                page_number=chunk.page_number,
                section_heading=chunk.section_heading,
                quoted_evidence=source.content,
            )
        validated_context = BuiltContext(
            serialized_sources=json.dumps(
                [
                    {
                        "source_id": source.source_id,
                        "document": source.filename,
                        "page_number": source.page_number,
                        "section_heading": source.section_heading,
                        "evidence": source.content,
                    }
                    for source in validated_sources
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            sources=tuple(validated_sources),
            system_prompt=context.system_prompt,
            question=context.question,
        )
        return validated_context, source_map

    @staticmethod
    def _validate_generated_citations(
        generated: GenerationOutput,
        source_by_id: dict[str, ValidatedCitation],
    ) -> tuple[list[ValidatedCitation], str, bool]:
        if not generated.answer.strip():
            return (
                [],
                "I couldn't verify an answer from the supplied document evidence.",
                True,
            )
        inline_ids = set(re.findall(r"\[(S\d+)\]", generated.answer))
        requested = set(generated.citation_ids) | inline_ids
        if not requested:
            return (
                [],
                "I couldn't verify an answer from the supplied document evidence.",
                True,
            )
        if any(source_id not in source_by_id for source_id in requested):
            return (
                [],
                "I couldn't verify an answer from the supplied document evidence.",
                True,
            )
        citations = [
            source_by_id[source_id]
            for source_id in sorted(requested, key=lambda source_id: int(source_id[1:]))
        ]
        return citations, generated.answer.strip(), False

    @staticmethod
    def _result(
        *,
        answer: str,
        citations: tuple[ValidatedCitation, ...],
        sources: tuple[ValidatedCitation, ...],
        mode: RetrievalMode,
        insufficient: bool,
        timings: dict[str, float | None],
        usage: ProviderUsage | None,
        fallback: bool,
        started: float,
        cache_hit: bool = False,
    ) -> RAGResult:
        timings["total_request"] = (perf_counter() - started) * 1000
        return RAGResult(
            answer=answer,
            citations=citations,
            retrieved_sources=sources,
            retrieval_mode=mode,
            insufficient_evidence=insufficient,
            timings_ms=timings,
            provider_usage=usage,
            reranker_fallback=fallback,
            cache_hit=cache_hit,
        )
