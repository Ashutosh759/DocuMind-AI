from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.scope import WorkspaceScope


class RepositoryError(RuntimeError):
    """Base repository error."""


class EntityNotFoundError(RepositoryError):
    """Raised when an entity is absent from the current workspace."""


class RepositoryIntegrityError(RepositoryError):
    """Raised when a database constraint rejects a repository operation."""


class ScopedRepository:
    def __init__(self, session: Session, scope: WorkspaceScope) -> None:
        self.session = session
        self.scope = scope

    def _flush(self, action: str) -> None:
        try:
            self.session.flush()
        except IntegrityError as exc:
            raise RepositoryIntegrityError(
                f"Database constraints rejected repository operation: {action}"
            ) from exc
