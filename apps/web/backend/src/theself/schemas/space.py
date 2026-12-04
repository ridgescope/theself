from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

# Surrounding spaces are dropped before the length is checked: "   " is not a name
SpaceName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class SpaceCreate(BaseModel):
    name: SpaceName


class SpaceUpdate(BaseModel):
    name: SpaceName


class SpaceResponse(BaseModel):
    id: str
    name: str
    kind: str  # "personal" or "organization"
    role: str  # the current user's role: "owner" (an administrator of the space) or "member"


# "owner" is an administrator of the organization: manages its members. "member" is everyone else.
Role = Literal["owner", "member"]


class MemberAdd(BaseModel):
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+$")
    role: Role = "member"


class RoleUpdate(BaseModel):
    role: Role


class MemberResponse(BaseModel):
    # None for a person who was added by email and has not signed in yet
    user_id: str | None
    email: str
    name: str | None = None
    picture: str | None = None
    role: str
    pending: bool = False
