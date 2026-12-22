from sqlalchemy.orm import Session

from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.models import Workspace
from app.db.repositories.workspaces import WorkspaceRepository

DEFAULT_WORKSPACE_ID = LOCAL_WORKSPACE_ID
DEFAULT_WORKSPACE_NAME = "Default Workspace"


def ensure_default_workspace(session: Session) -> Workspace:
    scope = WorkspaceScope(workspace_id=DEFAULT_WORKSPACE_ID)
    repository = WorkspaceRepository(session, scope)
    workspace = repository.get()
    if workspace is not None:
        return workspace
    return repository.create(DEFAULT_WORKSPACE_NAME)
