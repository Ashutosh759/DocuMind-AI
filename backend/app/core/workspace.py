from typing import Protocol
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.auth_context import authenticated_user_id
from app.core.config import Settings
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.models import Workspace
from app.db.repositories.base import RepositoryError
from app.db.repositories.workspaces import WorkspaceRepository


class DefaultWorkspaceNotProvisionedError(RepositoryError):
    """Raised when the local workspace has not been provisioned."""


class LocalWorkspaceResolver:
    """Resolve the single local workspace without accepting client identifiers."""

    def resolve(self, session: Session) -> WorkspaceScope:
        scope = WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
        if WorkspaceRepository(session, scope).get() is None:
            raise DefaultWorkspaceNotProvisionedError(
                "The local workspace is not provisioned; run "
                "`python -m app.db.provision` after applying migrations"
            )
        return scope

    def get_workspace(self, session: Session) -> Workspace:
        scope = self.resolve(session)
        workspace = WorkspaceRepository(session, scope).get()
        if workspace is None:
            raise DefaultWorkspaceNotProvisionedError(
                "The local workspace was removed during resolution"
            )
        return workspace


class WorkspaceResolver(Protocol):
    def resolve(self, session: Session) -> WorkspaceScope: ...

    def get_workspace(self, session: Session) -> Workspace: ...


class AuthenticatedWorkspaceResolver:
    """Derive and provision one workspace from a verified request identity."""

    def resolve(self, session: Session) -> WorkspaceScope:
        user_id = authenticated_user_id()
        if user_id is None:
            raise WorkspaceAuthenticationError("An authenticated user is required")
        scope = WorkspaceScope(workspace_id=user_id)
        dialect = session.get_bind().dialect.name
        values = {"id": user_id, "name": "Public demo workspace"}
        if dialect == "postgresql":
            statement = postgresql_insert(Workspace).values(**values)
        elif dialect == "sqlite":
            statement = sqlite_insert(Workspace).values(**values)
        else:
            statement = None
        if statement is not None:
            session.execute(statement.on_conflict_do_nothing(index_elements=[Workspace.id]))
        elif WorkspaceRepository(session, scope).get() is None:
            WorkspaceRepository(session, scope).create("Public demo workspace")
        if WorkspaceRepository(session, scope).get() is None:
            raise RepositoryError("The authenticated workspace could not be provisioned")
        return scope

    def get_workspace(self, session: Session) -> Workspace:
        scope = self.resolve(session)
        workspace = WorkspaceRepository(session, scope).get()
        if workspace is None:
            raise RepositoryError("The authenticated workspace disappeared")
        return workspace


class FixedWorkspaceResolver:
    """Resolve a trusted workspace captured from a claimed background job."""

    def __init__(self, scope: WorkspaceScope) -> None:
        self.scope = scope

    def resolve(self, session: Session) -> WorkspaceScope:
        if WorkspaceRepository(session, self.scope).get() is None:
            raise RepositoryError("The background job workspace no longer exists")
        return self.scope

    def get_workspace(self, session: Session) -> Workspace:
        scope = self.resolve(session)
        workspace = WorkspaceRepository(session, scope).get()
        if workspace is None:
            raise RepositoryError("The background job workspace no longer exists")
        return workspace


class WorkspaceAuthenticationError(RepositoryError):
    """Raised when hosted workspace resolution has no verified identity."""


def workspace_resolver_for(settings: Settings) -> WorkspaceResolver:
    if settings.runtime_mode == "hosted_demo":
        return AuthenticatedWorkspaceResolver()
    return LocalWorkspaceResolver()
