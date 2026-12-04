"""Model-to-response mapping shared by all routers."""

from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import Label, Project, Section, Task, TaskComment, task_labels
from .schemas.comment import CommentResponse
from .schemas import LabelResponse, ProjectResponse, SectionResponse, TaskResponse, TaskSummaryResponse
from .schemas.task import DESCRIPTION_PREVIEW_LENGTH, Actor, LabelBase
from .spaces import space_id_of


def _status(task: Task) -> LabelBase | None:
    return LabelBase(id=task.status.id, name=task.status.name, color=task.status.color) if task.status else None


def _actor(actor_type: str | None, actor_id: str | None, name: str | None) -> Actor | None:
    return Actor(type=actor_type, id=actor_id, name=name) if actor_type else None


def description_preview(description: str | None) -> str | None:
    """The beginning of a description on one line, cut at a word where possible."""
    text = " ".join((description or "").split())
    if len(text) <= DESCRIPTION_PREVIEW_LENGTH:
        return text or None
    cut = text[:DESCRIPTION_PREVIEW_LENGTH]
    return (cut[:cut.rfind(" ")] if " " in cut[DESCRIPTION_PREVIEW_LENGTH // 2:] else cut) + "…"


def comment_counts(db: Session, task_ids: list[str]) -> dict[str, int]:
    """Number of comments per task (tasks without any are absent)."""
    if not task_ids:
        return {}
    return dict(db.query(TaskComment.task_id, func.count(TaskComment.id)).filter(
        TaskComment.task_id.in_(task_ids)
    ).group_by(TaskComment.task_id).all())


def comment_to_response(comment: TaskComment) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        task_id=comment.task_id,
        space_id=space_id_of(comment),
        body=comment.body,
        author=Actor(type=comment.actor_type, id=comment.actor_id, name=comment.actor_name),
        created_at=comment.created_at,
        updated_at=comment.updated_at,
        # the two defaults are taken a moment apart: only a later change counts
        edited=(comment.updated_at - comment.created_at).total_seconds() > 1,
    )


def task_summary_fields(task: Task, comment_count: int = 0) -> dict:
    return dict(
        comment_count=comment_count,
        id=task.id,
        space_id=space_id_of(task),
        title=task.title,
        has_description=bool((task.description or "").strip()),
        description_preview=description_preview(task.description),
        due_date=task.due_date,
        someday=bool(task.someday),
        priority=task.priority,
        project_id=task.project_id,
        project_name=task.project.name if task.project else None,
        section_id=task.section_id,
        section_name=task.section.name if task.section else None,
        duration=task.duration,
        completed=bool(task.completed),
        completed_at=task.completed_at,
        deleted=bool(task.deleted),
        created_at=task.created_at,
        updated_at=task.updated_at,
        labels=[LabelBase(id=label.id, name=label.name, color=label.color) for label in task.labels],
        status=_status(task),
        version=task.version or 1,
        updated_by=_actor(task.updated_by_type, task.updated_by_id, task.updated_by_name),
    )


def task_to_summary(task: Task, comment_count: int = 0) -> TaskSummaryResponse:
    return TaskSummaryResponse(**task_summary_fields(task, comment_count))


def task_to_response(task: Task, comment_count: int = 0) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        space_id=space_id_of(task),
        title=task.title,
        description=task.description,
        due_date=task.due_date,
        someday=bool(task.someday),
        priority=task.priority,
        project_id=task.project_id,
        section_id=task.section_id,
        duration=task.duration,
        completed=task.completed,
        completed_at=task.completed_at,
        deleted=task.deleted,
        created_at=task.created_at,
        updated_at=task.updated_at,
        labels=[LabelBase(id=label.id, name=label.name, color=label.color) for label in task.labels],
        status=_status(task),
        project_name=task.project.name if task.project else None,
        section_name=task.section.name if task.section else None,
        version=task.version or 1,
        created_by=_actor(task.created_by_type, task.created_by_id, task.created_by_name),
        updated_by=_actor(task.updated_by_type, task.updated_by_id, task.updated_by_name),
        comment_count=comment_count,
    )


def open_task_counts_by_project(db: Session, project_ids: list[str]) -> dict[str, int]:
    """Number of open (not completed, not deleted) tasks per project."""
    if not project_ids:
        return {}
    rows = db.query(Task.project_id, func.count(Task.id)).filter(
        Task.project_id.in_(project_ids),
        Task.deleted == False,
        Task.completed == False,
    ).group_by(Task.project_id).all()
    return dict(rows)


def open_task_counts_by_label(db: Session, label_ids: list[str]) -> dict[str, int]:
    """Number of open (not completed, not deleted) tasks per label."""
    if not label_ids:
        return {}
    rows = db.query(task_labels.c.label_id, func.count(task_labels.c.task_id)).join(
        Task, Task.id == task_labels.c.task_id
    ).filter(
        task_labels.c.label_id.in_(label_ids),
        Task.deleted == False,
        Task.completed == False,
    ).group_by(task_labels.c.label_id).all()
    return dict(rows)


def project_to_response(project: Project, task_count: int = 0) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        space_id=space_id_of(project),
        name=project.name,
        parent_id=project.parent_id,
        description=project.description,
        position=project.position,
        task_count=task_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def label_to_response(label: Label, task_count: int = 0, project_name: str | None = None) -> LabelResponse:
    return LabelResponse(
        id=label.id,
        space_id=space_id_of(label),
        name=label.name,
        color=label.color,
        project_id=label.project_id,
        project_name=project_name,
        task_count=task_count,
        created_at=label.created_at,
        updated_at=label.updated_at,
    )


def section_to_response(section: Section) -> SectionResponse:
    return SectionResponse(
        id=section.id,
        space_id=space_id_of(section),
        name=section.name,
        project_id=section.project_id,
        position=section.position,
        collapsed=bool(section.collapsed),
        created_at=section.created_at,
        updated_at=section.updated_at,
    )
