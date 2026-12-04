from datetime import date, datetime
from pydantic import BaseModel, Field, field_validator, model_validator


class LabelBase(BaseModel):
    id: str
    name: str
    color: str


class TaskBase(BaseModel):
    title: str
    description: str | None = None
    due_date: date | None = None
    # Scheduled for "some day" instead of a date; cannot be combined with due_date
    someday: bool = False
    priority: int | None = None
    project_id: str | None = None
    # Section of the project; a task in a section always belongs to the section's project
    section_id: str | None = None
    duration: int | None = None  # estimated duration in minutes


# Estimated duration of a task, in minutes: up to 1000 hours
MAX_MINUTES = 60_000
# The column is TEXT: 65,535 bytes, not characters. Four-byte characters count four times.
MAX_DESCRIPTION_BYTES = 60_000
DESCRIPTION_PREVIEW_LENGTH = 140


def _one_schedule(task) -> None:
    if task.someday and task.due_date is not None:
        raise ValueError("A task is either due on a date or scheduled for someday, not both")


def _each_once(task_ids: list[str]) -> None:
    if len(set(task_ids)) != len(task_ids):
        raise ValueError("A task is named twice")


def _description_fits(value: str | None) -> str | None:
    if value is not None and len(value.encode("utf-8")) > MAX_DESCRIPTION_BYTES:
        raise ValueError(f"The description is longer than {MAX_DESCRIPTION_BYTES} bytes of UTF-8")
    return value


class TaskCreate(TaskBase):
    title: str = Field(min_length=1, max_length=500)
    priority: int | None = Field(default=None, ge=1, le=4)
    duration: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    label_ids: list[str] = []
    # One of the statuses of the space; most tasks have none
    status_id: str | None = None

    _description = field_validator("description")(_description_fits)

    @field_validator("project_id", "section_id")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        # "" means "no project", as it does in an update
        return value or None

    @model_validator(mode="after")
    def _one_schedule(self):
        _one_schedule(self)
        return self


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    due_date: date | None = None
    someday: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=4)
    project_id: str | None = None
    section_id: str | None = None
    duration: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    # One of the statuses of the space; null takes the status away
    status_id: str | None = None
    # The whole set of labels...
    label_ids: list[str] | None = None
    # ...or a change of it, which does not lose a label someone else attached meanwhile
    labels_add: list[str] | None = None
    labels_remove: list[str] | None = None
    # The version of the task this edit was made from. If the task has moved on
    # the answer is 409 with the task as it is now, and nothing is changed.
    expected_version: int | None = Field(default=None, ge=1)

    _description = field_validator("description")(_description_fits)

    @model_validator(mode="after")
    def _one_schedule(self):
        _one_schedule(self)
        return self

    @model_validator(mode="after")
    def _labels_one_way(self):
        if self.label_ids is not None and (self.labels_add is not None or self.labels_remove is not None):
            raise ValueError("Send label_ids (the whole set) or labels_add / labels_remove (a change), not both")
        return self


class Actor(BaseModel):
    """Who created or changed something: a person or an agent."""

    type: str  # "user" or "agent"
    # A user id or an agent grant id; null for maintenance done on the server
    id: str | None
    name: str | None


class TaskResponse(TaskBase):
    id: str
    # The space this row lives in
    space_id: str | None = None
    completed: bool
    completed_at: datetime | None
    deleted: bool
    created_at: datetime
    updated_at: datetime
    labels: list[LabelBase] = []
    status: LabelBase | None = None
    project_name: str | None = None
    section_name: str | None = None
    # Raised by every change of the task itself; send it back as `expected_version` when editing
    version: int = 1
    # None for tasks from before this was recorded
    created_by: Actor | None = None
    updated_by: Actor | None = None
    comment_count: int = 0


class TaskSummaryResponse(BaseModel):
    """A task without its description: for lists that are read in bulk."""

    id: str
    space_id: str | None = None
    title: str
    has_description: bool
    # The first characters of the description, on one line
    description_preview: str | None = None
    due_date: date | None = None
    someday: bool = False
    priority: int | None = None
    project_id: str | None = None
    project_name: str | None = None
    section_id: str | None = None
    section_name: str | None = None
    duration: int | None = None
    completed: bool
    completed_at: datetime | None
    deleted: bool
    created_at: datetime
    updated_at: datetime
    labels: list[LabelBase] = []
    # The status of an open task, if it was given one: id, name, color
    status: LabelBase | None = None
    version: int = 1
    updated_by: Actor | None = None
    comment_count: int = 0


class TaskSearchResult(TaskSummaryResponse):
    # The part of the description, or else of a comment, around the match; null when only the title matches
    snippet: str | None = None


class TaskBatchItem(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    due_date: date | None = None
    someday: bool = False
    priority: int | None = Field(default=None, ge=1, le=4)
    duration: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    label_ids: list[str] = []
    status_id: str | None = None
    # The section by id, or by name within the project (not both)
    section_id: str | None = None
    section: str | None = Field(default=None, min_length=1, max_length=255)

    _description = field_validator("description")(_description_fits)

    @model_validator(mode="after")
    def _checks(self):
        _one_schedule(self)
        if self.section_id and self.section:
            raise ValueError("Name the section by id or by name, not both")
        return self


MAX_BATCH = 50


class TaskBatchCreate(BaseModel):
    """Several tasks for one project, created together or not at all."""

    # The project of all the tasks; null is the Inbox (which has no sections)
    project_id: str | None = None
    # A section named by an item that the project does not have is created, at the end
    create_missing_sections: bool = False
    tasks: list[TaskBatchItem] = Field(min_length=1, max_length=MAX_BATCH)

    @field_validator("project_id")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return value or None


class TaskBatchUpdate(BaseModel):
    """The same change for several tasks, made together or not at all.

    Only what does not depend on the task: its place (project, section), schedule,
    priority, status and labels. Titles and descriptions are edited from a
    version each (`TaskBatchEdit`). Fields work as in `TaskUpdate`: only what
    is sent changes; `due_date` null removes the date, `project_id` null is the
    Inbox, `section_id` null takes the tasks out of their sections.
    """

    task_ids: list[str] = Field(min_length=1, max_length=MAX_BATCH)
    # Move the tasks: to a project (they go to the end of its list, in the order given, and leave
    # their sections), or with `section_id` alone to a section of the project they are all in
    project_id: str | None = None
    section_id: str | None = None
    due_date: date | None = None
    someday: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=4)
    status_id: str | None = None
    labels_add: list[str] | None = None
    labels_remove: list[str] | None = None

    @model_validator(mode="after")
    def _checks(self):
        _one_schedule(self)
        _each_once(self.task_ids)
        if not self.model_fields_set - {"task_ids"}:
            raise ValueError("Nothing to change: send at least one field besides task_ids")
        return self


class TaskTextEdit(BaseModel):
    """New texts of one task, written from the version of it that was read."""

    id: str
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None

    _description = field_validator("description")(_description_fits)

    @model_validator(mode="after")
    def _something(self):
        if not self.model_fields_set & {"title", "description"}:
            raise ValueError("Nothing to change: send a title or a description")
        return self


class TaskBatchEdit(BaseModel):
    """New titles and descriptions for several tasks, each from the version it was read at: all of them, or none."""

    tasks: list[TaskTextEdit] = Field(min_length=1, max_length=MAX_BATCH)

    @model_validator(mode="after")
    def _once_each(self):
        _each_once([item.id for item in self.tasks])
        return self


class TaskArrange(BaseModel):
    """Open tasks of one project and one section (or all outside sections), in the order they should stand in."""

    task_ids: list[str] = Field(min_length=2, max_length=200)

    @model_validator(mode="after")
    def _once_each(self):
        _each_once(self.task_ids)
        return self


class TaskMove(BaseModel):
    # Destination project; null is the inbox
    project_id: str | None = None
    # Destination section of that project; null is the part of the project outside sections
    section_id: str | None = None
    # Index among the open tasks of the destination (project + section), the moved task not counted
    index: int = Field(ge=0)
    # As in an update: move only if the task is still at this version (409 with the task otherwise).
    # For a caller that decided where to put the task from what it read a moment ago.
    expected_version: int | None = Field(default=None, ge=1)


class TaskTransfer(BaseModel):
    # The space to move the task to; the user must be a member of it
    space_id: str
    # Project of that space to put the task in; null is its Inbox
    project_id: str | None = None


class TaskPositionUpdate(BaseModel):
    context_type: str  # 'project' or 'ongoing'
    context_key: str
    new_position: int
