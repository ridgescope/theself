from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

SectionName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class SectionCreate(BaseModel):
    name: SectionName
    project_id: str


class SectionUpdate(BaseModel):
    name: SectionName | None = None
    collapsed: bool | None = None


class SectionNewName(BaseModel):
    id: str
    name: SectionName


class SectionRename(BaseModel):
    """New names for several sections of one project, given together: all of them, or none."""

    project_id: str
    sections: list[SectionNewName] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _once_each(self):
        ids = [item.id for item in self.sections]
        if len(set(ids)) != len(ids):
            raise ValueError("A section is named twice")
        return self


class SectionReorder(BaseModel):
    project_id: str
    # Every section of the project, in the new order
    section_ids: list[str]


class SectionResponse(BaseModel):
    id: str
    # The space this row lives in
    space_id: str | None = None
    name: str
    project_id: str
    position: int
    collapsed: bool
    created_at: datetime
    updated_at: datetime
