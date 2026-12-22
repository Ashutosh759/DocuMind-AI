from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

RetrievalModeValue = Literal["vector", "bm25", "hybrid"]


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=10000)
    collection_id: UUID | None = None
    document_id: UUID | None = None
    retrieval_mode: RetrievalModeValue | None = None
    rerank: bool | None = None
    candidate_count: int | None = Field(default=None, ge=1, le=100)
    top_k: int | None = Field(default=None, ge=1, le=50)

    @model_validator(mode="after")
    def top_k_does_not_exceed_candidates(self) -> "QueryRequest":
        if (
            self.top_k is not None
            and self.candidate_count is not None
            and self.top_k > self.candidate_count
        ):
            raise ValueError("top_k must not exceed candidate_count")
        return self


class CitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: str
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int | None
    section_heading: str | None
    quoted_evidence: str


class ProviderUsageResponse(BaseModel):
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


class QueryResponse(BaseModel):
    answer: str
    citations: list[CitationResponse]
    retrieved_sources: list[CitationResponse]
    retrieval_mode: RetrievalModeValue
    insufficient_evidence: bool
    timings_ms: dict[str, float | None]
    provider_usage: ProviderUsageResponse | None
    reranker_fallback: bool
    cache_hit: bool


class IndexResponse(BaseModel):
    document_id: UUID
    status: Literal["ready"]
    chunk_count: int
    embedding_model: str
    elapsed_ms: float
