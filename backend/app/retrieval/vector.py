from dataclasses import replace
from typing import Sequence
from uuid import UUID

from app.db.repositories.chunks import ChunkRepository
from app.embeddings.providers import EmbeddingError, EmbeddingProvider
from app.retrieval.types import RetrievedChunk


class VectorRetriever:
    def __init__(self, embeddings: EmbeddingProvider) -> None:
        self.embeddings = embeddings

    def embed_query(self, query: str) -> list[float]:
        embedding = self.embeddings.embed_query(query)
        if len(embedding) != self.embeddings.dimensions:
            raise EmbeddingError("Query embedding dimension does not match model settings")
        return embedding

    def retrieve(
        self,
        repository: ChunkRepository,
        *,
        query_embedding: Sequence[float],
        candidate_count: int,
        collection_id: UUID | None = None,
        document_id: UUID | None = None,
    ) -> list[RetrievedChunk]:
        rows = repository.semantic_candidates(
            query_embedding=query_embedding,
            collection_id=collection_id,
            document_id=document_id,
            limit=candidate_count,
        )
        return [
            RetrievedChunk.from_entities(
                chunk,
                document,
                vector_rank=rank,
                cosine_distance=distance,
                cosine_similarity=1.0 - distance,
            )
            for rank, (chunk, document, distance) in enumerate(rows, start=1)
        ]
