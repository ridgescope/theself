"""What the routes about tasks share: loading and locking a task, its answer, its labels and status, its place in a project."""

from fastapi import Header, HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, func
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import idempotency, label_scope
from ..attribution import actor_of
from ..models import Label, Status, Task, TaskComment, TaskPosition
from ..schemas import (
    TaskResponse,
)
from ..serializers import comment_counts, task_to_response
from ..timeutil import utcnow

_LOADED = (selectinload(Task.labels), joinedload(Task.project), joinedload(Task.section))


def _get_task_or_404(db: Session, task_id: str) -> Task:
    """Load a task with its labels, project and section, or raise 404. A deleted task is returned too."""
    task = db.query(Task).options(*_LOADED).filter(Task.id == task_id).populate_existing().first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _lock_task(db: Session, task_id: str, deleted_too: bool = False) -> Task:
    """Load a task for a change: the row stays locked until the transaction ends.

    Every change of a task goes through here, so two of them run one after the
    other and the second sees what the first did (a check of the version
    without the lock would let both pass). Call it before anything else is
    read: then the reads that follow see what was committed while this waited.

    A deleted task is 404 for every change but restoring it (`deleted_too`).
    """
    task = db.query(Task).filter(Task.id == task_id).with_for_update().populate_existing().first()
    if not task or (task.deleted and not deleted_too):
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _require_version(db: Session, task: Task, expected: int | None) -> None:
    """Refuse (409, with the task as it is now) a change made from another version than the task is at."""
    if expected is None or expected == task.version:
        return
    current = jsonable_encoder(_task_response(db, _get_task_or_404(db, task.id)))
    db.rollback()
    changed_by = (current.get("updated_by") or {}).get("name")
    raise HTTPException(status_code=409, detail={
        "message": "The task was changed" + (f" by {changed_by}" if changed_by else "") + " since you read it",
        "task": current,
    })


def _status_or_422(db: Session, status_id: str | None) -> str | None:
    """`status_id` if it is a status of this space (None stays None). The refusal lists the ones there are."""
    if not status_id:
        return None
    if not db.query(Status.id).filter(Status.id == status_id).first():
        statuses = db.query(Status).order_by(Status.position, Status.created_at, Status.id).all()
        raise HTTPException(status_code=422, detail={
            "message": "Unknown status: it is not a status of this space",
            "statuses": [{"id": status.id, "name": status.name} for status in statuses],
        })
    return status_id


def _labels_or_422(db: Session, label_ids: list[str], project_id: str | None) -> list[Label]:
    """The labels with these ids, for a task of `project_id` (None: the Inbox).

    422 naming the ids that are not labels of this space, or that are labels of
    a project the task is not in: a task carries the labels of the space, of
    its project and of the projects above it.
    """
    wanted = list(dict.fromkeys(label_ids))
    labels = db.query(Label).filter(Label.id.in_(wanted)).all() if wanted else []
    unknown = sorted(set(wanted) - {label.id for label in labels})
    if unknown:
        raise HTTPException(status_code=422, detail={"message": "Unknown labels: " + ", ".join(unknown), "label_ids": unknown})
    allowed = label_scope.chain(db, project_id) if any(label.project_id for label in labels) else []
    foreign = [label for label in labels if label.project_id and label.project_id not in allowed]
    if foreign:
        raise HTTPException(status_code=422, detail={
            "message": "These labels belong to another project than the task's: " + ", ".join(label.name for label in foreign),
            "label_ids": [label.id for label in foreign],
        })
    return labels


def _keep_available_labels(db: Session, task: Task) -> None:
    """After the task changed its project: a label of a project does not follow a task out of it."""
    if any(label.project_id for label in task.labels):
        allowed = label_scope.chain(db, task.project_id)
        task.labels = [label for label in task.labels if not label.project_id or label.project_id in allowed]


def _task_response(db: Session, task: Task) -> TaskResponse:
    return task_to_response(task, comment_counts(db, [task.id]).get(task.id, 0))


def _task_responses(db: Session, task_ids: list[str]) -> list[TaskResponse]:
    """The tasks as answers, in the order given."""
    counts = comment_counts(db, task_ids)
    by_id = {task.id: task for task in db.query(Task).options(*_LOADED).filter(Task.id.in_(task_ids)).populate_existing()}
    return [task_to_response(by_id[task_id], counts.get(task_id, 0)) for task_id in task_ids]


def _add_comment(db: Session, task: Task, body: str) -> TaskComment:
    """Add a comment by the session's actor to a task the caller holds locked. Flushes.

    A comment is news about the task (`updated_at` moves, so `updated_since`
    finds it) but not a change of it: the version stays, and an edit of the
    fields made meanwhile is not a conflict.
    """
    actor = actor_of(db)
    comment = TaskComment(
        task_id=task.id, body=body,
        actor_type=actor["actor_type"], actor_id=actor["actor_id"], actor_name=actor["actor_name"],
    )
    db.add(comment)
    task.updated_at = utcnow()
    db.flush()
    return comment


def _get_max_position(db: Session, context_type: str, context_key: str) -> int:
    """Get the maximum position for a given context."""
    max_pos = db.query(func.max(TaskPosition.position)).filter(
        TaskPosition.context_type == context_type,
        TaskPosition.context_key == context_key
    ).scalar()
    return max_pos if max_pos is not None else -1


def _append_position(db: Session, task: Task, context_type: str, context_key: str) -> None:
    """Put the task at the end of a context, unless it already has a position there."""
    exists = db.query(TaskPosition.id).filter(
        TaskPosition.task_id == task.id,
        TaskPosition.context_type == context_type,
        TaskPosition.context_key == context_key,
    ).first()
    if exists:
        return
    db.add(TaskPosition(
        task_id=task.id,
        context_type=context_type,
        context_key=context_key,
        position=_get_max_position(db, context_type, context_key) + 1,
    ))


def _in_project_order() -> tuple:
    """ORDER BY of tasks joined to their place in a project: by that place, a task without one after the
    others, the newest first; the id decides between equals, so the order is the same every time."""
    return (case((TaskPosition.position.is_(None), 1), else_=0), TaskPosition.position.asc(), Task.created_at.desc(), Task.id)


def _open_tasks_in_order(db: Session, project_id: str | None) -> list[tuple[Task, TaskPosition | None]]:
    """Every open task of a project (None: the Inbox) with its place, in the order the project view lists them."""
    key = project_id or "inbox"
    in_project = Task.project_id == project_id if project_id else Task.project_id.is_(None)
    return db.query(Task, TaskPosition).outerjoin(
        TaskPosition,
        (TaskPosition.task_id == Task.id) & (TaskPosition.context_type == "project") & (TaskPosition.context_key == key)
    ).filter(in_project, Task.completed == False, Task.deleted == False).order_by(*_in_project_order()).all()  # noqa: E712


def _create_project_position(db: Session, task: Task) -> None:
    """Create a project position entry for a task."""
    _append_position(db, task, "project", task.project_id if task.project_id else "inbox")


def _batch_error(index: int, status_code: int, detail) -> HTTPException:
    """An error of one item of a batch: says which item, and nothing of the batch is created."""
    if not isinstance(detail, dict):
        detail = {"message": str(detail)}
    return HTTPException(status_code=status_code, detail={**detail, "index": index, "message": f"tasks[{index}]: {detail.get('message')}"})


def _lock_tasks(db: Session, task_ids: list[str]) -> dict[str, Task]:
    """Lock several tasks for a change of all of them, by id. A task that is not there refuses the lot and says which.

    Locked in one order whatever order they were named in: two batches over
    the same tasks do not wait for each other in a circle.
    """
    locked = db.query(Task).filter(Task.id.in_(task_ids)).order_by(Task.id).with_for_update().populate_existing().all()
    tasks = {task.id: task for task in locked if not task.deleted}
    for task_id in sorted(task_ids):
        if task_id not in tasks:
            db.rollback()
            raise _batch_error(task_ids.index(task_id), 404, {"message": "Task not found", "task_id": task_id})
    return tasks


IDEMPOTENCY_KEY = Header(
    None, alias=idempotency.HEADER,
    description="Any string unique to this request. A repeat with the same key and body gets the first answer "
                "(with `Idempotent-Replayed: true`) instead of creating again; kept for a day.",
)
