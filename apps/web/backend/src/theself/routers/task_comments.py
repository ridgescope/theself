"""Comments on a task."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import idempotency
from ..attribution import actor_of, touch
from ..auth import AGENT_READ, AGENT_WRITE, agent_access, get_db
from ..models import Section, TaskComment
from ..schemas.comment import (
    CommentCreate,
    CommentCreated,
    CommentResponse,
    CommentUpdate,
)
from ..serializers import comment_counts, comment_to_response, task_to_summary
from ..timeutil import utcnow
from .task_common import (
    IDEMPOTENCY_KEY,
    _add_comment,
    _get_task_or_404,
    _lock_task,
    _status_or_422,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


def _own_comment(db: Session, task_id: str, comment_id: str) -> TaskComment:
    """A comment of this task written by the session's actor, for a change of it.

    404 if there is none, 403 if it is another's. The task is locked first, as
    everything that touches a task does (and a deleted task is 404: its
    comments can be read, not changed). The change of a comment is news about
    the task, like the comment was: the task's `updated_at` moves, its version
    does not.
    """
    task = _lock_task(db, task_id)
    task.updated_at = utcnow()
    comment = db.query(TaskComment).filter(
        TaskComment.id == comment_id, TaskComment.task_id == task_id
    ).with_for_update().first()
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    actor = actor_of(db)
    if (comment.actor_type, comment.actor_id) != (actor["actor_type"], actor["actor_id"]):
        raise HTTPException(status_code=403, detail="Only its author can change a comment")
    return comment


@router.get("/{task_id}/comments", response_model=list[CommentResponse])
@agent_access(AGENT_READ)
def list_comments(task_id: str, db: Session = Depends(get_db)):
    """The comments of a task, oldest first (of a deleted task too)."""
    _get_task_or_404(db, task_id)
    comments = db.query(TaskComment).filter(TaskComment.task_id == task_id).order_by(TaskComment.created_at, TaskComment.id)
    return [comment_to_response(comment) for comment in comments]


@router.post("/{task_id}/comments", response_model=CommentCreated, status_code=201)
@agent_access(AGENT_WRITE)
def add_comment(
    task_id: str,
    data: CommentCreate,
    idempotency_key: Optional[str] = IDEMPOTENCY_KEY,
    db: Session = Depends(get_db),
):
    """Comment on a task, and in the same transaction, with `set_section_id`, move it to that section of
    its project, and with `set_status_id` give it that status.

    The move and the status are changes of the task (its version is raised); the comment alone is not.
    """
    def create() -> CommentCreated:
        db_task = _lock_task(db, task_id)
        changed = False
        if data.set_section_id and data.set_section_id != db_task.section_id:
            section = db.query(Section).filter(Section.id == data.set_section_id).first()
            if not section or section.project_id != db_task.project_id:
                sections = db.query(Section).filter(Section.project_id == db_task.project_id).order_by(Section.position).all() \
                    if db_task.project_id else []
                raise HTTPException(status_code=422, detail={
                    "message": "set_section_id is not a section of the task's project",
                    "sections": [{"id": item.id, "name": item.name} for item in sections],
                })
            db_task.section_id = section.id
            changed = True
        if data.set_status_id and data.set_status_id != db_task.status_id and not db_task.completed:
            db_task.status_id = _status_or_422(db, data.set_status_id)
            changed = True
        if changed:
            # One change of the task, whatever it was made of: one version
            touch(db, db_task)
        comment = _add_comment(db, db_task, data.body)
        task = _get_task_or_404(db, task_id)
        summary = task_to_summary(task, comment_counts(db, [task_id]).get(task_id, 0))
        return CommentCreated(**comment_to_response(comment).model_dump(), task=summary)

    # The task is part of what the key stands for: the same key on another task is another request
    return idempotency.run(db, idempotency_key, "comments.create", data, 201, create, scope=task_id)


@router.patch("/{task_id}/comments/{comment_id}", response_model=CommentResponse)
@agent_access(AGENT_WRITE)
def update_comment(
    task_id: str, comment_id: str, data: CommentUpdate,
    db: Session = Depends(get_db),
):
    """Change the text of one's own comment."""
    comment = _own_comment(db, task_id, comment_id)
    comment.body = data.body
    db.commit()
    db.refresh(comment)
    return comment_to_response(comment)


@router.delete("/{task_id}/comments/{comment_id}", status_code=204)
@agent_access(AGENT_WRITE)
def delete_comment(task_id: str, comment_id: str, db: Session = Depends(get_db)):
    """Delete one's own comment. This needs the right to write, not the right to delete tasks."""
    db.delete(_own_comment(db, task_id, comment_id))
    db.commit()
