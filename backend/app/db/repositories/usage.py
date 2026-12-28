from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import DailyUsageCounter, Message, UsageEvent
from app.db.repositories.base import EntityNotFoundError, RepositoryError, ScopedRepository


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
        if message_id is not None and self.session.scalar(
            select(Message.id).where(
                Message.id == message_id,
                Message.workspace_id == self.scope.workspace_id,
            )
        ) is None:
            raise EntityNotFoundError(f"Message {message_id} was not found in this workspace")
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


class UsageLimitExceeded(RepositoryError):
    """Raised when an atomic public usage budget cannot be reserved."""


class DailyUsageRepository:
    def __init__(self, session) -> None:
        self.session = session

    def reserve(
        self, key: str, units: int, limit: int, *, initial_units: int = 0
    ) -> int:
        if units < 1 or initial_units < 0 or initial_units + units > limit:
            raise UsageLimitExceeded("The daily usage limit has been reached")
        dialect = self.session.get_bind().dialect.name
        if dialect == "postgresql":
            insert = pg_insert(DailyUsageCounter)
        elif dialect == "sqlite":
            insert = sqlite_insert(DailyUsageCounter)
        else:
            raise RepositoryError("Atomic usage limits require PostgreSQL or SQLite")
        statement = insert.values(
            counter_key=key, used_units=initial_units + units
        ).on_conflict_do_update(
            index_elements=[DailyUsageCounter.counter_key],
            set_={"used_units": DailyUsageCounter.used_units + units},
            where=DailyUsageCounter.used_units + units <= limit,
        ).returning(DailyUsageCounter.used_units)
        total = self.session.scalar(statement)
        if total is None or total > limit:
            raise UsageLimitExceeded("The daily usage limit has been reached")
        return total

    def release(self, key: str, units: int) -> None:
        if units < 1:
            return
        statement = (
            update(DailyUsageCounter)
            .where(
                DailyUsageCounter.counter_key == key,
                DailyUsageCounter.used_units >= units,
            )
            .values(used_units=DailyUsageCounter.used_units - units)
        )
        self.session.execute(statement)
