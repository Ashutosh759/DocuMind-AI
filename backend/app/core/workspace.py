from sqlalchemy.orm import Session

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
