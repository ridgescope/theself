from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

# Surrounding spaces are dropped before the length is checked: "   " is not a name
ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


# The projects of a space are listed whole, descriptions included: a description is a header, not a document
MAX_PROJECT_DESCRIPTION_BYTES = 20_000


def _description(value: str | None) -> str | None:
    """Trimmed; an empty one is none."""
    value = (value or "").strip()
    if len(value.encode("utf-8")) > MAX_PROJECT_DESCRIPTION_BYTES:
        raise ValueError(f"The description is longer than {MAX_PROJECT_DESCRIPTION_BYTES} bytes of UTF-8")
    return value or None


class ProjectBase(BaseModel):
    name: str


class ProjectCreate(ProjectBase):
    name: ProjectName
    # Top-level project to create this one under; omit for a top-level project.
    parent_id: str | None = None
    description: str | None = None

    _trimmed = field_validator("description")(_description)


class ProjectUpdate(BaseModel):
    name: ProjectName | None = None
    position: int | None = Field(default=None, ge=0, le=1_000_000)
    # Sent, it replaces the description; null or "" removes it
    description: str | None = None

    _trimmed = field_validator("description")(_description)


class ProjectMove(BaseModel):
    # New parent; null makes the project top-level.
    parent_id: str | None = None
    # Index among the new siblings (the project itself not counted).
    index: int = Field(ge=0)


class ProjectResponse(ProjectBase):
    id: str
    # The space this row lives in
    space_id: str | None = None
    parent_id: str | None = None
    description: str | None = None
    position: int
    task_count: int = 0
    created_at: datetime
    updated_at: datetime
