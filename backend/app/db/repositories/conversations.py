from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select, update

from app.core.enums import MessageRole
from app.db.models import Citation, Collection, Conversation, Message
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class ConversationRepository(ScopedRepository):
    def create(
        self,
        *,
        title: str = "New conversation",
        collection_id: UUID | None = None,
    ) -> Conversation:
        if collection_id is not None:
            collection_exists = self.session.scalar(
                select(Collection.id).where(
                    Collection.id == collection_id,
                    Collection.workspace_id == self.scope.workspace_id,
                )
            )
            if collection_exists is None:
                raise EntityNotFoundError(
                    f"Collection {collection_id} was not found in this workspace"
                )

        conversation = Conversation(
            workspace_id=self.scope.workspace_id,
            collection_id=collection_id,
            title=title,
        )
        self.session.add(conversation)
        self._flush("create conversation")
        return conversation

    def get(self, conversation_id: UUID) -> Conversation | None:
        return self.session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
            )
        )

    def list(self) -> list[Conversation]:
        statement = (
            select(Conversation)
            .where(Conversation.workspace_id == self.scope.workspace_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id)
        )
        return list(self.session.scalars(statement))

    def update_title(self, conversation_id: UUID, title: str) -> Conversation:
        conversation = self.get(conversation_id)
        if conversation is None:
            raise EntityNotFoundError(
                f"Conversation {conversation_id} was not found in this workspace"
            )
        conversation.title = title
        self._flush("update conversation title")
        return conversation

    def update(
        self,
        conversation_id: UUID,
        *,
        title: str | None = None,
        collection_id: UUID | None = None,
        update_collection: bool = False,
    ) -> Conversation | None:
        conversation = self.get(conversation_id)
        if conversation is None:
            return None
        if title is not None:
            conversation.title = title
        if update_collection:
            if collection_id is not None:
                collection_exists = self.session.scalar(
                    select(Collection.id).where(
                        Collection.id == collection_id,
                        Collection.workspace_id == self.scope.workspace_id,
                    )
                )
                if collection_exists is None:
                    raise EntityNotFoundError(
                        f"Collection {collection_id} was not found in this workspace"
                    )
            conversation.collection_id = collection_id
        self._flush("update conversation")
        return conversation

    def delete(self, conversation_id: UUID) -> bool:
        conversation = self.get(conversation_id)
        if conversation is None:
            return False
        self.session.delete(conversation)
        self._flush("delete conversation")
        return True

    def acquire_turn(
        self,
        conversation_id: UUID,
        *,
        token: UUID,
        lease_seconds: int,
    ) -> bool:
        now = datetime.now(UTC)
        statement = (
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
                or_(
                    Conversation.active_turn_token.is_(None),
                    Conversation.active_turn_expires_at <= now,
                ),
            )
            .values(
                active_turn_token=token,
                active_turn_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
            .returning(Conversation.id)
        )
        return self.session.scalar(statement) is not None

    def release_turn(self, conversation_id: UUID, *, token: UUID) -> bool:
        now = datetime.now(UTC)
        statement = (
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
                Conversation.active_turn_token == token,
            )
            .values(
                active_turn_token=None,
                active_turn_expires_at=None,
                updated_at=now,
            )
            .returning(Conversation.id)
        )
        return self.session.scalar(statement) is not None

    def renew_turn(
        self,
        conversation_id: UUID,
        *,
        token: UUID,
        lease_seconds: int,
    ) -> bool:
        now = datetime.now(UTC)
        statement = (
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
                Conversation.active_turn_token == token,
            )
            .values(
                active_turn_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
            .returning(Conversation.id)
        )
        return self.session.scalar(statement) is not None


class MessageRepository(ScopedRepository):
    def get(self, message_id: UUID) -> Message | None:
        return self.session.scalar(
            select(Message).where(
                Message.id == message_id,
                Message.workspace_id == self.scope.workspace_id,
            )
        )

    def create(
        self,
        *,
        conversation_id: UUID,
        role: MessageRole,
        content: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> Message:
        conversation_exists = self.session.scalar(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
            )
        )
        if conversation_exists is None:
            raise EntityNotFoundError(
                f"Conversation {conversation_id} was not found in this workspace"
            )
        sequence = self.session.scalar(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
            )
            .values(
                message_sequence=Conversation.message_sequence + 1,
                updated_at=func.now(),
            )
            .returning(Conversation.message_sequence)
        )
        if sequence is None:
            raise EntityNotFoundError(
                f"Conversation {conversation_id} was not found in this workspace"
            )
        message = Message(
            workspace_id=self.scope.workspace_id,
            conversation_id=conversation_id,
            sequence_number=sequence,
            role=role.value,
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        self.session.add(message)
        self._flush("create message")
        return message

    def list_for_conversation(self, conversation_id: UUID) -> list[Message]:
        conversation_exists = self.session.scalar(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
            )
        )
        if conversation_exists is None:
            raise EntityNotFoundError(
                f"Conversation {conversation_id} was not found in this workspace"
            )
        statement = (
            select(Message)
            .where(
                Message.workspace_id == self.scope.workspace_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.sequence_number)
        )
        return list(self.session.scalars(statement))

    def recent_for_conversation(
        self,
        conversation_id: UUID,
        *,
        limit: int,
    ) -> list[Message]:
        conversation_exists = self.session.scalar(
            select(Conversation.id).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == self.scope.workspace_id,
            )
        )
        if conversation_exists is None:
            raise EntityNotFoundError(
                f"Conversation {conversation_id} was not found in this workspace"
            )
        statement = (
            select(Message)
            .where(
                Message.workspace_id == self.scope.workspace_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.sequence_number.desc())
            .limit(limit)
        )
        return list(reversed(self.session.scalars(statement).all()))
