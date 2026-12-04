"""Where a task stands: its place in the orderings, in a project and a section, and its move to another space."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import spaces
from ..attribution import actor_of, touch
from ..auth import AGENT_READ, AGENT_WRITE, agent_access, get_db, get_principal
from ..database import get_control_db
from ..models import Project, Task, TaskPosition
from ..move_project import move_task as move_task_to_space
from ..principal import Principal
from ..schemas import (
    TaskArrange,
    TaskMove,
    TaskPositionUpdate,
    TaskResponse,
    TaskSummaryResponse,
    TaskTransfer,
)
from ..serializers import comment_counts, task_to_summary
from .sections import _get_section_or_404
from .task_common import (
    _LOADED,
    _batch_error,
    _get_task_or_404,
    _keep_available_labels,
    _lock_task,
    _lock_tasks,
    _open_tasks_in_order,
    _require_version,
    _task_response,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


@router.get("/positions")
@agent_access(AGENT_READ)
def list_positions(
    context_type: str = Query(..., description="Context type"),
    context_key: str = Query(..., description="Context key"),
    db: Session = Depends(get_db),
):
    """Get task positions for a given context."""
    positions = (
        db.query(TaskPosition)
        .join(Task)
        .filter(
            TaskPosition.context_type == context_type,
            TaskPosition.context_key == context_key,
            Task.completed == False,
            Task.deleted == False,
        )
        .order_by(TaskPosition.position.asc())
        .all()
    )
    return [{"task_id": p.task_id, "position": p.position} for p in positions]


@router.post("/arrange", response_model=list[TaskSummaryResponse])
@agent_access(AGENT_WRITE)
def arrange_tasks(batch: TaskArrange, db: Session = Depends(get_db)):
    """Put open tasks of one section (or the tasks of a project outside sections) in the order given.

    The tasks named take, among themselves, the places they already hold in
    the project's list: the tasks not named, in this section and in the
    others, stay where they are. So a whole section can be sorted, or a few of
    its tasks swapped. The answer is the section's open tasks in their new order.
    """
    tasks = _lock_tasks(db, batch.task_ids)
    first = tasks[batch.task_ids[0]]
    for index, task_id in enumerate(batch.task_ids):
        task = tasks[task_id]
        if task.completed:
            raise _batch_error(index, 422, {"message": "A completed task has no place in the list", "task_id": task_id})
        if (task.project_id, task.section_id) != (first.project_id, first.section_id):
            raise _batch_error(index, 422, {
                "message": "The tasks must be in one project and one section; move them there first (batch-update)",
                "task_id": task_id,
            })

    section_id = first.section_id
    key = first.project_id or "inbox"
    rows = _open_tasks_in_order(db, first.project_id)
    order = [task.id for task, _row in rows]
    position_rows = {task.id: row for task, row in rows}
    places = sorted(order.index(task_id) for task_id in batch.task_ids)
    for place, task_id in zip(places, batch.task_ids):
        order[place] = task_id
    for position, task_id in enumerate(order):
        row = position_rows.get(task_id)
        if row is None:
            db.add(TaskPosition(task_id=task_id, context_type="project", context_key=key, position=position))
        else:
            row.position = position
    db.commit()

    counts = comment_counts(db, order)
    by_id = {task.id: task for task in db.query(Task).options(*_LOADED).filter(Task.id.in_(order)).populate_existing()}
    return [
        task_to_summary(by_id[task_id], counts.get(task_id, 0))
        for task_id in order if by_id[task_id].section_id == section_id
    ]


@router.post("/reorder", status_code=200)
@agent_access(AGENT_WRITE)
def reorder_tasks(
    task_ids: list[str],
    context_type: str = Query(..., description="Context type: 'project' or 'ongoing'"),
    context_key: str = Query(..., description="Context key: a project id or 'inbox'; 'ongoing' for the Ongoing lane"),
    positions: Optional[str] = Query(None, description="Comma-separated positions, one per task id, instead of 0..n-1"),
    db: Session = Depends(get_db)
):
    """Reorder tasks within a context by providing task IDs in the desired order.

    The tasks get the positions 0..n-1, or the ones given in `positions`. The
    explicit form is for a list that spans several spaces (the Ongoing lane):
    each space stores its tasks with their index in the whole list.
    """
    explicit: list[int] | None = None
    if positions is not None:
        try:
            explicit = [int(value) for value in positions.split(",")] if positions else []
        except ValueError:
            raise HTTPException(status_code=422, detail="positions must be integers")
        if len(explicit) != len(task_ids) or len(set(task_ids)) != len(task_ids):
            raise HTTPException(status_code=422, detail="positions must match the task ids one to one")
    owned_ids = {
        row.id for row in db.query(Task.id).filter(Task.id.in_(task_ids))
    } if task_ids else set()
    if owned_ids != set(task_ids):
        raise HTTPException(status_code=404, detail="Task not found")

    existing_by_task = {row.task_id: row for row in db.query(TaskPosition).filter(
        TaskPosition.task_id.in_(task_ids),
        TaskPosition.context_type == context_type,
        TaskPosition.context_key == context_key
    )} if task_ids else {}

    seen: set[str] = set()
    next_position = 0
    for index, task_id in enumerate(task_ids):
        if task_id in seen:
            continue
        seen.add(task_id)
        position = explicit[index] if explicit is not None else next_position
        existing = existing_by_task.get(task_id)
        if existing:
            existing.position = position
        else:
            db.add(TaskPosition(
                task_id=task_id,
                context_type=context_type,
                context_key=context_key,
                position=position
            ))
        next_position += 1

    db.commit()
    return {"status": "ok"}


@router.post("/{task_id}/move", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def move_task(
    task_id: str,
    move: TaskMove,
    db: Session = Depends(get_db)
):
    """Put a task at a place in a project: a section (or none) and an index there.

    `index` counts the open (not completed, not deleted) tasks of the destination
    project + section, the moved task not included. A project has one ordering
    for all of its tasks (context `project`); sections only group it, so the task
    is placed next to its new neighbours and the project's open tasks are
    renumbered 0..n-1.
    """
    db_task = _lock_task(db, task_id)
    _require_version(db, db_task, move.expected_version)

    if move.section_id:
        section = _get_section_or_404(db, move.section_id)
        if section.project_id != move.project_id:
            raise HTTPException(status_code=422, detail="The section belongs to another project")
    elif move.project_id:
        project = db.query(Project).filter(Project.id == move.project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    old_key = db_task.project_id or "inbox"
    new_key = move.project_id or "inbox"
    if old_key != new_key:
        db.query(TaskPosition).filter(
            TaskPosition.task_id == task_id,
            TaskPosition.context_type == "project",
            TaskPosition.context_key == old_key,
        ).delete()
    db_task.project_id = move.project_id
    db_task.section_id = move.section_id
    if old_key != new_key:
        _keep_available_labels(db, db_task)

    # The open tasks of the destination project in the order the project view lists them; the moved
    # one is flushed first, so it is among them where it belongs now
    db.flush()
    rows = _open_tasks_in_order(db, move.project_id)
    others = [task for task, _ in rows if task.id != task_id]
    position_rows = {task.id: row for task, row in rows}
    if task_id not in position_rows:
        # completed: it is not in the list, but keeps a place of its own
        position_rows[task_id] = db.query(TaskPosition).filter(
            TaskPosition.task_id == task_id,
            TaskPosition.context_type == "project",
            TaskPosition.context_key == new_key,
        ).first()

    group = [task for task in others if task.section_id == move.section_id]
    if move.index < len(group):
        at = others.index(group[move.index])
    elif group:
        at = others.index(group[-1]) + 1
    else:
        at = len(others)

    for position, task in enumerate(others[:at] + [db_task] + others[at:]):
        row = position_rows.get(task.id)
        if row is None:
            row = TaskPosition(task_id=task.id, context_type="project", context_key=new_key, position=position)
            db.add(row)
        row.position = position

    touch(db, db_task)
    db.commit()

    return _task_response(db, _get_task_or_404(db, task_id))


@router.post("/{task_id}/transfer", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def transfer_task(
    task_id: str,
    transfer: TaskTransfer,
    db: Session = Depends(get_db),
    control: Session = Depends(get_control_db),
    principal: Principal = Depends(get_principal),
):
    """Move a task to another space of the user, into a project there (or its Inbox).

    The request names the task's current space, as any request about the task
    does. The task keeps its id, labels (by name), comments and Ongoing
    place; it leaves its section and goes to the end of the new project's order.
    Both databases are written in one transaction on the user's own connection.
    An agent whose grant is for one space cannot do this: its MySQL account
    has no rights on any other.
    """
    current_user = principal.user
    if principal.grant is not None and principal.grant.space_id:
        raise HTTPException(status_code=403, detail="This access is for one space; it cannot move tasks to another")
    db_task = _get_task_or_404(db, task_id)
    if db_task.deleted:
        raise HTTPException(status_code=404, detail="Task not found")

    if transfer.space_id == db.info["space_id"]:
        raise HTTPException(status_code=422, detail="The task is already in this space; change its project instead")
    destination = spaces.space_of_member(control, current_user, transfer.space_id)
    if not destination:
        raise HTTPException(status_code=404, detail="Space not found")

    destination_db = spaces.space_session(principal, destination)
    try:
        if transfer.project_id and not destination_db.get(Project, transfer.project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        destination_db.rollback()  # give the connection back: the move below runs on the source session

        # A new transaction: the move locks the task and then reads it and the destination
        # as they are at that moment, not as they were when the task was read above
        db.expunge_all()
        db.rollback()
        try:
            move_task_to_space(
                db.connection(), db.info["db_name"], destination.db_name, task_id, transfer.project_id,
                actor=actor_of(db),
            )
        except LookupError:
            # Another request moved or deleted the task after it was read above
            db.rollback()
            raise HTTPException(status_code=404, detail="Task not found")
        db.commit()

        return _task_response(destination_db, _get_task_or_404(destination_db, task_id))
    finally:
        destination_db.close()


@router.patch("/{task_id}/position", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def update_task_position(
    task_id: str,
    position_update: TaskPositionUpdate,
    db: Session = Depends(get_db)
):
    """Move a task to `new_position` within a context.

    `new_position` is an index into the list the user sees: the context's open
    (not completed, not deleted) tasks in order. Those tasks are renumbered
    0..n-1 afterwards, so positions stay dense and unique.
    """
    db_task = _get_task_or_404(db, task_id)
    if db_task.deleted:
        raise HTTPException(status_code=404, detail="Task not found")

    visible = db.query(TaskPosition).join(Task, Task.id == TaskPosition.task_id).filter(
        TaskPosition.context_type == position_update.context_type,
        TaskPosition.context_key == position_update.context_key,
        Task.completed == False,
        Task.deleted == False,
        TaskPosition.task_id != task_id,
    ).order_by(TaskPosition.position.asc(), TaskPosition.created_at.asc()).all()

    own = db.query(TaskPosition).filter(
        TaskPosition.task_id == task_id,
        TaskPosition.context_type == position_update.context_type,
        TaskPosition.context_key == position_update.context_key,
    ).first()
    if not own:
        own = TaskPosition(
            task_id=task_id,
            context_type=position_update.context_type,
            context_key=position_update.context_key,
            position=0,
        )
        db.add(own)

    index = max(0, min(position_update.new_position, len(visible)))
    ordered = visible[:index] + [own] + visible[index:]
    for position, row in enumerate(ordered):
        row.position = position

    db.commit()
    db.refresh(db_task)

    return _task_response(db, db_task)


@router.delete("/{task_id}/position", status_code=204)
@agent_access(AGENT_WRITE)
def delete_task_position(
    task_id: str,
    context_type: str = Query(..., description="Context type"),
    context_key: str = Query(..., description="Context key"),
    db: Session = Depends(get_db)
):
    """Remove a task's position in a given context."""
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    deleted = db.query(TaskPosition).filter(
        TaskPosition.task_id == task_id,
        TaskPosition.context_type == context_type,
        TaskPosition.context_key == context_key
    ).delete()

    if not deleted:
        raise HTTPException(status_code=404, detail="Position not found")

    db.commit()
