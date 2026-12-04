from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, StringConstraints

LabelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# The column holds exactly a hex colour such as #a1b2c3
LabelColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class LabelBase(BaseModel):
    name: str
    color: str


class LabelCreate(LabelBase):
    name: LabelName
    color: LabelColor
    # The project the label is for (its tasks and those of its subprojects); null: the whole space
    project_id: str | None = None


class LabelUpdate(BaseModel):
    name: LabelName | None = None
    color: LabelColor | None = None


class LabelResponse(LabelBase):
    id: str
    # The space this row lives in
    space_id: str | None = None
    # The project the label belongs to; null: the space
    project_id: str | None = None
    project_name: str | None = None
    task_count: int = 0
    created_at: datetime
    updated_at: datetime
