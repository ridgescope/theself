from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: Optional[str] = None
    picture: Optional[str] = None
    # IANA name; null until chosen (the web app sets the browser's on the first sign-in)
    timezone: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class UserUpdate(BaseModel):
    """What a person may change about their own account."""
    # An IANA time zone name, e.g. "Europe/Berlin"
    timezone: str
