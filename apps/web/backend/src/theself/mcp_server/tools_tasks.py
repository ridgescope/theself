"""The tools that change tasks: creating, editing, ordering, commenting, moving, completing, deleting."""
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..schemas.task import MAX_MINUTES
from .api import Api, Conflict, Conflicts, compact
from .resolve import INBOX, label_ids, project_of, section_of, sections_of, space_of, status_id_of
from .shared import (
    WRITE, DELETE, MAX_TASKS_PER_CALL, END, Space, ID_PATTERN, TaskId, Key, NewTask, TextEdit, StatusChange, _project_url, _task_url, _drop_empty, short_task, full_task, _schedule, _key_header, _resolving,
)


def register(tool, api: Api) -> None:
    @tool(WRITE)
    async def create_tasks(
        tasks: Annotated[list[NewTask], Field(min_length=1, max_length=MAX_TASKS_PER_CALL)],
        project: Annotated[str | None, Field(description='Project of all the tasks (name or id); omit or "inbox" for the Inbox')] = None,
        space: Space = None,
        create_missing_sections: Annotated[bool, Field(description="Create a section a task names if the project lacks it. Only when asked to set sections up.")] = False,
        idempotency_key: Key = None,
    ) -> str:
        """Create one or several tasks in one project: all of them, or none. Search first: the task may exist."""
        where = await space_of(api, space)

        async def lookups():
            found = await project_of(api, where["id"], project)
            known_labels = sorted({name for task in tasks for name in task.labels})
            ids = dict(zip(known_labels, await label_ids(api, where["id"], known_labels, found["id"] if found else INBOX) or []))
            for name in {task.status for task in tasks if task.status}:
                ids[("status", name)] = await status_id_of(api, where["id"], name)
            # A section may be given by its id; the API tells an id from a name by the field it is in
            wanted = {task.section for task in tasks if task.section}
            section_ids = {item["id"] for item in await sections_of(api, where["id"], found["id"])} & wanted if found and wanted else set()
            return found, ids, section_ids

        found, ids, section_ids = await _resolving(idempotency_key, lookups)
        body = {
            "project_id": found["id"] if found else None,
            "create_missing_sections": create_missing_sections,
            "tasks": [{
                "title": task.title, "description": task.description, "priority": task.priority,
                "due_date": task.due_date, "someday": task.someday,
                "duration": task.duration,
                **({"section_id": task.section} if task.section in section_ids else {"section": task.section}),
                "label_ids": [ids[name] for name in task.labels],
                "status_id": ids[("status", task.status)] if task.status else None,
            } for task in tasks],
        }
        created = await api.post("/tasks/batch", space=where["id"], json=body, headers=_key_header(idempotency_key))
        answer: dict = {"created": [
            _drop_empty({
                "id": task["id"], "title": task["title"], "section": task.get("section_name"), "version": task["version"],
                # the address of the task itself: what to give the person, without another call for it
                "web_url": _task_url(task),
            })
            for task in created
        ]}
        if len(created) > 1:
            # for "here they all are"; one task has its own address above, and a second one would be the wrong one to pass on
            answer["project_url"] = _project_url(where["id"], found["id"] if found else None)
        return compact(answer)

    @tool(WRITE)
    async def update_task(
        task_id: TaskId,
        expected_version: Annotated[int | None, Field(description="The task's `version` as you last read it. Required to change the title or the description.")] = None,
        title: str | None = None,
        description: Annotated[str | None, Field(description="The whole new description. Progress belongs in comments, not here.")] = None,
        priority: Annotated[Literal[0, 1, 2, 3, 4] | None, Field(description="1 is the most urgent; 0 removes the priority")] = None,
        due_date: Annotated[str | None, Field(description='YYYY-MM-DD; "none" removes the date')] = None,
        someday: Annotated[bool | None, Field(description="Planned, without a date (removes the date)")] = None,
        duration: Annotated[int | None, Field(ge=0, le=MAX_MINUTES, description="Estimated work, in minutes; 0 removes it")] = None,
        status: StatusChange = None,
        labels_add: Annotated[list[str] | None, Field(description="Label names or ids to attach")] = None,
        labels_remove: Annotated[list[str] | None, Field(description="Label names or ids to detach")] = None,
        space: Space = None,
    ) -> str:
        """Change fields of a task; only what you pass changes. To move it use move_task, to finish it
        complete_task. If the task changed since `expected_version`, nothing is saved and you get the task as
        it is now: merge your change into it and try again with its version."""
        if (title is not None or description is not None) and expected_version is None:
            raise ToolError("Changing the title or the description needs expected_version: read the task (get_task) and pass its version")
        where = await space_of(api, space)
        body: dict = {"expected_version": expected_version, **_schedule(due_date, someday)}
        if title is not None:
            body["title"] = title
        if description is not None:
            body["description"] = description
        if priority is not None:
            body["priority"] = priority or None
        if duration is not None:
            body["duration"] = duration or None
        if status is not None:
            body["status_id"] = await status_id_of(api, where["id"], status)
        if labels_add or labels_remove:
            # A name means the label the task's project is offered: two projects may use the same name
            project_id = (await api.get(f"/tasks/{task_id}", space=where["id"])).get("project_id") or INBOX
        if labels_add is not None:
            body["labels_add"] = await label_ids(api, where["id"], labels_add, project_id if labels_add else None)
        if labels_remove is not None:
            body["labels_remove"] = await label_ids(api, where["id"], labels_remove, project_id if labels_remove else None)
        if len(body) == 1:
            raise ToolError("Nothing to change: pass at least one field")
        try:
            task = await api.patch(f"/tasks/{task_id}", space=where["id"], json={k: v for k, v in body.items() if k != "expected_version" or v is not None})
        except Conflict as conflict:
            current = conflict.task
            raise ToolError(
                f"Not saved: {conflict}. The task is now at version {current['version']}. Merge your change into "
                f"its current state and call again with expected_version={current['version']}. Current task: "
                + compact(full_task(current, []) | {"comments": f"{current.get('comment_count', 0)} (get_task shows them)"})
            )
        return compact(short_task(task, link=True))

    @tool(WRITE)
    async def update_tasks(
        task_ids: Annotated[list[TaskId], Field(min_length=1, max_length=MAX_TASKS_PER_CALL, description="Ids of the tasks, all in one space")],
        due_date: Annotated[str | None, Field(description='YYYY-MM-DD; "none" removes the date')] = None,
        someday: Annotated[bool | None, Field(description="Planned, without a date (removes the date)")] = None,
        priority: Annotated[Literal[0, 1, 2, 3, 4] | None, Field(description="1 is the most urgent; 0 removes the priority")] = None,
        status: StatusChange = None,
        project: Annotated[str | None, Field(description='Move the tasks to this project (name or id); "inbox" for the Inbox. They go to the end of its list, in the order given.')] = None,
        section: Annotated[str | None, Field(description=(
            'Move the tasks to this section (name or id) of `project`, or, without `project`, of the project they '
            'are all in; "none" takes them out of their sections'
        ))] = None,
        labels_add: Annotated[list[str] | None, Field(description="Label names or ids to attach (every task must be in a project that is offered them)")] = None,
        labels_remove: Annotated[list[str] | None, Field(description="Label names or ids to detach")] = None,
        space: Space = None,
    ) -> str:
        """Make the same change to several tasks in one call (up to 25): move them to a section or a project,
        reschedule them, set their priority or status, attach or detach labels. All of them change, or none
        does. Use it instead of calling update_task or move_task once per task. To set their order afterwards
        use reorder_tasks; to rewrite titles and descriptions, edit_tasks."""
        where = await space_of(api, space)
        body: dict = {**_schedule(due_date, someday)}
        destination = None
        if project is not None:
            found = await project_of(api, where["id"], project)
            destination = found["id"] if found else INBOX
            body["project_id"] = found["id"] if found else None
        if section is not None and section.strip().casefold() == "none":
            body["section_id"] = None
        elif section is not None:
            if destination is None:
                # The section of the project the tasks are in: taken from the first, and the API refuses the rest if they differ
                destination = (await api.get(f"/tasks/{task_ids[0]}", space=where["id"])).get("project_id") or INBOX
            body["section_id"] = (await section_of(api, where["id"], None if destination == INBOX else destination, section))["id"]
        if priority is not None:
            body["priority"] = priority or None
        if status is not None:
            body["status_id"] = await status_id_of(api, where["id"], status)
        if labels_add is not None:
            body["labels_add"] = await label_ids(api, where["id"], labels_add, destination)
        if labels_remove is not None:
            body["labels_remove"] = await label_ids(api, where["id"], labels_remove)
        if not body:
            raise ToolError("Nothing to change: pass at least one field besides task_ids")
        changed = await api.post("/tasks/batch-update", space=where["id"], json={"task_ids": task_ids, **body})
        return compact({"updated": len(changed), "tasks": [short_task(task) for task in changed]})

    @tool(WRITE)
    async def edit_tasks(
        edits: Annotated[list[TextEdit], Field(min_length=1, max_length=MAX_TASKS_PER_CALL, description="One per task: its id, the version you read, and the new title and/or description")],
        space: Space = None,
    ) -> str:
        """Rewrite the titles or descriptions of several tasks in one call (up to 25), each from the version
        you read it at (get_task). All are saved, or none: if any task changed since you read it, nothing is
        saved and you get those tasks as they are now; merge your change into each and send the batch again
        with their versions."""
        where = await space_of(api, space)
        body = [
            {"id": edit.task_id, "expected_version": edit.expected_version,
             **{key: value for key, value in (("title", edit.title), ("description", edit.description)) if value is not None}}
            for edit in edits
        ]
        if any(len(item) == 2 for item in body):
            raise ToolError("Every edit needs a title or a description")
        try:
            edited = await api.post("/tasks/batch-edit", space=where["id"], json={"tasks": body})
        except Conflicts as refused:
            raise ToolError(
                f"Not saved: {refused}. Merge your change into the current state of each and send all the edits "
                "again with these versions. Current tasks: "
                + compact([
                    {key: value for key, value in full_task(conflict["task"], []).items() if key != "comments"}
                    for conflict in refused.conflicts
                ])
            )
        return compact({"edited": len(edited), "tasks": [
            {"id": task["id"], "title": task["title"], "version": task["version"]} for task in edited
        ]})

    @tool(WRITE)
    async def reorder_tasks(
        task_ids: Annotated[list[TaskId], Field(min_length=2, max_length=200, description=(
            "Open tasks of one section (or tasks of one project outside sections), in the order they should stand in"
        ))],
        space: Space = None,
    ) -> str:
        """Put the tasks of a section in order, in one call. Name all of its open tasks to sort the section,
        or only some: those take, among themselves, the places they already hold, and the rest stay put. To
        move a task to another section or project use move_task or update_tasks first."""
        where = await space_of(api, space)
        arranged = await api.post("/tasks/arrange", space=where["id"], json={"task_ids": task_ids})
        return compact({"order": [{"id": task["id"], "title": task["title"]} for task in arranged]})

    @tool(WRITE)
    async def add_comment(
        task_id: TaskId,
        body: Annotated[str, Field(min_length=1, description="What was done, what was found, a question. Plain text; links are fine.")],
        set_section: Annotated[str | None, Field(description="Also move the task to this section of its project (name or id), e.g. to the next stage")] = None,
        set_status: Annotated[str | None, Field(description="Also give the task this status of the space (name or id), e.g. Waiting when the comment asks the person something")] = None,
        space: Space = None,
        idempotency_key: Key = None,
    ) -> str:
        """Comment on a task: this is where progress is reported. With set_section the task moves to that
        section, and with set_status it gets that status, in the same step."""
        where = await space_of(api, space)
        request: dict = {"body": body}
        if set_status is not None:
            status_id = await _resolving(idempotency_key, lambda: status_id_of(api, where["id"], set_status))
            if status_id is None:
                raise ToolError('set_status gives a status; to remove one use update_task with status="none"')
            request["set_status_id"] = status_id
        if set_section is not None:
            async def lookups():
                task = await api.get(f"/tasks/{task_id}", space=where["id"])
                return (await section_of(api, where["id"], task.get("project_id"), set_section))["id"]
            request["set_section_id"] = await _resolving(idempotency_key, lookups)
        created = await api.post(f"/tasks/{task_id}/comments", space=where["id"], json=request, headers=_key_header(idempotency_key))
        task = created["task"]
        return compact(_drop_empty({
            "comment_id": created["id"], "task_id": task["id"], "section": task.get("section_name"),
            "status": (task.get("status") or {}).get("name"),
            "version": task["version"], "comments": task.get("comment_count"),
            "web_url": _task_url(task),
        }))

    @tool(WRITE)
    async def edit_comment(
        task_id: TaskId,
        comment_id: Annotated[str, Field(description="Id of the comment (get_task lists a task's comments with their ids)", pattern=ID_PATTERN)],
        body: Annotated[str, Field(min_length=1, description="The whole new text of the comment")],
        space: Space = None,
    ) -> str:
        """Replace the text of a comment you wrote: to correct it, not to report something new (that is a new
        comment). Only your own comments can be changed."""
        where = await space_of(api, space)
        comment = await api.patch(f"/tasks/{task_id}/comments/{comment_id}", space=where["id"], json={"body": body})
        return compact({"comment_id": comment["id"], "task_id": task_id, "edited": True})

    @tool(DELETE)
    async def delete_comment(
        task_id: TaskId,
        comment_id: Annotated[str, Field(description="Id of the comment (get_task lists a task's comments with their ids)", pattern=ID_PATTERN)],
        space: Space = None,
    ) -> str:
        """Delete a comment you wrote, for good: one added by mistake or to the wrong task. Only your own
        comments can be deleted."""
        where = await space_of(api, space)
        await api.delete(f"/tasks/{task_id}/comments/{comment_id}", space=where["id"])
        return compact({"comment_id": comment_id, "task_id": task_id, "deleted": True})

    @tool(WRITE)
    async def move_task(
        task_id: TaskId,
        project: Annotated[str | None, Field(description='Destination project (name or id); "inbox" for the Inbox. Omit to stay in the task\'s project.')] = None,
        section: Annotated[str | None, Field(description='Destination section (name or id); "none" for outside sections. Omit to stay in the section when the project does not change.')] = None,
        position: Annotated[Literal["top", "bottom"] | int, Field(description='Place among the open tasks there: "top", "bottom", or an index from 0')] = "bottom",
        space: Space = None,
    ) -> str:
        """Put a task into a project and section, at a place in the list."""
        where = await space_of(api, space)
        index = 0 if position == "top" else END if position == "bottom" else max(0, int(position))
        # What is not named stays as it is, and "as it is" is read a moment before the move. The move
        # says which version it was decided from: if someone moved the task in between, it is decided again.
        for attempt in range(3):
            task = await api.get(f"/tasks/{task_id}", space=where["id"])
            if project is None:
                project_id = task.get("project_id")
            else:
                found = await project_of(api, where["id"], project)
                project_id = found["id"] if found else None
            if section == "none":
                section_id = None
            elif section is not None:
                section_id = (await section_of(api, where["id"], project_id, section))["id"]
            else:
                section_id = task.get("section_id") if project_id == task.get("project_id") else None
            try:
                moved = await api.post(f"/tasks/{task_id}/move", space=where["id"], json={
                    "project_id": project_id, "section_id": section_id, "index": index, "expected_version": task["version"],
                })
                return compact(short_task(moved, link=True))
            except Conflict:
                if attempt == 2:
                    raise ToolError("The task keeps changing while it is being moved; read it (get_task) and try again")
        raise AssertionError("unreachable")

    @tool(WRITE)
    async def complete_task(
        task_id: TaskId,
        comment: Annotated[str | None, Field(description="A closing note: what was done and where to look. Saved as a comment in the same step.")] = None,
        space: Space = None,
        idempotency_key: Key = None,
    ) -> str:
        """Mark a task done, optionally with a closing note. Pass idempotency_key with a note, so that a
        repeated call does not add it twice."""
        where = await space_of(api, space)
        task = await api.post(
            f"/tasks/{task_id}/complete", space=where["id"], json={"comment": comment} if comment else None,
            headers=_key_header(idempotency_key),
        )
        return compact(short_task(task, link=True))

    @tool(WRITE)
    async def reopen_task(task_id: TaskId, space: Space = None) -> str:
        """Mark a completed task as not done."""
        where = await space_of(api, space)
        return compact(short_task(await api.post(f"/tasks/{task_id}/uncomplete", space=where["id"]), link=True))


def register_removal(tool, api: Api) -> None:
    @tool(DELETE)
    async def delete_task(task_id: TaskId, space: Space = None) -> str:
        """Delete a task (it can be restored with restore_task). Only on an explicit request of the person."""
        where = await space_of(api, space)
        await api.delete(f"/tasks/{task_id}", space=where["id"])
        return compact({"id": task_id, "deleted": True})

    @tool(WRITE)
    async def restore_task(task_id: TaskId, space: Space = None) -> str:
        """Bring a deleted task back. It returns to its project; if that was deleted with it, to the Inbox."""
        where = await space_of(api, space)
        return compact(short_task(await api.post(f"/tasks/{task_id}/restore", space=where["id"]), link=True))
