from uuid import UUID

from sqlalchemy import select

from app.core.scope import WorkspaceScope
from app.db.models import Workspace
from app.db.repositories.base import ScopedRepository


class WorkspaceRepository(ScopedRepository):
    """Workspace access limited to the workspace represented by the scope."""

    def get(self) -> Workspace | None:
        return self.session.scalar(
            select(Workspace).where(Workspace.id == self.scope.workspace_id)
        )

    def create(self, name: str) -> Workspace:
        workspace = Workspace(id=self.scope.workspace_id, name=name)
        self.session.add(workspace)
        self._flush("create workspace")
        return workspace

    def get_by_id(self, workspace_id: UUID) -> Workspace | None:
        if workspace_id != self.scope.workspace_id:
            return None
        return self.get()
