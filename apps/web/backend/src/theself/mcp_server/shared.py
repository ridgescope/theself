"""What the tools share: the kinds of tools, the types of their arguments, and how a task is said to an agent.

Every answer is compact JSON. A task in a list is a "short task": no
description (a preview instead), names instead of ids where a name is enough,
nothing that is empty. Times are ISO 8601 in UTC with a `Z`.
"""
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field

from ..config import settings
from ..schemas.task import MAX_MINUTES

# What a tool does to the data, for clients that decide by it whether to ask the person first
# (ChatGPT takes a tool without `readOnlyHint` for one that writes, and lets background work use
# only the ones that read). Nothing here reaches outside theself (`openWorldHint`).
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

MAX_TASKS_PER_CALL = 25
MAX_TASKS_READ = 25
END = 1_000_000  # an index past the end of any list: "at the bottom"

Space = Annotated[str | None, Field(description="Space name or id. Needed only when your access covers several spaces.")]
ReadSpace = Annotated[str | None, Field(description="Space name or id. Omit to read every space your access covers.")]
ID_PATTERN = r"^[A-Za-z0-9-]{1,64}$"
TaskId = Annotated[str, Field(description="Id of the task", pattern=ID_PATTERN)]
Key = Annotated[str | None, Field(description=(
    "Any string unique to this request. If you repeat the call with the same key (after a timeout, say) "
    "nothing is created twice. Kept for a day."
))]


class NewTask(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, description="Context, files, how to verify, the definition of done")
    section: str | None = Field(default=None, description="Section of the project, by name or id")
    priority: Literal[1, 2, 3, 4] | None = Field(default=None, description="1 is the most urgent, 4 the least")
    due_date: str | None = Field(default=None, description="YYYY-MM-DD: the day to work on it")
    someday: bool = Field(default=False, description="Planned, without a date")
    duration: int | None = Field(default=None, ge=1, le=MAX_MINUTES, description="Estimated work, in minutes")
    labels: list[str] = Field(default_factory=list, description="Label names or ids")
    status: str | None = Field(default=None, description="A status of the space, by name or id. Most new tasks need none.")


class TextEdit(BaseModel):
    task_id: str = Field(description="Id of the task", pattern=ID_PATTERN)
    expected_version: int = Field(description="The task's `version` as you read it")
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, description="The whole new description")


StatusChange = Annotated[str | None, Field(description='A status of the space, by name or id (the overview lists them); "none" removes the status')]


def _utc(value: str | None) -> str | None:
    """REST times are UTC without an offset; say so. To the second: nobody reads the rest."""
    if not value:
        return value
    if value.endswith("Z") or "+" in value[10:]:
        return value
    return value.split(".")[0] + "Z"


def _who(actor: dict | None) -> str | None:
    if not actor:
        return None
    name = actor.get("name") or actor.get("type")
    return f"{name} (agent)" if actor.get("type") == "agent" else name


def _project_url(space_id: str | None, project_id: str | None) -> str:
    """The web page of a project, or of the Inbox of a space."""
    view = f"&view=project-{project_id}" if project_id else ""
    return f"{settings.frontend_url}/?space={space_id}{view}"


def _task_url(task: dict) -> str:
    """The address of a task in the web app: the page it is listed on, with its card open.
    The web app builds the same one for "Copy link to task" (`lib/task-link.ts`)."""
    return f"{_project_url(task.get('space_id'), task.get('project_id'))}&task={task['id']}"


def _drop_empty(fields: dict) -> dict:
    return {key: value for key, value in fields.items() if value not in (None, "", [], False, 0) or key in ("version", "completed")}


def short_task(
    task: dict, *, placed: bool = True, link: bool = False, spaces: dict[str, str] | None = None, preview: bool = True,
) -> dict:
    """A task for a list. `placed`: with its project and section (omitted inside a board, where they are given once).
    `spaces`: names of spaces by id, when the list spans several: each task then says which one it is in.
    `preview`: with the beginning of its description (a third of a board's size, when the tasks have descriptions)."""
    fields = {
        "id": task["id"],
        "title": task["title"],
        "space": (spaces or {}).get(task.get("space_id")),
        "project": (task.get("project_name") or "Inbox") if placed else None,
        "section": task.get("section_name") if placed else None,
        "priority": task.get("priority"),
        "status": (task.get("status") or {}).get("name"),
        "due_date": task.get("due_date"),
        "someday": task.get("someday"),
        "labels": [label["name"] for label in task.get("labels", [])],
        "completed": bool(task.get("completed")),
        "deleted": task.get("deleted"),
        "version": task.get("version"),
        "updated_at": _utc(task.get("updated_at")),
        # on a board the place is given once and the last editor is left out: a board is read whole, and often
        "updated_by": _who(task.get("updated_by")) if placed else None,
        "description_preview": task.get("description_preview") if preview else None,
        "comments": task.get("comment_count"),
        "web_url": _task_url(task) if link else None,
    }
    if preview and "has_description" not in task and task.get("description"):
        # a full task from the API: say that there is a description without repeating it
        text = " ".join(task["description"].split())
        fields["description_preview"] = text[:140] + ("…" if len(text) > 140 else "")
    return _drop_empty(fields)


def full_task(task: dict, comments: list[dict]) -> dict:
    # the description itself and the comments follow: no preview, no count of them
    fields = short_task(task, link=True, preview=False)
    fields.pop("comments", None)
    return {
        **fields,
        "description": task.get("description") or "",
        "duration_minutes": task.get("duration"),
        "created_at": _utc(task.get("created_at")),
        "created_by": _who(task.get("created_by")),
        "completed_at": _utc(task.get("completed_at")),
        "comments": [
            {"id": comment["id"], "by": _who(comment["author"]), "at": _utc(comment["created_at"]), "body": comment["body"]}
            for comment in comments
        ],
    }


def _schedule(due_date: str | None, someday: bool | None) -> dict:
    """Both fields, always: the API reads a due date as the whole schedule, and one without the other could undo it."""
    if due_date is None and someday is None:
        return {}
    if due_date in ("", "none"):
        return {"due_date": None, "someday": bool(someday)}
    if due_date is not None:
        return {"due_date": due_date, "someday": False}
    return {"due_date": None, "someday": bool(someday)}


def _key_header(idempotency_key: str | None) -> dict | None:
    """Passed on whenever one was given, an empty one too: the API refuses that, where dropping it would
    silently turn the protection off."""
    return {"Idempotency-Key": idempotency_key} if idempotency_key is not None else None


async def _resolving(idempotency_key: str | None, lookups):
    """Run the name lookups of a call that carries a key.

    The lookups come before the API can recognize a repeat. If a name stopped resolving since the
    first attempt (something was renamed), the repeat cannot be matched to it: say so, so that the
    agent checks whether the first attempt went through before trying under new names.
    """
    try:
        return await lookups()
    except ToolError as error:
        if idempotency_key is None:
            raise
        raise ToolError(
            f"{error}. If this repeats a call that may already have gone through, look for its result "
            "(search_tasks, get_task) before calling again: a name it used may have been changed since."
        )
