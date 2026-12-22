from collections.abc import Iterator, Sequence
import json
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_session
from app.core.config import Settings
from app.core.enums import MessageRole
from app.db.models import Citation, Message
from app.conversations.schemas import (
    ChatMessageRequest,
    ChatMessageResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummaryResponse,
    ConversationUpdateRequest,
    MessageListResponse,
    MessageResponse,
    PersistedCitationResponse,
)
from app.conversations.service import (
    ChatOutcome,
    ConversationBusyError,
    ConversationLeaseLostError,
    ConversationNotFoundError,
    ConversationService,
    ConversationServiceError,
)
from app.rag.service import RAGService
from app.rag.schemas import CitationResponse, ProviderUsageResponse
from app.rag.service import (
    RAGRequestError,
    RAGScopeNotFoundError,
    RAGServiceError,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/conversations", tags=["conversations"])


def get_conversation_service(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> ConversationService:
    settings: Settings = request.app.state.settings
    return ConversationService(
        session,
        settings=settings,
        rag_service_factory=lambda db_session: RAGService(
            db_session,
            settings=settings,
            embedding_cache=request.app.state.embedding_cache,
        ),
    )


@router.post("", response_model=ConversationSummaryResponse, status_code=201)
def create_conversation(
    body: ConversationCreateRequest,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ConversationSummaryResponse:
    conversation = service.create(
        title=body.title,
        collection_id=body.collection_id,
    )
    return ConversationSummaryResponse.model_validate(conversation)


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ConversationListResponse:
    return ConversationListResponse(
        items=[
            ConversationSummaryResponse.model_validate(item)
            for item in service.list()
        ]
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: UUID,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ConversationDetailResponse:
    conversation, messages, citations = service.get_detail(conversation_id)
    return ConversationDetailResponse(
        **ConversationSummaryResponse.model_validate(conversation).model_dump(),
        messages=[
            _message_response(message, citations.get(message.id, []))
            for message in messages
        ],
    )


@router.patch("/{conversation_id}", response_model=ConversationSummaryResponse)
def update_conversation(
    conversation_id: UUID,
    body: ConversationUpdateRequest,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ConversationSummaryResponse:
    conversation = service.update(
        conversation_id,
        title=body.title,
        collection_id=body.collection_id,
        update_collection="collection_id" in body.model_fields_set,
    )
    return ConversationSummaryResponse.model_validate(conversation)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: UUID,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> Response:
    service.delete(conversation_id)
    return Response(status_code=204)


@router.get("/{conversation_id}/messages", response_model=MessageListResponse)
def list_messages(
    conversation_id: UUID,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> MessageListResponse:
    _, messages, citations = service.get_detail(conversation_id)
    return MessageListResponse(
        items=[
            _message_response(message, citations.get(message.id, []))
            for message in messages
        ]
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=ChatMessageResponse,
    status_code=201,
)
def send_message(
    conversation_id: UUID,
    body: ChatMessageRequest,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ChatMessageResponse:
    outcome = service.send_message(
        conversation_id,
        question=body.question,
        document_id=body.document_id,
        retrieval_mode=body.retrieval_mode,
        rerank=body.rerank,
        candidate_count=body.candidate_count,
        top_k=body.top_k,
    )
    citations = service.get_message_citations(outcome.assistant_message.id)
    return _chat_response(outcome, citations)


@router.post("/{conversation_id}/messages/stream")
def stream_message(
    conversation_id: UUID,
    body: ChatMessageRequest,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> StreamingResponse:
    def events() -> Iterator[str]:
        try:
            for event in service.stream_message(
                conversation_id,
                question=body.question,
                document_id=body.document_id,
                retrieval_mode=body.retrieval_mode,
                rerank=body.rerank,
                candidate_count=body.candidate_count,
                top_k=body.top_k,
            ):
                if event.outcome is not None:
                    citations = service.get_message_citations(
                        event.outcome.assistant_message.id
                    )
                    payload = _chat_response(event.outcome, citations).model_dump(
                        mode="json"
                    )
                elif event.event == "token":
                    payload = {"text": event.text}
                else:
                    payload = {"status": event.status}
                yield _encode_sse(event.event, payload)
        except (
            ConversationNotFoundError,
            ConversationBusyError,
            RAGRequestError,
            RAGScopeNotFoundError,
        ) as exc:
            yield _encode_sse(
                "error",
                {
                    "detail": str(exc),
                    "status_code": getattr(exc, "status_code", 422),
                },
            )
        except (
            ConversationServiceError,
            ConversationLeaseLostError,
            RAGServiceError,
        ) as exc:
            yield _encode_sse(
                "error",
                {"detail": str(exc), "status_code": getattr(exc, "status_code", 503)},
            )
        except Exception:
            logger.exception("Conversation stream failed")
            yield _encode_sse(
                "error",
                {"detail": "The answer stream failed", "status_code": 500},
            )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def _message_response(
    message: Message,
    citations: Sequence[Citation],
) -> MessageResponse:
    return MessageResponse(
        id=message.id,
        conversation_id=message.conversation_id,
        role=MessageRole(message.role),
        content=message.content,
        input_tokens=message.input_tokens,
        output_tokens=message.output_tokens,
        created_at=message.created_at,
        citations=[
            PersistedCitationResponse.model_validate(citation)
            for citation in citations
        ],
    )


def _chat_response(outcome: ChatOutcome, citations) -> ChatMessageResponse:
    result = outcome.rag_result
    usage = result.provider_usage
    return ChatMessageResponse(
        assistant_message=_message_response(outcome.assistant_message, citations),
        answer=result.answer,
        citations=[CitationResponse.model_validate(item) for item in result.citations],
        retrieved_sources=[
            CitationResponse.model_validate(item)
            for item in result.retrieved_sources
        ],
        retrieval_mode=result.retrieval_mode,
        insufficient_evidence=result.insufficient_evidence,
        timings_ms=result.timings_ms,
        provider_usage=(
            ProviderUsageResponse(
                provider=usage.provider,
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
            if usage is not None
            else None
        ),
        reranker_fallback=result.reranker_fallback,
        cache_hit=result.cache_hit,
    )


def _encode_sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def install_conversation_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ConversationNotFoundError)
    async def conversation_not_found_handler(
        _request: Request,
        exc: ConversationNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ConversationBusyError)
    async def conversation_busy_handler(
        _request: Request,
        exc: ConversationBusyError,
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ConversationLeaseLostError)
    async def conversation_lease_handler(
        _request: Request,
        exc: ConversationLeaseLostError,
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ConversationServiceError)
    async def conversation_error_handler(
        _request: Request,
        exc: ConversationServiceError,
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})
