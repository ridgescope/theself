"""Where a label can be used.

A label belongs to its space (`project_id` NULL: any task of the space can have
it) or to one project (`project_id`: the tasks of that project and of its
subprojects can). A task can carry the labels of the space, of its project
and of the projects above it; nothing else.
"""
from sqlalchemy import or_
from sqlalchemy.orm import Session

from .models import Label, Project, Task, task_labels


def chain(db: Session, project_id: str | None) -> list[str]:
    """The project and the projects above it, nearest first. Empty for the Inbox."""
    ids: list[str] = []
    while project_id and project_id not in ids:
        ids.append(project_id)
        project_id = db.query(Project.parent_id).filter(Project.id == project_id).scalar()
    return ids


def below(db: Session, project_id: str) -> list[str]:
    """The subprojects of a project, at every depth."""
    found, level = [], [project_id]
    while level:
        level = [row.id for row in db.query(Project.id).filter(Project.parent_id.in_(level)) if row.id not in found]
        found += level
    return found


def available(db: Session, project_id: str | None):
    """Labels a task of this project (None: the Inbox) can carry: a query."""
    return db.query(Label).filter(or_(Label.project_id.is_(None), Label.project_id.in_(chain(db, project_id))))


def seen_together(db: Session, project_id: str | None):
    """Labels that are offered side by side with a label of this scope, somewhere: a query.

    A label of the space is offered everywhere, so beside every label of the
    space. A label of a project is offered in that project and below it:
    beside the labels of the space, of the projects above, of the project
    itself and of the projects below. Among these a name is used once.
    """
    if project_id is None:
        return db.query(Label)
    return db.query(Label).filter(or_(
        Label.project_id.is_(None), Label.project_id.in_(chain(db, project_id) + below(db, project_id)),
    ))


def drop_unavailable(db: Session, project_ids: list[str | None]) -> None:
    """Take from the tasks of these projects the labels they can no longer carry (None: the Inbox).

    For after a task changed its project, or a project its place among the
    projects: a label of a project does not follow a task out of it. Flushes.
    """
    for project_id in dict.fromkeys(project_ids):
        allowed = chain(db, project_id)
        in_project = Task.project_id == project_id if project_id else Task.project_id.is_(None)
        stray = db.query(task_labels.c.task_id, task_labels.c.label_id).join(
            Label, Label.id == task_labels.c.label_id
        ).join(Task, Task.id == task_labels.c.task_id).filter(
            in_project, Label.project_id.isnot(None), Label.project_id.notin_(allowed) if allowed else Label.project_id.isnot(None),
        ).all()
        for task_id, label_id in stray:
            db.execute(task_labels.delete().where(task_labels.c.task_id == task_id, task_labels.c.label_id == label_id))
    db.flush()
    db.expire_all()
