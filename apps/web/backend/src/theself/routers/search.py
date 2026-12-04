from typing import Iterator, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import exists, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from ..auth import AGENT_READ, agent_access, get_dbs
from ..models import Task, TaskComment
from ..params import strict_query
from ..schemas import TaskResponse, TaskSearchResult
from ..serializers import comment_counts, task_summary_fields, task_to_response

router = APIRouter(prefix="/api/v1/search", tags=["search"])

SEARCH_LIMIT = 50
MAX_SEARCH_LIMIT = 200
SNIPPET_RADIUS = 60


class SearchQuery:
    """What to look for, shared by `GET /search` and `GET /search/summary`."""

    def __init__(
        self,
        q: str = Query(..., min_length=1, description="Text to find in titles, descriptions and comments; case-insensitive, no wildcards"),
        project_id: Optional[str] = Query(None, description="Only this project. Use 'inbox' for tasks with no project."),
        completed: Optional[bool] = Query(None, description="Only completed, or only open tasks"),
        limit: int = Query(SEARCH_LIMIT, ge=1, le=MAX_SEARCH_LIMIT, description="At most this many, the newest first"),
    ):
        self.q, self.project_id, self.completed, self.limit = q, project_id, completed, limit

    @property
    def pattern(self) -> str:
        # The text is searched for as it is: % and _ are not wildcards
        return "%" + self.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    def tasks(self, db: Session) -> list[Task]:
        pattern = self.pattern
        query = db.query(Task).options(
            selectinload(Task.labels), joinedload(Task.project), joinedload(Task.section)
        ).filter(
            or_(
                Task.title.ilike(pattern, escape="\\"),
                Task.description.ilike(pattern, escape="\\"),
                # EXISTS, not a join: a task with several matching comments is still one result
                exists().where(TaskComment.task_id == Task.id, TaskComment.body.ilike(pattern, escape="\\")),
            ),
            Task.deleted == False,
        )
        if self.project_id == "inbox":
            query = query.filter(Task.project_id.is_(None))
        elif self.project_id is not None:
            query = query.filter(Task.project_id == self.project_id)
        if self.completed is not None:
            query = query.filter(Task.completed == self.completed)
        return query.order_by(Task.created_at.desc(), Task.id).limit(self.limit).all()

    def newest(self, found: list[tuple]) -> list:
        """Over several spaces: the newest `limit` of them all."""
        found.sort(key=lambda item: item[0], reverse=True)
        return [response for _created, response in found[:self.limit]]

    def matching_comments(self, db: Session, task_ids: list[str]) -> dict[str, str]:
        """For each of the tasks that has one: its first comment that matches."""
        if not task_ids:
            return {}
        # One per task, chosen by the database: a task with a long history of
        # matching comments must not have all of their texts read for one snippet
        ranked = db.query(
            TaskComment.task_id, TaskComment.body,
            func.row_number().over(
                partition_by=TaskComment.task_id, order_by=(TaskComment.created_at, TaskComment.id)
            ).label("place"),
        ).filter(
            TaskComment.task_id.in_(task_ids), TaskComment.body.ilike(self.pattern, escape="\\")
        ).subquery()
        return dict(db.query(ranked.c.task_id, ranked.c.body).filter(ranked.c.place == 1).all())

    def snippet(self, text: str | None) -> str | None:
        """The part of a text around the match; None when it does not match."""
        text = " ".join((text or "").split())
        at = text.casefold().find(" ".join(self.q.split()).casefold())
        if at < 0:
            return None
        start, end = max(0, at - SNIPPET_RADIUS), min(len(text), at + len(self.q) + SNIPPET_RADIUS)
        return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


@router.get("", response_model=list[TaskResponse], dependencies=[Depends(strict_query)])
@agent_access(AGENT_READ)
def search_tasks(
    search: SearchQuery = Depends(),
    dbs: Iterator[Session] = Depends(get_dbs)
):
    """Search tasks by title, description and comments, the newest first."""
    found: list[tuple] = []
    for db in dbs:
        tasks = search.tasks(db)
        ids = [task.id for task in tasks]
        comments = comment_counts(db, ids)
        # Serialized here: the session of this space is closed before the next one opens
        found.extend(
            (task.created_at, task_to_response(task, comments.get(task.id, 0))) for task in tasks
        )
    return search.newest(found)


@router.get("/summary", response_model=list[TaskSearchResult], dependencies=[Depends(strict_query)])
@agent_access(AGENT_READ)
def search_task_summaries(
    search: SearchQuery = Depends(),
    dbs: Iterator[Session] = Depends(get_dbs)
):
    """The same search, answered without descriptions: each task with the part of its description that matched."""
    found: list[tuple] = []
    for db in dbs:
        tasks = search.tasks(db)
        ids = [task.id for task in tasks]
        counts, in_comments = comment_counts(db, ids), search.matching_comments(db, ids)
        found.extend((task.created_at, TaskSearchResult(
            **task_summary_fields(task, counts.get(task.id, 0)),
            snippet=search.snippet(task.description) or search.snippet(in_comments.get(task.id)),
        )) for task in tasks)
    return search.newest(found)
