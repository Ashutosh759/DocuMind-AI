from contextvars import ContextVar, Token
from uuid import UUID

_authenticated_user: ContextVar[UUID | None] = ContextVar(
    "documind_authenticated_user",
    default=None,
)


def authenticated_user_id() -> UUID | None:
    return _authenticated_user.get()


def bind_authenticated_user(user_id: UUID) -> Token[UUID | None]:
    return _authenticated_user.set(user_id)


def reset_authenticated_user(token: Token[UUID | None]) -> None:
    _authenticated_user.reset(token)
