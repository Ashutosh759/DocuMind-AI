from collections import Counter
import math
import re
from dataclasses import replace
from typing import Protocol
from uuid import UUID

from app.db.repositories.chunks import BM25CorpusLimitError, ChunkRepository
from app.retrieval.types import RetrievedChunk

_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [match.group(0).casefold() for match in _TOKEN_PATTERN.finditer(text)]


class LexicalRetriever(Protocol):
    def retrieve(
        self,
        repository: ChunkRepository,
        *,
        query: str,
        candidate_count: int,
        collection_id: UUID | None,
        document_id: UUID | None,
    ) -> list[RetrievedChunk]: ...


class BM25Retriever:
    """Standard Okapi BM25 over an explicitly bounded workspace-scoped corpus."""

    def __init__(
        self,
        *,
        max_chunks: int = 10000,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        if max_chunks <= 0 or k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("Invalid BM25 corpus or scoring configuration")
        self.max_chunks = max_chunks
        self.k1 = k1
        self.b = b

    def retrieve(
        self,
        repository: ChunkRepository,
        *,
        query: str,
        candidate_count: int,
        collection_id: UUID | None = None,
        document_id: UUID | None = None,
    ) -> list[RetrievedChunk]:
        terms = tokenize(query)
        if not terms:
            return []
        corpus = repository.lexical_corpus(
            collection_id=collection_id,
            document_id=document_id,
            max_chunks=self.max_chunks,
        )
        if not corpus:
            return []

        tokenized_documents = [tokenize(chunk.content) for chunk, _document in corpus]
        document_frequencies: Counter[str] = Counter()
        for tokens in tokenized_documents:
            document_frequencies.update(set(tokens))
        average_length = (
            sum(map(len, tokenized_documents)) / len(tokenized_documents)
            if tokenized_documents
            else 0.0
        )
        query_terms = Counter(terms)
        scored: list[tuple[float, RetrievedChunk]] = []
        for (chunk, document), tokens in zip(corpus, tokenized_documents, strict=True):
            term_frequencies = Counter(tokens)
            score = 0.0
            for term, query_frequency in query_terms.items():
                frequency = term_frequencies[term]
                if frequency == 0:
                    continue
                document_frequency = document_frequencies[term]
                inverse_document_frequency = math.log(
                    1
                    + (len(corpus) - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
                normalization = self.k1 * (
                    1 - self.b + self.b * len(tokens) / max(average_length, 1.0)
                )
                score += (
                    query_frequency
                    * inverse_document_frequency
                    * frequency
                    * (self.k1 + 1)
                    / (frequency + normalization)
                )
            if score > 0:
                scored.append(
                    (
                        score,
                        RetrievedChunk.from_entities(chunk, document, bm25_score=score),
                    )
                )
        scored.sort(key=lambda result: (-result[0], result[1].chunk_id.hex))
        return [
            replace(item, bm25_rank=rank)
            for rank, (_score, item) in enumerate(scored[:candidate_count], start=1)
        ]


__all__ = ["BM25CorpusLimitError", "BM25Retriever", "LexicalRetriever", "tokenize"]
