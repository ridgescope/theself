"""Engines: the control database and the server-level admin connection.

Space databases are reached through `spaces.space_session`, as the MySQL
account of the user making the request.
"""
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import settings

control_engine = create_engine(settings.control_database_url, echo=False, pool_pre_ping=True, pool_recycle=3600)
ControlSession = sessionmaker(autocommit=False, autoflush=False, bind=control_engine)

# No default database: every statement names the database it works on.
admin_engine = create_engine(settings.admin_database_url, echo=False, pool_pre_ping=True, pool_recycle=3600)


def get_control_db() -> Generator[Session, None, None]:
    """Dependency: a session on the control database."""
    db = ControlSession()
    try:
        yield db
    finally:
        db.close()
