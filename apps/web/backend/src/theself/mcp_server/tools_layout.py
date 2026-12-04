"""The tools that change how the work is laid out: sections, projects, labels."""
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .api import Api, compact
from .resolve import INBOX, label_ids, labels_for, pick_section, project_of, section_of, sections_of, space_of
from .shared import (
    WRITE, END, Space, _project_url, _drop_empty,
)


def register(tool, api: Api) -> None:
    @tool(WRITE)
    async def manage_sections(
        action: Literal["list", "create", "rename", "reorder", "collapse", "expand", "delete"],
        project: Annotated[str, Field(description="Project name or id")],
        space: Space = None,
        section: Annotated[str | None, Field(description="rename, collapse, expand, delete: the section (name or id)")] = None,
        name: Annotated[str | None, Field(description="create: the name of the new section. rename: the new name.")] = None,
        renames: Annotated[dict[str, str] | None, Field(description=(
            "rename several at once, instead of `section` and `name`: each section (name or id) with its new name. "
            "All are renamed, or none; two sections can swap names this way."
        ))] = None,
        order: Annotated[list[str] | None, Field(description="reorder: every section of the project (names or ids), in the new order")] = None,
    ) -> str:
        """The sections of a project: list them, add one at the end, rename one or several, set their order,
        collapse or expand one in the web app, or delete one. Deleting removes only the section: its tasks
        stay in the project, outside sections. Sections are the stages of a project; create, change or
        delete them only when asked to."""
        where = await space_of(api, space)
        found = await project_of(api, where["id"], project)
        if not found:
            raise ToolError("The Inbox has no sections")

        async def target() -> dict:
            if not section:
                raise ToolError(f"{action} needs `section`")
            return await section_of(api, where["id"], found["id"], section)

        if action == "create":
            if not name:
                raise ToolError("create needs `name`")
            await api.post("/sections", space=where["id"], json={"name": name, "project_id": found["id"]})
        elif action == "rename" and renames:
            current = await sections_of(api, where["id"], found["id"])
            await api.post("/sections/rename", space=where["id"], json={"project_id": found["id"], "sections": [
                {"id": pick_section(current, old)["id"], "name": new} for old, new in renames.items()
            ]})
        elif action == "rename":
            if not name:
                raise ToolError("rename needs `section` and `name`, or `renames`")
            await api.patch(f"/sections/{(await target())['id']}", space=where["id"], json={"name": name})
        elif action == "reorder":
            if not order:
                raise ToolError("reorder needs `order`: every section of the project, in the new order")
            current = await sections_of(api, where["id"], found["id"])
            ids = [pick_section(current, item)["id"] for item in order]
            await api.post("/sections/reorder", space=where["id"], json={"project_id": found["id"], "section_ids": ids})
        elif action in ("collapse", "expand"):
            await api.patch(f"/sections/{(await target())['id']}", space=where["id"], json={"collapsed": action == "collapse"})
        elif action == "delete":
            # Only ever the kind that keeps the tasks: deleting them with the section is not offered here
            await api.call("DELETE", f"/sections/{(await target())['id']}", space=where["id"], params={"tasks": "detach"})
        sections = await api.get("/sections", space=where["id"], params={"project_id": found["id"]})
        return compact({"project": found["name"], "sections": [
            _drop_empty({"id": item["id"], "name": item["name"], "collapsed": item.get("collapsed")}) for item in sections
        ]})

    @tool(WRITE)
    async def manage_projects(
        action: Literal["create", "rename", "describe", "move"],
        space: Space = None,
        project: Annotated[str | None, Field(description="rename, describe, move: the project (name or id)")] = None,
        name: Annotated[str | None, Field(description="create: the name of the new project. rename: the new name.")] = None,
        parent: Annotated[str | None, Field(description=(
            'create: the top-level project to create it under, to make a subproject. move: the project to put it under, '
            'or "top" to make it a top-level project. Subprojects go one level deep.'
        ))] = None,
        description: Annotated[str | None, Field(description=(
            'create, describe: optional plain-text project description, edited only when the user explicitly asks; '
            'shown at the top of its page and of its board. describe with "" removes it.'
        ))] = None,
        position: Annotated[Literal["top", "bottom"] | int, Field(description='move: the place among its new neighbours: "top", "bottom", or an index from 0')] = "bottom",
    ) -> str:
        """Projects of a space: create one (or a subproject), rename one, set its description, or move one
        under another project, to the top level, or to another place in the list. Only when asked to: the projects are how the
        person has laid out their work. Projects are not deleted here."""
        where = await space_of(api, space)

        async def named(value: str | None, what: str) -> dict:
            if not value:
                raise ToolError(f"{action} needs `{what}`")
            found = await project_of(api, where["id"], value)
            if not found:
                raise ToolError("The Inbox is not a project")
            return found

        if action == "create":
            if not name:
                raise ToolError("create needs `name`")
            body = {"name": name, "description": description, **({"parent_id": (await named(parent, "parent"))["id"]} if parent else {})}
            changed = await api.post("/projects", space=where["id"], json=body)
        elif action == "rename":
            if not name:
                raise ToolError("rename needs `project` and `name`")
            changed = await api.patch(f"/projects/{(await named(project, 'project'))['id']}", space=where["id"], json={"name": name})
        elif action == "describe":
            if description is None:
                raise ToolError('describe needs `project` and `description` ("" removes the description)')
            changed = await api.patch(
                f"/projects/{(await named(project, 'project'))['id']}", space=where["id"], json={"description": description},
            )
        else:
            target = await named(project, "project")
            if parent is None:
                parent_id = target.get("parent_id")
            elif parent.strip().casefold() == "top":
                parent_id = None
            else:
                parent_id = (await named(parent, "parent"))["id"]
            index = 0 if position == "top" else END if position == "bottom" else max(0, int(position))
            changed = await api.post(f"/projects/{target['id']}/move", space=where["id"], json={"parent_id": parent_id, "index": index})
        projects = await api.get("/projects", space=where["id"])
        names = {item["id"]: item["name"] for item in projects}
        return compact({
            "project": _drop_empty({
                "id": changed["id"], "name": changed["name"], "under": names.get(changed.get("parent_id")),
                "description": changed.get("description"),
                "web_url": _project_url(where["id"], changed["id"]),
            }),
            # the top-level projects in their order, each with its subprojects
            "projects": [_drop_empty({
                "name": item["name"],
                "subprojects": [child["name"] for child in projects if child.get("parent_id") == item["id"]],
            }) for item in projects if not item.get("parent_id")],
        })

    @tool(WRITE)
    async def manage_labels(
        action: Literal["list", "create", "rename", "recolor"],
        space: Space = None,
        project: Annotated[str | None, Field(description=(
            "list: only the labels a task of this project can carry. create: the project the label is for "
            "(its tasks and those of its subprojects); omit for a label of the whole space."
        ))] = None,
        label: Annotated[str | None, Field(description="rename, recolor: the label (name or id)")] = None,
        name: Annotated[str | None, Field(description="create: the name of the new label. rename: the new name.")] = None,
        color: Annotated[str | None, Field(pattern=r"^#[0-9a-fA-F]{6}$", description="create, recolor: a hex colour such as #2563eb")] = None,
    ) -> str:
        """The labels of a space and of its projects: list them, add one, rename or recolour one. A label of the
        space is for any task; a label of a project is for its tasks and those of its subprojects. Create or
        change labels only when asked to. They are not deleted here."""
        where = await space_of(api, space)
        found = await project_of(api, where["id"], project) if project else None
        # Whose labels: a project's, the Inbox's (the labels of the space alone), or with no project named, all of them
        scope = (found["id"] if found else INBOX) if project else None
        if action == "create":
            if not name:
                raise ToolError("create needs `name`")
            await api.post("/labels", space=where["id"], json={
                "name": name, "color": color or "#64748b", "project_id": found["id"] if found else None,
            })
        elif action in ("rename", "recolor"):
            if not label or not (name if action == "rename" else color):
                raise ToolError("rename needs `label` and `name`" if action == "rename" else "recolor needs `label` and `color`")
            [label_id] = await label_ids(api, where["id"], [label], scope)
            await api.patch(f"/labels/{label_id}", space=where["id"], json={"name": name} if action == "rename" else {"color": color})
        listed = await labels_for(api, where["id"], scope)
        return compact({"labels": [_drop_empty({
            "id": item["id"], "name": item["name"], "color": item["color"],
            "project": item.get("project_name"), "open_tasks": item.get("task_count"),
        }) for item in listed]})
