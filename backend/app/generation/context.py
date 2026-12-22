from dataclasses import dataclass
import json
import re
from typing import Sequence
from uuid import UUID

from app.ingestion.chunking import TokenCounter, UnicodeTokenCounter
from app.retrieval.types import RetrievedChunk


@dataclass(frozen=True)
class ContextSource:
    source_id: str
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int | None
    section_heading: str | None
    content: str
    chunk_source_start: int
    chunk_source_end: int
    truncated: bool


@dataclass(frozen=True)
class BuiltContext:
    serialized_sources: str
    sources: tuple[ContextSource, ...]
    system_prompt: str
    question: str


class ContextBuilder:
    def __init__(
        self,
        *,
        context_token_budget: int = 3000,
        output_token_budget: int = 512,
        token_counter: TokenCounter | None = None,
    ) -> None:
        if context_token_budget < 128 or output_token_budget < 1:
            raise ValueError("Context and output token budgets must be positive and bounded")
        self.context_token_budget = context_token_budget
        self.output_token_budget = output_token_budget
        self.token_counter = token_counter or UnicodeTokenCounter()

    def build(
        self,
        *,
        question: str,
        system_prompt: str,
        candidates: Sequence[RetrievedChunk],
    ) -> BuiltContext:
        reserved_tokens = (
            len(self.token_counter.spans(system_prompt))
            + len(self.token_counter.spans(question))
        )
        remaining = self.context_token_budget - reserved_tokens
        if remaining <= 0:
            raise ContextBudgetError("Question and instructions exceed the context budget")

        sources: list[ContextSource] = []
        seen_content: set[str] = set()
        for candidate in candidates:
            normalized = " ".join(candidate.content.split()).casefold()
            if not normalized or normalized in seen_content:
                continue
            source_id = f"S{len(sources) + 1}"
            envelope = self._serialize_source(
                source_id,
                candidate,
                candidate.content,
            )
            envelope_tokens = len(self.token_counter.spans(envelope))
            if envelope_tokens > remaining:
                spans = self.token_counter.spans(candidate.content)
                overhead = envelope_tokens - len(spans)
                available_content_tokens = remaining - overhead
                if available_content_tokens < 1:
                    break
                end = spans[min(available_content_tokens, len(spans)) - 1][1]
                excerpt = candidate.content[:end].rstrip()
            else:
                excerpt = candidate.content
            if not excerpt:
                continue
            serialized = self._serialize_source(source_id, candidate, excerpt)
            serialized_tokens = len(self.token_counter.spans(serialized))
            while serialized_tokens > remaining:
                excerpt_spans = self.token_counter.spans(excerpt)
                if len(excerpt_spans) <= 1:
                    excerpt = ""
                    break
                excerpt = excerpt[: excerpt_spans[-2][1]].rstrip()
                serialized = self._serialize_source(source_id, candidate, excerpt)
                serialized_tokens = len(self.token_counter.spans(serialized))
            if not excerpt:
                break

            stored_offset = candidate.metadata.get("source_start", 0)
            source_start = stored_offset if isinstance(stored_offset, int) else 0
            chunk_start = source_start
            trimmed_start = self._leading_trim(candidate.content, excerpt)
            sources.append(
                ContextSource(
                    source_id=source_id,
                    chunk_id=candidate.chunk_id,
                    document_id=candidate.document_id,
                    filename=candidate.filename,
                    page_number=candidate.page_number,
                    section_heading=candidate.section_heading,
                    content=excerpt,
                    chunk_source_start=source_start + trimmed_start,
                    chunk_source_end=chunk_start + trimmed_start + len(excerpt),
                    truncated=len(excerpt) < len(candidate.content),
                )
            )
            seen_content.add(normalized)
            remaining -= serialized_tokens
            if remaining <= 0:
                break

        return BuiltContext(
            serialized_sources=json.dumps(
                [
                    {
                        "source_id": source.source_id,
                        "document": source.filename,
                        "page_number": source.page_number,
                        "section_heading": source.section_heading,
                        "evidence": source.content,
                    }
                    for source in sources
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            sources=tuple(sources),
            system_prompt=system_prompt,
            question=question,
        )

    @staticmethod
    def _serialize_source(
        source_id: str,
        candidate: RetrievedChunk,
        excerpt: str,
    ) -> str:
        return json.dumps(
            {
                "source_id": source_id,
                "document": candidate.filename,
                "page_number": candidate.page_number,
                "section_heading": candidate.section_heading,
                "evidence": excerpt,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @staticmethod
    def _leading_trim(original: str, excerpt: str) -> int:
        position = original.find(excerpt)
        return max(position, 0)


class ContextBudgetError(ValueError):
    """Raised when the trusted prompt consumes the full context budget."""
