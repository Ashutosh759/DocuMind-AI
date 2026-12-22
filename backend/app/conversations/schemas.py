from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.enums import MessageRole
from app.rag.schemas import CitationResponse, ProviderUsageResponse, RetrievalModeValue


class ConversationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="New conversation", min_length=1, max_length=255)
    collection_id: UUID | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title must not be blank")
        return normalized


class ConversationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    collection_id: UUID | None = None

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("title must not be blank")
        return normalized

    @model_validator(mode="after")
    def require_update_fields(self) -> "ConversationUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class ConversationSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    collection_id: UUID | None
    title: str
    created_at: datetime
    updated_at: datetime


class PersistedCitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chunk_id: UUID
    document_id: UUID
    quoted_evidence: str
    created_at: datetime


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: MessageRole
    content: str
    input_tokens: int | None
    output_tokens: int | None
    created_at: datetime
    citations: list[PersistedCitationResponse] = Field(default_factory=list)


class ConversationDetailResponse(ConversationSummaryResponse):
    messages: list[MessageResponse]


class ConversationListResponse(BaseModel):
    items: list[ConversationSummaryResponse]


class MessageListResponse(BaseModel):
    items: list[MessageResponse]


class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    document_id: UUID | None = None
    retrieval_mode: RetrievalModeValue | None = None
    rerank: bool | None = None
    candidate_count: int | None = Field(default=None, ge=1, le=100)
    top_k: int | None = Field(default=None, ge=1, le=50)

    @model_validator(mode="after")
    def top_k_does_not_exceed_candidates(self) -> "ChatMessageRequest":
        if (
            self.top_k is not None
            and self.candidate_count is not None
            and self.top_k > self.candidate_count
        ):
            raise ValueError("top_k must not exceed candidate_count")
        return self


class ChatMessageResponse(BaseModel):
    assistant_message: MessageResponse
    answer: str
    citations: list[CitationResponse]
    retrieved_sources: list[CitationResponse]
    retrieval_mode: RetrievalModeValue
    insufficient_evidence: bool
    timings_ms: dict[str, float | None]
    provider_usage: ProviderUsageResponse | None
    reranker_fallback: bool
    cache_hit: bool


class ChatStreamStatus(BaseModel):
    event: Literal["status"]
    status: Literal["retrieving", "generating"]

