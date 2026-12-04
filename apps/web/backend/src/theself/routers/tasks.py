"""Tasks: listing them, creating, changing, completing, deleting and restoring them, one or several at once."""
from datetime import date, datetime, timedelta
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, exists, func
from sqlalchemy.orm import Session

from .. import idempotency
from ..attribution import stamp_created, touch
from ..auth import (
    AGENT_DELETE,
    AGENT_READ,
    AGENT_WRITE,
    ALL_SPACES,
    SPACE_HEADER,
    agent_access,
    get_current_user,
    get_db,
    get_dbs,
)
from ..models import (
    Project,
    Section,
    Task,
    TaskPosition,
    User,
    task_labels,
)
from ..params import strict_query
from ..schemas import (
    TaskBatchCreate,
    TaskBatchEdit,
    TaskBatchUpdate,
    TaskCreate,
    TaskResponse,
    TaskSummaryResponse,
    TaskUpdate,
)
from ..schemas.comment import (
    TaskComplete,
)
from ..serializers import (
    comment_counts,
    task_to_response,
    task_to_summary,
)
from ..timeutil import (
    day_bounds_utc,
    day_start_utc,
    to_naive_utc,
    today,
    utcnow,
    zone_of,
)
from .sections import _get_section_or_404
from .task_common import (
    _LOADED,
    IDEMPOTENCY_KEY,
    _add_comment,
    _batch_error,
    _create_project_position,
    _get_task_or_404,
    _in_project_order,
    _keep_available_labels,
    _labels_or_422,
    _lock_task,
    _lock_tasks,
    _require_version,
    _status_or_422,
    _task_response,
    _task_responses,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


class TaskFilters:
    """The filters of the task listings, shared by `GET /tasks` and `GET /tasks/summary`."""

    def __init__(
        self,
        project_id: Optional[str] = Query(None, description="Filter by project ID. Use 'inbox' for tasks with no project."),
        include_subprojects: bool = Query(False, description="With project_id: also the tasks of its subprojects"),
        section_id: Optional[str] = Query(None, description="Filter by section ID. Use 'none' for tasks outside sections."),
        label_id: Optional[str] = Query(None, description="Filter by label ID"),
        exclude_label_id: Optional[str] = Query(None, description="Only tasks that do not have this label"),
        status_id: Optional[str] = Query(None, description="Filter by status ID. 'any' for tasks that have a status, 'none' for those without."),
        priority: Optional[str] = Query(None, pattern="^([1-4]|none)$", description="1 to 4, or 'none' for tasks without a priority"),
        due_date: Optional[date] = Query(None, description="Filter by exact due date"),
        due_date_from: Optional[date] = Query(None, description="Filter by due date from (inclusive)"),
        due_date_to: Optional[date] = Query(None, description="Filter by due date to (inclusive)"),
        has_due_date: Optional[bool] = Query(None, description="true: tasks with a due date. false: unscheduled tasks (no due date and not someday)"),
        someday: Optional[bool] = Query(None, description="Filter by whether the task is scheduled for someday"),
        overdue: Optional[bool] = Query(None, description="Filter for overdue tasks (past due and not completed)"),
        completed: Optional[bool] = Query(None, description="Filter by completed status"),
        completed_today: Optional[bool] = Query(None, description="Filter for tasks completed today"),
        completed_within_days: Optional[int] = Query(None, ge=1, le=36500, description="Filter for tasks completed within the last N days (today counts as day 1, in the time zone of the user)"),
        updated_since: Optional[datetime] = Query(None, description="Tasks changed at or after this moment (UTC unless it carries an offset)"),
        deleted: bool = Query(False, description="Include deleted tasks"),
    ):
        self.project_id, self.include_subprojects, self.section_id = project_id, include_subprojects, section_id
        self.label_id, self.priority, self.status_id = label_id, priority, status_id
        self.exclude_label_id = exclude_label_id
        self.due_date, self.due_date_from, self.due_date_to = due_date, due_date_from, due_date_to
        self.has_due_date, self.someday, self.overdue = has_due_date, someday, overdue
        self.completed, self.completed_today, self.completed_within_days = completed, completed_today, completed_within_days
        self.updated_since, self.deleted = updated_since, deleted
        if include_subprojects and (project_id is None or project_id == "inbox"):
            raise HTTPException(status_code=422, detail="include_subprojects needs the project_id of a project")

    def query(self, db: Session, user: User):
        """The tasks that pass the filters, in a stable order (the id decides between equals)."""
        query = db.query(Task).options(*_LOADED).filter(Task.deleted == self.deleted)

        project_id = self.project_id
        if project_id == "inbox":
            query = query.filter(Task.project_id.is_(None))
        elif project_id is not None and self.include_subprojects:
            subprojects = [row.id for row in db.query(Project.id).filter(Project.parent_id == project_id)]
            query = query.filter(Task.project_id.in_([project_id, *subprojects]))
        elif project_id is not None:
            query = query.filter(Task.project_id == project_id)

        if self.section_id == "none":
            query = query.filter(Task.section_id.is_(None))
        elif self.section_id is not None:
            query = query.filter(Task.section_id == self.section_id)

        if self.label_id is not None:
            query = query.join(task_labels).filter(task_labels.c.label_id == self.label_id)
        if self.exclude_label_id is not None:
            # NOT EXISTS, not a join: a task with no labels at all is one without this label.
            # Under a name of its own: `label_id` above joins the same table.
            excluded = task_labels.alias("excluded_labels")
            query = query.filter(~exists().where(
                excluded.c.task_id == Task.id, excluded.c.label_id == self.exclude_label_id,
            ))

        if self.status_id == "none":
            query = query.filter(Task.status_id.is_(None))
        elif self.status_id == "any":
            query = query.filter(Task.status_id.isnot(None))
        elif self.status_id is not None:
            query = query.filter(Task.status_id == self.status_id)

        if self.priority == "none":
            query = query.filter(Task.priority.is_(None))
        elif self.priority is not None:
            query = query.filter(Task.priority == int(self.priority))

        if self.due_date is not None:
            query = query.filter(Task.due_date == self.due_date)
        if self.due_date_from is not None:
            query = query.filter(Task.due_date >= self.due_date_from)
        if self.due_date_to is not None:
            query = query.filter(Task.due_date <= self.due_date_to)

        if self.has_due_date is not None:
            if self.has_due_date:
                query = query.filter(Task.due_date.isnot(None))
            else:
                # "No date" means not scheduled at all; someday tasks are scheduled
                query = query.filter(Task.due_date.is_(None), Task.someday == False)

        if self.someday is not None:
            query = query.filter(Task.someday == self.someday)

        if self.overdue:
            query = query.filter(Task.due_date < today(zone_of(user)), Task.completed == False)

        if self.completed is not None:
            query = query.filter(Task.completed == self.completed)

        # completed_at is stored as naive UTC; "today" is a calendar day of the user's time zone
        if self.completed_today:
            tz = zone_of(user)
            day_start, day_end = day_bounds_utc(today(tz), tz)
            query = query.filter(Task.completed == True, Task.completed_at >= day_start, Task.completed_at < day_end)

        if self.completed_within_days is not None:
            tz = zone_of(user)
            cutoff_day = today(tz) - timedelta(days=self.completed_within_days - 1)
            query = query.filter(Task.completed == True, Task.completed_at >= day_start_utc(cutoff_day, tz))

        if self.updated_since is not None:
            query = query.filter(Task.updated_at >= to_naive_utc(self.updated_since))

        # Order by position if filtering by project, otherwise by created_at
        if project_id is not None:
            # Each task by its place in its own project (with subprojects: the project itself first)
            query = query.outerjoin(
                TaskPosition,
                (TaskPosition.task_id == Task.id) &
                (TaskPosition.context_type == "project") &
                (TaskPosition.context_key == func.coalesce(Task.project_id, "inbox"))
            ).order_by(
                case((Task.project_id == project_id, 0), else_=1),
                Task.project_id,
                *_in_project_order(),
            )
        else:
            query = query.order_by(Task.created_at.desc(), Task.id)
        return query


@router.get("", response_model=list[TaskResponse], dependencies=[Depends(strict_query)])
@agent_access(AGENT_READ)
def list_tasks(
    filters: TaskFilters = Depends(),
    dbs: Iterator[Session] = Depends(get_dbs),
    current_user: User = Depends(get_current_user)
):
    """Tasks of the requested space, or of every space of the user (space after space) for `X-Space-Id: all`."""
    results: list[TaskResponse] = []
    for db in dbs:
        tasks = filters.query(db, current_user).all()
        ids = [task.id for task in tasks]
        comments = comment_counts(db, ids)
        results.extend(task_to_response(task, comments.get(task.id, 0)) for task in tasks)
    return results


MAX_PAGE = 500


@router.get("/summary", response_model=list[TaskSummaryResponse], dependencies=[Depends(strict_query)])
@agent_access(AGENT_READ)
def list_task_summaries(
    request: Request,
    response: Response,
    filters: TaskFilters = Depends(),
    limit: Optional[int] = Query(None, ge=1, le=MAX_PAGE, description="At most this many tasks"),
    offset: int = Query(0, ge=0, description="Skip this many tasks (one space only)"),
    dbs: Iterator[Session] = Depends(get_dbs),
    current_user: User = Depends(get_current_user),
):
    """The same tasks as `GET /tasks`, without descriptions and time spent, in pages.

    `X-Total-Count` is the number of tasks that pass the filters. Pages exist
    within one space: over all spaces the list is one space after another, and
    an offset into that would not be a stable page.
    """
    if offset and request.headers.get(SPACE_HEADER) == ALL_SPACES:
        raise HTTPException(status_code=400, detail="offset works on one space; send its id")
    results: list[TaskSummaryResponse] = []
    total = 0
    for db in dbs:
        query = filters.query(db, current_user)
        total += query.order_by(None).count()
        room = None if limit is None else limit - len(results)
        if room is not None and room <= 0:
            continue
        if offset:
            query = query.offset(offset)
        if room is not None:
            query = query.limit(room)
        tasks = query.all()
        comments = comment_counts(db, [task.id for task in tasks])
        results.extend(task_to_summary(task, comments.get(task.id, 0)) for task in tasks)
    response.headers["X-Total-Count"] = str(total)
    return results


def _new_task(db: Session, data, project_id: str | None, section_id: str | None, user: User) -> Task:
    """Add a task with its places in the orderings and its labels. Flushes; the caller commits."""
    labels = _labels_or_422(db, data.label_ids, project_id)
    db_task = Task(
        status_id=_status_or_422(db, getattr(data, "status_id", None)),
        title=data.title,
        description=data.description,
        due_date=data.due_date,
        someday=data.someday,
        priority=data.priority,
        project_id=project_id,
        section_id=section_id,
        duration=data.duration,
        user_id=user.id,
    )
    stamp_created(db, db_task)
    db.add(db_task)
    db.flush()  # the id, and the positions of the tasks added before this one, before the next position is computed

    _create_project_position(db, db_task)
    db_task.labels = labels
    db.flush()
    return db_task


@router.post("", response_model=TaskResponse, status_code=201)
@agent_access(AGENT_WRITE)
def create_task(
    task: TaskCreate,
    idempotency_key: Optional[str] = IDEMPOTENCY_KEY,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    def create() -> TaskResponse:
        # Validate project exists if provided
        if task.project_id and not db.query(Project).filter(Project.id == task.project_id).first():
            raise HTTPException(status_code=404, detail="Project not found")

        # A task in a section belongs to the section's project
        project_id = task.project_id
        if task.section_id:
            section = _get_section_or_404(db, task.section_id)
            if project_id and project_id != section.project_id:
                raise HTTPException(status_code=422, detail="The section belongs to another project")
            project_id = section.project_id

        created = _new_task(db, task, project_id, task.section_id, current_user)
        return _task_response(db, _get_task_or_404(db, created.id))

    return idempotency.run(db, idempotency_key, "tasks.create", task, 201, create)


@router.post("/batch", response_model=list[TaskResponse], status_code=201)
@agent_access(AGENT_WRITE)
def create_tasks(
    batch: TaskBatchCreate,
    idempotency_key: Optional[str] = IDEMPOTENCY_KEY,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create several tasks in one project, in the order given: all of them, or none.

    An item names its section by id or by name. A name the project does not
    have is an error, unless `create_missing_sections` is set: then the
    section is created at the end of the project, in the same transaction.
    """
    def create() -> list[TaskResponse]:
        sections: list[Section] = []
        if batch.project_id:
            # Locked: a section of this name is not created by another batch at the same moment
            if not db.query(Project).filter(Project.id == batch.project_id).with_for_update().first():
                raise HTTPException(status_code=404, detail="Project not found")
            sections = db.query(Section).filter(Section.project_id == batch.project_id).order_by(Section.position).all()

        def section_named(name: str) -> Section:
            name = name.strip()
            matches = [section for section in sections if section.name.strip().casefold() == name.casefold()]
            if len(matches) > 1:
                raise HTTPException(status_code=422, detail={
                    "message": f"Several sections are named {name!r}; use section_id",
                    "sections": [{"id": section.id, "name": section.name} for section in matches],
                })
            if matches:
                return matches[0]
            if not batch.project_id:
                raise HTTPException(status_code=422, detail="The Inbox has no sections; give a project_id")
            if not batch.create_missing_sections:
                raise HTTPException(status_code=422, detail={
                    "message": f"The project has no section named {name!r}",
                    "sections": [{"id": section.id, "name": section.name} for section in sections],
                })
            section = Section(
                name=name, project_id=batch.project_id, collapsed=False, user_id=current_user.id,
                position=max((section.position for section in sections), default=-1) + 1,
            )
            db.add(section)
            db.flush()
            sections.append(section)
            return section

        created: list[Task] = []
        for index, item in enumerate(batch.tasks):
            try:
                section_id = None
                if item.section:
                    section_id = section_named(item.section).id
                elif item.section_id:
                    if not any(section.id == item.section_id for section in sections):
                        raise HTTPException(status_code=422, detail="The section is not in this project")
                    section_id = item.section_id
                created.append(_new_task(db, item, batch.project_id, section_id, current_user))
            except HTTPException as error:
                raise _batch_error(index, error.status_code, error.detail)

        return _task_responses(db, [task.id for task in created])

    return idempotency.run(db, idempotency_key, "tasks.batch", batch, 201, create)


@router.get("/{task_id}", response_model=TaskResponse)
@agent_access(AGENT_READ)
def get_task(task_id: str, db: Session = Depends(get_db)):
    """One task. A deleted one is returned too (`deleted: true`): it can be looked at and restored, nothing else."""
    return _task_response(db, _get_task_or_404(db, task_id))


@router.patch("/{task_id}", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def update_task(task_id: str, task_update: TaskUpdate, db: Session = Depends(get_db)):
    """Change the fields that are sent.

    With `expected_version`, the change is made only if the task is still at
    that version; otherwise the answer is 409 and `detail.task` is the task as
    it is now.
    """
    db_task = _lock_task(db, task_id)
    _require_version(db, db_task, task_update.expected_version)
    _apply_update(db, db_task, task_update)
    db.commit()

    return _task_response(db, _get_task_or_404(db, db_task.id))


def _apply_update(db: Session, db_task: Task, task_update: TaskUpdate) -> None:
    """Change the fields of a locked task that `task_update` carries. The caller commits."""
    task_id = db_task.id
    # Track if project changed for position updates
    old_project_id = db_task.project_id

    # Update fields - use model_fields_set to detect explicitly provided fields (including null)
    update_data = task_update.model_dump(exclude_unset=True)
    update_data.pop("expected_version", None)

    if 'title' in update_data and task_update.title is not None:
        db_task.title = task_update.title
    if 'description' in update_data:
        db_task.description = task_update.description
    # A due date and someday exclude each other. Sending due_date, even null, replaces
    # the whole schedule, so a client that only knows due_date can still clear someday.
    if 'due_date' in update_data:
        db_task.due_date = task_update.due_date
        db_task.someday = False
    if 'someday' in update_data and task_update.someday is not None:
        db_task.someday = task_update.someday
        if task_update.someday:
            db_task.due_date = None
    if 'priority' in update_data:
        db_task.priority = task_update.priority
    if 'duration' in update_data:
        db_task.duration = task_update.duration
    if 'status_id' in update_data:
        # A finished task has no state to be in
        db_task.status_id = None if db_task.completed else _status_or_422(db, task_update.status_id)
    if 'project_id' in update_data:
        # Validate project exists if not empty string or null
        if task_update.project_id and task_update.project_id != "":
            project = db.query(Project).filter(Project.id == task_update.project_id).first()
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            db_task.project_id = task_update.project_id
        else:
            db_task.project_id = None

    # A task in a section belongs to the section's project: choosing a section sets
    # the project, and changing the project alone takes the task out of its section.
    if update_data.get('section_id'):
        section = _get_section_or_404(db, task_update.section_id)
        if 'project_id' in update_data and db_task.project_id != section.project_id:
            raise HTTPException(status_code=422, detail="The section belongs to another project")
        db_task.project_id = section.project_id
        db_task.section_id = section.id
    elif 'section_id' in update_data or db_task.project_id != old_project_id:
        db_task.section_id = None

    # Handle project position changes
    new_project_id = db_task.project_id
    if old_project_id != new_project_id:
        # Remove old project position
        old_context_key = old_project_id if old_project_id else "inbox"
        db.query(TaskPosition).filter(
            TaskPosition.task_id == task_id,
            TaskPosition.context_type == "project",
            TaskPosition.context_key == old_context_key
        ).delete()

        # Create new project position
        _create_project_position(db, db_task)

    # Labels: the whole set, or a change of the set as it is now (read under the lock on the task)
    if db_task.project_id != old_project_id:
        _keep_available_labels(db, db_task)
    if task_update.label_ids is not None:
        db_task.labels = _labels_or_422(db, task_update.label_ids, db_task.project_id)
    elif task_update.labels_add is not None or task_update.labels_remove is not None:
        added = _labels_or_422(db, task_update.labels_add or [], db_task.project_id)
        removed = set(task_update.labels_remove or [])
        kept = [label for label in db_task.labels if label.id not in removed]
        db_task.labels = kept + [label for label in added if label.id not in removed and label not in kept]

    if update_data:
        touch(db, db_task)


@router.post("/batch-update", response_model=list[TaskResponse])
@agent_access(AGENT_WRITE)
def update_tasks(batch: TaskBatchUpdate, db: Session = Depends(get_db)):
    """Make the same change (schedule, priority, status, labels) to several tasks: to all of them, or to none.

    A task that does not exist or is deleted refuses the whole batch and says
    which one (`detail.index`). The answer is the tasks in the order given.
    Repeating the request changes nothing more, so it needs no idempotency key.
    """
    change = TaskUpdate(**batch.model_dump(exclude_unset=True, exclude={"task_ids"}))
    tasks = _lock_tasks(db, batch.task_ids)
    # A section alone moves tasks inside their project. For one task `section_id` also sets the
    # project; for many that would carry tasks of other projects along unnoticed.
    section = _get_section_or_404(db, batch.section_id) if batch.section_id and "project_id" not in batch.model_fields_set else None
    for index, task_id in enumerate(batch.task_ids):
        try:
            if section is not None and tasks[task_id].project_id != section.project_id:
                raise HTTPException(status_code=422, detail={
                    "message": "The task is in another project than the section; send project_id to move it there",
                    "task_id": task_id,
                })
            _apply_update(db, tasks[task_id], change)
        except HTTPException as error:
            db.rollback()
            raise _batch_error(index, error.status_code, error.detail)
    db.commit()
    return _task_responses(db, batch.task_ids)


@router.post("/batch-edit", response_model=list[TaskResponse])
@agent_access(AGENT_WRITE)
def edit_tasks(batch: TaskBatchEdit, db: Session = Depends(get_db)):
    """Give several tasks new titles or descriptions, each from the version it was read at: all of them, or none.

    If any of the tasks has changed since, nothing is saved: the answer is 409,
    and `detail.conflicts` lists those tasks as they are now (`index`, `task`),
    all of them at once, so the caller can merge and send the batch again.
    """
    tasks = _lock_tasks(db, [item.id for item in batch.tasks])
    conflicts = [
        {"index": index, "task": jsonable_encoder(_task_response(db, _get_task_or_404(db, item.id)))}
        for index, item in enumerate(batch.tasks) if tasks[item.id].version != item.expected_version
    ]
    if conflicts:
        db.rollback()
        raise HTTPException(status_code=409, detail={
            "message": f"{len(conflicts)} of {len(batch.tasks)} tasks were changed since you read them; nothing was saved",
            "conflicts": conflicts,
        })
    for item in batch.tasks:
        _apply_update(db, tasks[item.id], TaskUpdate(**item.model_dump(exclude_unset=True, exclude={"id", "expected_version"})))
    db.commit()
    return _task_responses(db, [item.id for item in batch.tasks])


@router.delete("/{task_id}", status_code=204)
@agent_access(AGENT_DELETE)
def delete_task(task_id: str, db: Session = Depends(get_db)):
    """Soft delete. Deleting a deleted task changes nothing."""
    db_task = _lock_task(db, task_id, deleted_too=True)
    if not db_task.deleted:
        db_task.deleted = True
        touch(db, db_task)
    db.commit()


@router.post("/{task_id}/restore", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def restore_task(task_id: str, db: Session = Depends(get_db)):
    """Bring a deleted task back to where it was.

    A task deleted with its project or section lost that reference then (the
    project or section is gone): it comes back in the Inbox, or in its project
    outside sections.
    """
    db_task = _lock_task(db, task_id, deleted_too=True)
    if db_task.deleted:
        db_task.deleted = False
        _create_project_position(db, db_task)
        touch(db, db_task)
    db.commit()
    return _task_response(db, _get_task_or_404(db, task_id))


@router.post("/{task_id}/complete", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def complete_task(
    task_id: str,
    body: TaskComplete | None = None,
    idempotency_key: Optional[str] = IDEMPOTENCY_KEY,
    db: Session = Depends(get_db),
):
    """Mark a task done. Completing a completed task changes nothing: it keeps the moment it was first done.

    `comment`: a closing note, added as a comment in the same transaction (to a
    task that was completed already as well). Completing is safe to repeat;
    adding the note is not, so a request with a comment should carry an
    `Idempotency-Key`: its repeat then adds nothing.
    """
    def complete() -> TaskResponse:
        db_task = _lock_task(db, task_id)
        if not db_task.completed:
            db_task.completed = True
            db_task.completed_at = utcnow()
            # "In progress", "Waiting" and the like are states of an open task
            db_task.status_id = None
            touch(db, db_task)
        if body is not None and body.comment:
            _add_comment(db, db_task, body.comment)
        db.flush()
        return _task_response(db, _get_task_or_404(db, task_id))

    return idempotency.run(db, idempotency_key, "tasks.complete", body, 200, complete, scope=task_id)


@router.post("/{task_id}/uncomplete", response_model=TaskResponse)
@agent_access(AGENT_WRITE)
def uncomplete_task(task_id: str, db: Session = Depends(get_db)):
    db_task = _lock_task(db, task_id)
    if db_task.completed:
        db_task.completed = False
        db_task.completed_at = None
        touch(db, db_task)
    db.commit()
    return _task_response(db, _get_task_or_404(db, task_id))
