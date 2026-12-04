from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects import mysql

from ..timeutil import utcnow
from .base import BaseModel

# MySQL keeps a DATETIME to the second unless told otherwise. Comments are
# shown in the order they were written, and an agent writes two within a second.
_Moment = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


class TaskComment(BaseModel):
    """A note on a task: what was done, what was found, a question. Written by a person or an agent.

    The author is `actor_type` + `actor_id` (a user id or an agent grant id).
    The name is a snapshot for display: two grants can share a name, and a
    person's name follows their Google account.
    """

    __tablename__ = "task_comments"

    task_id = Column(String(36), ForeignKey("tasks.id"), nullable=False, index=True)
    body = Column(Text, nullable=False)
    actor_type = Column(String(20), nullable=False)
    actor_id = Column(String(36), nullable=True)
    actor_name = Column(String(255), nullable=True)
    created_at = Column(_Moment, default=utcnow)
    updated_at = Column(_Moment, default=utcnow, onupdate=utcnow)
