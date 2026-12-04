"""The tools that read: the overview, a board, lists, search, whole tasks."""
from datetime import timedelta
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..timeutil import today as today_in, zone
from .api import Api, compact
from .resolve import ALL_SPACES, INBOX, label_ids, labels_for, project_of, section_of, space_of, spaces_to_read, status_id_of
from .shared import (
    READ, MAX_TASKS_READ, Space, ReadSpace, TaskId, _project_url, _drop_empty, short_task, full_task,
)


def register(tool, api: Api) -> None:
    async def _status_filter(space_id: str, status: str) -> str:
        """The `status_id` filter of the listings for what an agent says: "any", "none", or a status by name or id."""
        word = status.strip().casefold()
        return word if word in ("any", "none") else await status_id_of(api, space_id, status)

    @tool(READ)
    async def get_workspace_overview(space: Space = None) -> str:
        """Where things are: your access, the spaces it covers, and in each the projects (with the number of open
        tasks, their sections and their own labels), the size of the Inbox, the labels of the space, and the
        statuses a task can be given. Start here."""
        access = await api.get("/auth/agent")
        spaces = [await space_of(api, space)] if space else await api.get("/spaces")
        result = []
        for item in spaces:
            projects = await api.get("/projects", space=item["id"])
            sections: dict[str, list[str]] = {}
            for section in await api.get("/sections", space=item["id"]):
                sections.setdefault(section["project_id"], []).append(section["name"])
            inbox = await api.call("GET", "/tasks/summary", space=item["id"], params={"project_id": INBOX, "completed": False, "limit": 1})
            labels = await labels_for(api, item["id"])

            def describe(project: dict) -> dict:
                return _drop_empty({
                    "id": project["id"], "name": project["name"], "open_tasks": project["task_count"],
                    "sections": sections.get(project["id"], []),
                    # its own labels; its tasks can also take those of the space and of the project above
                    "labels": [label["name"] for label in labels if label.get("project_id") == project["id"]],
                    "subprojects": [describe(child) for child in projects if child.get("parent_id") == project["id"]],
                })

            ids = {project["id"] for project in projects}
            result.append({
                "id": item["id"], "name": item["name"], "kind": item["kind"],
                "inbox_open_tasks": int(inbox.headers.get("X-Total-Count", 0)),
                "projects": [describe(project) for project in projects if project.get("parent_id") not in ids],
                "labels": [label["name"] for label in labels if not label.get("project_id")],
                "statuses": [status["name"] for status in await api.get("/statuses", space=item["id"])],
                "web_url": _project_url(item["id"], None),
            })
        rights = "read" + (", write" if access["can_write"] else "") + (", delete" if access["can_delete"] else "")
        return compact({"access": {"name": access["name"], "rights": rights}, "spaces": result})

    @tool(READ)
    async def get_project_board(
        project: Annotated[str, Field(description='Project name or id; "inbox" for the Inbox')],
        space: Space = None,
        section: Annotated[str | None, Field(description='Only this section (name or id); "none" for tasks outside sections')] = None,
        priority: Literal[1, 2, 3, 4] | None = None,
        status: Annotated[str | None, Field(description='Only tasks with this status (name or id); "any" for every task that has a status, "none" for those without')] = None,
        label: Annotated[str | None, Field(description="Only tasks with this label (name or id)")] = None,
        exclude_label: Annotated[str | None, Field(description="Only tasks without this label (name or id); can be used together with `label`")] = None,
        updated_since: Annotated[str | None, Field(description="ISO 8601 moment: only tasks changed or commented on since then")] = None,
        include_completed: bool = False,
        include_subprojects: bool = False,
        include_preview: Annotated[bool, Field(description=(
            "With the first words of each description. Turn it off for a large board when the titles are enough: "
            "the answer is then about a third smaller."
        ))] = True,
        limit: Annotated[int, Field(ge=1, le=200)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> str:
        """A project as a board: its sections in order, each with its tasks in order, then the tasks outside
        sections. Tasks are short (no descriptions, a preview at most); use get_task for one in full. With a
        filter (section, priority, status, label, exclude_label, updated_since) only the matching tasks are in it."""
        where = await space_of(api, space)
        found = await project_of(api, where["id"], project)
        project_id = found["id"] if found else None
        sections = await api.get("/sections", space=where["id"], params={"project_id": project_id}) if project_id else []
        params: dict = {
            "project_id": project_id or INBOX, "limit": limit, "offset": offset, "priority": priority,
            "include_subprojects": True if include_subprojects and project_id else None,
            "completed": None if include_completed else False,
        }
        if section is not None:
            params["section_id"] = "none" if section == "none" else (await section_of(api, where["id"], project_id, section))["id"]
        if status is not None:
            params["status_id"] = await _status_filter(where["id"], status)
        if label:
            params["label_id"] = (await label_ids(api, where["id"], [label], project_id or INBOX))[0]
        if exclude_label:
            params["exclude_label_id"] = (await label_ids(api, where["id"], [exclude_label], project_id or INBOX))[0]
        if updated_since:
            params["updated_since"] = updated_since
        page = await api.call("GET", "/tasks/summary", space=where["id"], params=params)
        tasks = page.json()

        def short(task: dict, placed: bool = False) -> dict:
            return short_task(task, placed=placed, preview=include_preview)

        own = [task for task in tasks if task.get("project_id") == project_id]
        board: dict = {
            "project": _drop_empty({
                "id": project_id, "name": found["name"] if found else "Inbox",
                # what the project is about, as its people wrote it down: read it before working here
                "description": found.get("description") if found else None,
                "web_url": _project_url(where["id"], project_id),
            }),
            # what a task here can be labelled with: the space's labels, this project's and those of the project above
            "labels": [label["name"] for label in await labels_for(api, where["id"], project_id or INBOX)],
            "total": int(page.headers.get("X-Total-Count", len(tasks))), "shown": len(tasks), "offset": offset,
            # every section, also an empty one: a board shows its stages. With a filter: the one asked for.
            "sections": [
                {"id": item["id"], "name": item["name"],
                 "tasks": [short(task) for task in own if task.get("section_id") == item["id"]]}
                for item in sections
                if section is None or item["id"] == params.get("section_id")
            ],
            "no_section": [short(task) for task in own if not task.get("section_id")],
        }
        others = [task for task in tasks if task.get("project_id") != project_id]
        if others:
            board["subprojects"] = [short(task, placed=True) for task in others]
        return compact({key: value for key, value in board.items() if value != [] or key == "sections"})

    @tool(READ)
    async def list_tasks(
        view: Annotated[Literal["inbox", "today", "overdue", "upcoming", "no_date", "all"], Field(description=(
            "inbox: open tasks without a project. today: due today. overdue: past due. upcoming: due after today. "
            "no_date: open tasks with no date. all: no such filter (combine with the others)."
        ))] = "all",
        space: ReadSpace = None,
        project: Annotated[str | None, Field(description="Only the tasks of this project (name or id), as a flat list in the view's order")] = None,
        include_subprojects: Annotated[bool, Field(description="With `project`: the tasks of its subprojects too")] = False,
        updated_since: Annotated[str | None, Field(description="ISO 8601 moment: only tasks changed or commented on since then")] = None,
        priority: Literal[1, 2, 3, 4] | None = None,
        label: Annotated[str | None, Field(description="Only tasks with this label (name or id)")] = None,
        exclude_label: Annotated[str | None, Field(description="Only tasks without this label (name or id); can be used together with `label`")] = None,
        status: Annotated[str | None, Field(description='Only tasks with this status (name or id); "any" for every task that has a status, "none" for those without')] = None,
        include_completed: bool = False,
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> str:
        """Tasks across projects, by a view; across spaces too when no space is named (each task then says its
        space). With `project`, the tasks of one project that fit the view (what is due today in it, say); for
        a project laid out by its sections use get_project_board; to find a task by words use search_tasks."""
        where, names = await spaces_to_read(api, space)
        named_status = status is not None and status.strip().casefold() not in ("any", "none")
        if where == ALL_SPACES and (offset or label or exclude_label or named_status or project):
            raise ToolError(
                "Pages (offset) and the project, label and status filters work in one space: pass `space`. Spaces: "
                + ", ".join(repr(name) for name in names.values())
            )
        if project is not None and view == "inbox":
            raise ToolError('The inbox view is the tasks without a project: leave `project` out, or use another view')
        params: dict = {"limit": limit, "offset": offset, "priority": priority, "updated_since": updated_since}
        found = await project_of(api, where, project) if project is not None else None
        if project is not None:
            # "inbox" as a project is the Inbox, as everywhere else
            params["project_id"] = found["id"] if found else INBOX
            params["include_subprojects"] = True if include_subprojects and found else None
        if view in ("today", "upcoming"):
            # The calendar day of the person the access belongs to, in their time zone
            today = today_in(zone((await api.get("/auth/me")).get("timezone")))
            params.update(
                {"due_date": today.isoformat()} if view == "today"
                else {"due_date_from": (today + timedelta(days=1)).isoformat()}
            )
        else:
            params.update({
                "inbox": {"project_id": INBOX},
                "overdue": {"overdue": True},
                "no_date": {"has_due_date": False},
                "all": {},
            }[view])
        if not include_completed:
            params["completed"] = False
        # A name means the label that project is offered, when one is named
        offered_to = (found["id"] if found else INBOX) if project is not None else None
        if label:
            params["label_id"] = (await label_ids(api, where, [label], offered_to))[0]
        if exclude_label:
            params["exclude_label_id"] = (await label_ids(api, where, [exclude_label], offered_to))[0]
        if status is not None:
            params["status_id"] = await _status_filter(where, status)
        if where == ALL_SPACES:
            params.pop("offset")
        page = await api.call("GET", "/tasks/summary", space=where, params=params)
        tasks = page.json()
        return compact({
            "total": int(page.headers.get("X-Total-Count", len(tasks))), "shown": len(tasks), "offset": offset,
            "tasks": [short_task(task, spaces=names) for task in tasks],
        })

    @tool(READ)
    async def search_tasks(
        query: Annotated[str, Field(min_length=1, description="Words to find in titles, descriptions and comments (as written, no wildcards)")],
        space: ReadSpace = None,
        project: Annotated[str | None, Field(description='Only this project (name or id); "inbox" for the Inbox')] = None,
        status: Literal["open", "completed", "all"] = "open",
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
    ) -> str:
        """Find tasks by text, the newest first; in every space of your access when no space is named (each
        task then says its space). Each comes with the part of its description or comment that matched. Do
        this before creating a task."""
        where, names = await spaces_to_read(api, space)
        params: dict = {"q": query, "limit": limit, "completed": {"open": False, "completed": True, "all": None}[status]}
        if project is not None:
            if where == ALL_SPACES:
                raise ToolError("A project is of one space: pass `space` with `project`. Spaces: " + ", ".join(repr(name) for name in names.values()))
            found = await project_of(api, where, project)
            params["project_id"] = found["id"] if found else INBOX
        tasks = await api.get("/search/summary", space=where, params=params)
        return compact({"shown": len(tasks), "tasks": [
            _drop_empty({**short_task(task, spaces=names), "match": task.get("snippet")}) for task in tasks
        ]})

    @tool(READ)
    async def get_task(
        task_ids: Annotated[list[TaskId], Field(min_length=1, max_length=MAX_TASKS_READ, description="Ids of the tasks")],
        space: Space = None,
    ) -> str:
        """Tasks in full: description, comments (oldest first), who created and last changed them, version."""
        where = await space_of(api, space)
        tasks = []
        for task_id in task_ids:
            task = await api.get(f"/tasks/{task_id}", space=where["id"])
            tasks.append(full_task(task, await api.get(f"/tasks/{task_id}/comments", space=where["id"])))
        return compact({"tasks": tasks})
