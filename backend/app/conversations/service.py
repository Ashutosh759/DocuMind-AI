from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
import logging
from time import monotonic
from typing import Callable
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.enums import MessageRole
from app.core.scope import WorkspaceScope
from app.core.workspace import WorkspaceResolver, workspace_resolver_for
from app.db.models import Citation, Conversation, Message
from app.db.repositories.base import EntityNotFoundError, RepositoryError
from app.db.repositories.citations import CitationRepository
from app.db.repositories.conversations import ConversationRepository, MessageRepository
from app.db.repositories.usage import UsageRepository
from app.generation.providers import ConversationTurn
from app.rag.service import RAGResult, RAGService, RAGStreamUpdate, RetrievalMode

logger = logging.getLogger(__name__)


class ConversationNotFoundError(LookupError):
    status_code = 404


class ConversationBusyError(RuntimeError):
    status_code = 409


class ConversationLeaseLostError(RuntimeError):
    status_code = 409


class ConversationServiceError(RuntimeError):
    status_code = 503


@dataclass(frozen=True)
class ChatOutcome:
    conversation: Conversation
    assistant_message: Message
    rag_result: RAGResult


@dataclass(frozen=True)
class ChatEvent:
    event: str
    status: str | None = None
    text: str | None = None
    outcome: ChatOutcome | None = None


RAGServiceFactory = Callable[[Session], RAGService]


class ConversationService:
    def __init__(
        self,
        session: Session,
        *,
        settings: Settings | None = None,
        workspace_resolver: WorkspaceResolver | None = None,
        rag_service_factory: RAGServiceFactory | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.workspace_resolver = workspace_resolver or workspace_resolver_for(self.settings)
        self.rag_service_factory = rag_service_factory or (
            lambda db_session: RAGService(db_session, settings=self.settings)
        )

    def create(
        self,
        *,
        title: str,
        collection_id: UUID | None,
    ) -> Conversation:
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("Conversation title must not be empty")
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                return ConversationRepository(self.session, scope).create(
                    title=normalized_title,
                    collection_id=collection_id,
                )
        except EntityNotFoundError as exc:
            raise ConversationNotFoundError("Collection not found") from exc

    def list(self) -> list[Conversation]:
        scope = self.workspace_resolver.resolve(self.session)
        return ConversationRepository(self.session, scope).list()

    def get(self, conversation_id: UUID) -> Conversation | None:
        scope = self.workspace_resolver.resolve(self.session)
        return ConversationRepository(self.session, scope).get(conversation_id)

    def get_detail(
        self,
        conversation_id: UUID,
    ) -> tuple[Conversation, list[Message], dict[UUID, list[Citation]]]:
        scope = self.workspace_resolver.resolve(self.session)
        conversations = ConversationRepository(self.session, scope)
        conversation = conversations.get(conversation_id)
        if conversation is None:
            raise ConversationNotFoundError("Conversation not found")
        messages = MessageRepository(self.session, scope).list_for_conversation(
            conversation_id
        )
        citations = CitationRepository(self.session, scope)
        return (
            conversation,
            messages,
            {message.id: citations.list_for_message(message.id) for message in messages},
        )

    def get_message_citations(self, message_id: UUID) -> list[Citation]:
        scope = self.workspace_resolver.resolve(self.session)
        if MessageRepository(self.session, scope).get(message_id) is None:
            raise ConversationNotFoundError("Message not found")
        return CitationRepository(self.session, scope).list_for_message(message_id)

    def update(
        self,
        conversation_id: UUID,
        *,
        title: str | None,
        collection_id: UUID | None,
        update_collection: bool,
    ) -> Conversation:
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                conversation = ConversationRepository(self.session, scope).update(
                    conversation_id,
                    title=title.strip() if title is not None else None,
                    collection_id=collection_id,
                    update_collection=update_collection,
                )
                if conversation is None:
                    raise ConversationNotFoundError("Conversation not found")
                return conversation
        except EntityNotFoundError as exc:
            raise ConversationNotFoundError("Collection not found") from exc

    def delete(self, conversation_id: UUID) -> None:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            if not ConversationRepository(self.session, scope).delete(conversation_id):
                raise ConversationNotFoundError("Conversation not found")

    def get_messages(self, conversation_id: UUID) -> list[Message]:
        scope = self.workspace_resolver.resolve(self.session)
        try:
            return MessageRepository(self.session, scope).list_for_conversation(
                conversation_id
            )
        except EntityNotFoundError as exc:
            raise ConversationNotFoundError("Conversation not found") from exc

    def send_message(
        self,
        conversation_id: UUID,
        *,
        question: str,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank: bool | None = None,
        candidate_count: int | None = None,
        top_k: int | None = None,
    ) -> ChatOutcome:
        outcome: ChatOutcome | None = None
        for event in self.stream_message(
            conversation_id,
            question=question,
            document_id=document_id,
            retrieval_mode=retrieval_mode,
            rerank=rerank,
            candidate_count=candidate_count,
            top_k=top_k,
        ):
            if event.outcome is not None:
                outcome = event.outcome
        if outcome is None:
            raise ConversationServiceError("The conversation turn did not complete")
        return outcome

    def stream_message(
        self,
        conversation_id: UUID,
        *,
        question: str,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank: bool | None = None,
        candidate_count: int | None = None,
        top_k: int | None = None,
    ) -> Iterator[ChatEvent]:
        token = uuid4()
        turn_started = False
        try:
            scope, history = self._begin_turn(
                conversation_id,
                question=question,
                token=token,
            )
            turn_started = True
            rag_service = self.rag_service_factory(self.session)
            completed_result: RAGResult | None = None
            last_renewal = monotonic()
            updates = rag_service.stream_answer(
                question,
                collection_id=self._conversation_collection(conversation_id, scope),
                document_id=document_id,
                retrieval_mode=retrieval_mode,
                rerank=rerank,
                candidate_count=candidate_count,
                top_k=top_k,
                history=history,
            )
            try:
                for update in updates:
                    if (
                        update.event == "token"
                        and monotonic() - last_renewal
                        >= self.settings.conversation_turn_lease_seconds / 3
                    ):
                        if not self._renew_turn(
                            conversation_id,
                            scope=scope,
                            token=token,
                        ):
                            raise ConversationLeaseLostError(
                                "Conversation turn expired while the answer was streaming"
                            )
                        last_renewal = monotonic()
                    if update.event == "token":
                        yield ChatEvent(event="token", text=update.text)
                    elif update.event == "status":
                        yield ChatEvent(event="status", status=update.status)
                    elif update.result is not None:
                        completed_result = update.result
            finally:
                close = getattr(updates, "close", None)
                if callable(close):
                    close()
            if completed_result is None:
                raise ConversationServiceError("The answer stream did not complete")
            outcome = self._persist_turn(
                conversation_id,
                scope=scope,
                token=token,
                result=completed_result,
            )
            turn_started = False
            yield ChatEvent(event="complete", outcome=outcome)
        except RepositoryError as exc:
            if isinstance(exc, EntityNotFoundError):
                raise ConversationNotFoundError("Conversation or collection not found") from exc
            raise ConversationServiceError(
                "The conversation could not be saved"
            ) from exc
        finally:
            if turn_started:
                self._release_turn(conversation_id, token=token)

    def _begin_turn(
        self,
        conversation_id: UUID,
        *,
        question: str,
        token: UUID,
    ) -> tuple[WorkspaceScope, tuple[ConversationTurn, ...]]:
        with self.session.begin():
            scope = self.workspace_resolver.resolve(self.session)
            conversations = ConversationRepository(self.session, scope)
            conversation = conversations.get(conversation_id)
            if conversation is None:
                raise ConversationNotFoundError("Conversation not found")
            messages = MessageRepository(self.session, scope)
            prior_messages = messages.recent_for_conversation(
                conversation_id,
                limit=self.settings.conversation_history_max_messages,
            )
            if not conversations.acquire_turn(
                conversation_id,
                token=token,
                lease_seconds=self.settings.conversation_turn_lease_seconds,
            ):
                raise ConversationBusyError(
                    "Another response is already being generated for this conversation"
                )
            messages.create(
                conversation_id=conversation_id,
                role=MessageRole.USER,
                content=question.strip(),
            )
            if conversation.title == "New conversation":
                conversations.update_title(
                    conversation_id,
                    question.strip()[:255] or "New conversation",
                )
            return scope, self._bounded_history(prior_messages)

    def _bounded_history(self, messages: Sequence[Message]) -> tuple[ConversationTurn, ...]:
        remaining = self.settings.conversation_history_max_characters
        history: list[ConversationTurn] = []
        for message in reversed(messages):
            if remaining <= 0:
                break
            if message.role not in {MessageRole.USER.value, MessageRole.ASSISTANT.value}:
                continue
            content = message.content[-remaining:]
            remaining -= len(content)
            history.append(ConversationTurn(role=message.role, content=content))
        history.reverse()
        return tuple(history)

    def _conversation_collection(
        self,
        conversation_id: UUID,
        scope: WorkspaceScope,
    ) -> UUID | None:
        conversation = ConversationRepository(self.session, scope).get(conversation_id)
        if conversation is None:
            raise ConversationNotFoundError("Conversation not found")
        return conversation.collection_id

    def _renew_turn(
        self,
        conversation_id: UUID,
        *,
        scope: WorkspaceScope,
        token: UUID,
    ) -> bool:
        self.session.rollback()
        with self.session.begin():
            return ConversationRepository(self.session, scope).renew_turn(
                conversation_id,
                token=token,
                lease_seconds=self.settings.conversation_turn_lease_seconds,
            )

    def _persist_turn(
        self,
        conversation_id: UUID,
        *,
        scope: WorkspaceScope,
        token: UUID,
        result: RAGResult,
    ) -> ChatOutcome:
        self.session.rollback()
        self.session.expire_all()
        with self.session.begin():
            conversations = ConversationRepository(self.session, scope)
            conversation = conversations.get(conversation_id)
            if conversation is None or conversation.active_turn_token != token:
                raise ConversationLeaseLostError(
                    "Conversation turn expired before the response could be saved"
                )
            assistant = MessageRepository(self.session, scope).create(
                conversation_id=conversation_id,
                role=MessageRole.ASSISTANT,
                content=result.answer,
                input_tokens=(
                    result.provider_usage.input_tokens
                    if result.provider_usage is not None
                    else None
                ),
                output_tokens=(
                    result.provider_usage.output_tokens
                    if result.provider_usage is not None
                    else None
                ),
            )
            for citation in result.citations:
                CitationRepository(self.session, scope).create(
                    message_id=assistant.id,
                    chunk_id=citation.chunk_id,
                    document_id=citation.document_id,
                    quoted_evidence=citation.quoted_evidence,
                )
            if result.provider_usage is not None:
                UsageRepository(self.session, scope).create(
                    model_name=result.provider_usage.model,
                    provider=result.provider_usage.provider,
                    input_tokens=result.provider_usage.input_tokens,
                    output_tokens=result.provider_usage.output_tokens,
                    estimated_cost=None,
                    latency_ms=max(0, int(result.timings_ms.get("llm_generation") or 0)),
                    cache_hit=result.cache_hit,
                    message_id=assistant.id,
                )
            if not conversations.release_turn(conversation_id, token=token):
                raise ConversationLeaseLostError(
                    "Conversation turn expired before the response could be saved"
                )
            return ChatOutcome(
                conversation=conversation,
                assistant_message=assistant,
                rag_result=result,
            )

    def _release_turn(self, conversation_id: UUID, *, token: UUID) -> None:
        self.session.rollback()
        try:
            with self.session.begin():
                scope = self.workspace_resolver.resolve(self.session)
                ConversationRepository(self.session, scope).release_turn(
                    conversation_id,
                    token=token,
                )
        except Exception:
            logger.exception("Could not release conversation turn lease")
