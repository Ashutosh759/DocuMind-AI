from uuid import UUID

from pydantic import BaseModel, ConfigDict

LOCAL_WORKSPACE_ID = UUID("cf6529ea-4fa2-4c7f-9f06-3df895328626")


class WorkspaceScope(BaseModel):
    """Trusted internal workspace boundary; never construct from request input."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    workspace_id: UUID
