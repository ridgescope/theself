from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

AgentName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class AgentCreate(BaseModel):
    name: AgentName
    # None: every space of the user
    space_id: str | None = None
    can_write: bool = True
    can_delete: bool = False
    # None: until revoked
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)

    @model_validator(mode="after")
    def _delete_needs_write(self):
        if self.can_delete and not self.can_write:
            raise ValueError("can_delete needs can_write")
        return self


class AgentResponse(BaseModel):
    id: str
    name: str
    kind: str  # "personal" (issued in Settings) or "oauth" (a connected app)
    space_id: str | None
    space_name: str | None
    can_write: bool
    can_delete: bool
    # The beginning of the token, to tell which one it is
    token_hint: str | None
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    # For a connected app: the address its tokens are good for (the MCP server)
    resource: str | None = None


class AgentCreated(AgentResponse):
    # Shown once: only its hash is stored
    token: str
