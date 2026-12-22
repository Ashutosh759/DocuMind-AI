from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app.db.models import Message, UsageEvent
from app.db.repositories.base import EntityNotFoundError, ScopedRepository


class UsageRepository(ScopedRepository):
    def create(
        self,
        *,
        model_name: str,
        provider: str,
        input_tokens: int | None,
        output_tokens: int | None,
        estimated_cost: Decimal | None,
        latency_ms: int,
        cache_hit: bool,
        message_id: UUID | None = None,
    ) -> UsageEvent:
        if message_id is not None:
            message_exists = self.session.scalar(
                select(Message.id).where(
                    Message.id == message_id,
                    Message.workspace_id == self.scope.workspace_id,
                )
            )
            if message_exists is None:
                raise EntityNotFoundError(
                    f"Message {message_id} was not found in this workspace"
                )

        event = UsageEvent(
            workspace_id=self.scope.workspace_id,
            message_id=message_id,
            model_name=model_name,
            provider=provider,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost=estimated_cost,
            latency_ms=latency_ms,
            cache_hit=cache_hit,
        )
        self.session.add(event)
        self._flush("create usage event")
        return event

    def list(self, *, limit: int = 100) -> list[UsageEvent]:
        statement = (
            select(UsageEvent)
            .where(UsageEvent.workspace_id == self.scope.workspace_id)
            .order_by(UsageEvent.created_at.desc(), UsageEvent.id)
            .limit(limit)
        )
        return list(self.session.scalars(statement))
