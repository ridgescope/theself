import uuid
from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.orm import DeclarativeBase

from ..timeutil import utcnow


class Base(DeclarativeBase):
    """Tables of one space. Every space database has the same set."""


class SchemaVersion(Base):
    """One row: the version of the space schema this database is at (see spaces.SCHEMA_VERSION)."""

    __tablename__ = "schema_version"

    id = Column(Integer, primary_key=True, autoincrement=False, default=1)
    version = Column(Integer, nullable=False)


class BaseModel(Base):
    __abstract__ = True

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
