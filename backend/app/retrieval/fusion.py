from dataclasses import replace
from uuid import UUID

from app.retrieval.types import RetrievedChunk


def reciprocal_rank_fusion(
    vector_results: list[RetrievedChunk],
    lexical_results: list[RetrievedChunk],
    *,
    constant: int = 60,
) -> list[RetrievedChunk]:
    if constant <= 0:
        raise ValueError("RRF constant must be positive")
    merged: dict[UUID, RetrievedChunk] = {}
    scores: dict[UUID, float] = {}
    for result in vector_results:
        merged[result.chunk_id] = result
        scores[result.chunk_id] = scores.get(result.chunk_id, 0.0) + 1.0 / (
            constant + (result.vector_rank or 0)
        )
    for result in lexical_results:
        if result.chunk_id in merged:
            merged[result.chunk_id] = replace(
                merged[result.chunk_id],
                bm25_rank=result.bm25_rank,
                bm25_score=result.bm25_score,
            )
        else:
            merged[result.chunk_id] = result
        scores[result.chunk_id] = scores.get(result.chunk_id, 0.0) + 1.0 / (
            constant + (result.bm25_rank or 0)
        )
    ordered = sorted(
        merged.values(),
        key=lambda result: (-scores[result.chunk_id], result.chunk_id.hex),
    )
    return [
        replace(result, rrf_score=scores[result.chunk_id])
        for result in ordered
    ]
