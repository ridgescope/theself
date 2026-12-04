from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

StatusName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
StatusColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]

MAX_STATUSES = 20


class StatusCreate(BaseModel):
    name: StatusName
    color: StatusColor


class StatusUpdate(BaseModel):
    name: StatusName | None = None
    color: StatusColor | None = None


class StatusReorder(BaseModel):
    # Every status of the space, in the new order
    status_ids: list[str] = Field(min_length=1, max_length=MAX_STATUSES)


class StatusResponse(BaseModel):
    id: str
    # The space this row lives in
    space_id: str | None = None
    name: str
    color: str
    position: int
    # Open tasks that have it
    task_count: int = 0
    created_at: datetime
    updated_at: datetime
