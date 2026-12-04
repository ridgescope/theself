"""Who created and last changed a task, and its version.

The session knows who is acting (`spaces.session_info`): a person, or an agent
with its grant. The id is the identity; the name is a snapshot for display.
"""
from sqlalchemy.orm import Session

from .models import Task

MAINTENANCE = {"actor_type": "user", "actor_id": None, "actor_name": "maintenance"}


def actor_of(db: Session) -> dict:
    info = db.info
    return {key: info.get(key) for key in ("actor_type", "actor_id", "actor_name")}


def changed_by(db: Session) -> dict:
    """Column values that record a change by the session's actor (for a bulk UPDATE; the version is raised too)."""
    actor = actor_of(db)
    return {
        "version": Task.version + 1,
        "updated_by_type": actor["actor_type"],
        "updated_by_id": actor["actor_id"],
        "updated_by_name": actor["actor_name"],
    }


def touch(db: Session, task: Task) -> None:
    """Record a change of the task itself: the next version, made by the session's actor."""
    actor = actor_of(db)
    task.version = (task.version or 1) + 1
    task.updated_by_type, task.updated_by_id, task.updated_by_name = actor["actor_type"], actor["actor_id"], actor["actor_name"]


def stamp_created(db: Session, task: Task) -> None:
    actor = actor_of(db)
    task.version = 1
    task.created_by_type, task.created_by_id, task.created_by_name = actor["actor_type"], actor["actor_id"], actor["actor_name"]
    task.updated_by_type, task.updated_by_id, task.updated_by_name = actor["actor_type"], actor["actor_id"], actor["actor_name"]
