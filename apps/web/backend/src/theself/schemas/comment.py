from datetime import datetime

from pydantic import BaseModel, field_validator

from .task import Actor, MAX_DESCRIPTION_BYTES, TaskSummaryResponse

# The column is TEXT, like a description
MAX_COMMENT_BYTES = MAX_DESCRIPTION_BYTES


def _body(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("A comment needs some text")
    if len(value.encode("utf-8")) > MAX_COMMENT_BYTES:
        raise ValueError(f"The comment is longer than {MAX_COMMENT_BYTES} bytes of UTF-8")
    return value


class CommentCreate(BaseModel):
    body: str
    # Also move the task to this section of its project, in the same transaction
    set_section_id: str | None = None
    # And give it this status of its space, in the same transaction
    set_status_id: str | None = None

    _check = field_validator("body")(_body)


class CommentUpdate(BaseModel):
    body: str

    _check = field_validator("body")(_body)


class TaskComplete(BaseModel):
    # A closing note, added as a comment in the same transaction
    comment: str | None = None

    @field_validator("comment")
    @classmethod
    def _check(cls, value: str | None) -> str | None:
        return _body(value) if value is not None else None


class CommentResponse(BaseModel):
    id: str
    task_id: str
    space_id: str | None = None
    body: str
    author: Actor
    created_at: datetime
    updated_at: datetime
    edited: bool


class CommentCreated(CommentResponse):
    # The task after the comment (and the move, if one was asked for)
    task: TaskSummaryResponse
