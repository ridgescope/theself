from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint

from ..timeutil import utcnow
from .base import BaseModel


class IdempotencyKey(BaseModel):
    """The answer to a create request that carried an `Idempotency-Key`, kept for a day.

    A repeat of the request (the client did not get the answer and tries
    again) is given the stored answer instead of creating the same thing twice.
    A key belongs to whoever made the request (`actor_id`: a user id or an
    agent grant id).
    """

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("actor_id", "key", name="uq_idempotency_keys_actor_key"),)

    actor_id = Column(String(36), nullable=False)
    key = Column(String(255), nullable=False)
    # What the key was used for, and with which body: the same key on anything else is a mistake of the client
    operation = Column(String(50), nullable=False)
    request_hash = Column(String(64), nullable=False)
    status_code = Column(Integer, nullable=True)
    # MEDIUMTEXT in MySQL: a batch of tasks does not fit the 64 KB of TEXT
    response_json = Column(Text(16_000_000), nullable=True)
    created_at = Column(DateTime, default=utcnow, index=True)
