"""Names to ids. Agents name spaces, projects, sections and labels the way people do.

A name that fits several things is an error that lists them: a tool never
picks "the first one that matches".
"""
from mcp.server.mcpserver.exceptions import ToolError

from .api import Api


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _listed(items: list[dict], describe=lambda item: "") -> str:
    return ", ".join(f"{item['name']!r} ({item['id']}{describe(item)})" for item in items) or "none"


def _pick(kind: str, wanted: str, items: list[dict], describe=lambda item: "") -> dict:
    """The item with this id, or the only one with this name."""
    for item in items:
        if item["id"] == wanted:
            return item
    matches = [item for item in items if _same(item["name"], wanted)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ToolError(f"Several {kind}{'es' if kind.endswith('s') else 's'} are named {wanted!r}; use an id: {_listed(matches, describe)}")
    raise ToolError(f"No {kind} {wanted!r}. Available: {_listed(items, describe)}")


async def space_of(api: Api, space: str | None) -> dict:
    """The space a tool works in. With access to one space it need not be named; with several it must be."""
    spaces = await api.get("/spaces")
    if space is None:
        if len(spaces) == 1:
            return spaces[0]
        raise ToolError(f"This access covers several spaces; pass `space` (a name or an id): {_listed(spaces)}")
    return _pick("space", space, spaces)


ALL_SPACES = "all"


async def spaces_to_read(api: Api, space: str | None) -> tuple[str, dict[str, str]]:
    """Where a listing reads from: one space, or every space of the access when none is named.

    Returns what to send as the space (an id, or ALL_SPACES) and, when there are several, the names
    of the spaces by id, to say for each task where it is. Reading needs no choice of a space;
    changing something does (`space_of`).
    """
    spaces = await api.get("/spaces")
    if space is not None:
        return _pick("space", space, spaces)["id"], {}
    if len(spaces) == 1:
        return spaces[0]["id"], {}
    return ALL_SPACES, {item["id"]: item["name"] for item in spaces}


def _under(projects: list[dict]):
    names = {project["id"]: project["name"] for project in projects}
    return lambda project: f", in {names[project['parent_id']]!r}" if project.get("parent_id") in names else ""


INBOX = "inbox"


async def project_of(api: Api, space_id: str, project: str | None) -> dict | None:
    """The project by id or name; None for the Inbox (`project` omitted or "inbox")."""
    if project is None or _same(project, INBOX):
        return None
    projects = await api.get("/projects", space=space_id)
    return _pick("project", project, projects, _under(projects))


async def sections_of(api: Api, space_id: str, project_id: str | None) -> list[dict]:
    if not project_id:
        raise ToolError("The Inbox has no sections")
    return await api.get("/sections", space=space_id, params={"project_id": project_id})


def pick_section(sections: list[dict], section: str) -> dict:
    """One of `sections` by id or name: for several lookups in one list read once."""
    return _pick("section", section, sections)


async def section_of(api: Api, space_id: str, project_id: str | None, section: str) -> dict:
    return pick_section(await sections_of(api, space_id, project_id), section)


NO_STATUS = "none"


async def status_id_of(api: Api, space_id: str, status: str) -> str | None:
    """Id of a status of the space given by id or name; None for "none" (no status)."""
    if _same(status, NO_STATUS):
        return None
    return _pick("status", status, await api.get("/statuses", space=space_id))["id"]


def _of_project(label: dict) -> str:
    return f", of project {label['project_name']!r}" if label.get("project_name") else ", of the space"


async def labels_for(api: Api, space_id: str, project_id: str | None = None) -> list[dict]:
    """The labels a task of this project can carry (`project_id`: an id, or "inbox"); without it every label of the space."""
    return await api.get("/labels", space=space_id, params={"project_id": project_id} if project_id else None)


async def label_ids(api: Api, space_id: str, labels: list[str] | None, project_id: str | None = None) -> list[str] | None:
    """Ids of labels given by id or name.

    A name is looked up among the labels a task of `project_id` can carry (an
    id, or "inbox"): projects that are not above or below each other may use
    the same name. Without a project it is looked up in the whole space, and
    a name two projects use must then be given as an id.
    """
    if labels is None:
        return None
    if not labels:
        return []
    known = await labels_for(api, space_id, project_id)
    return [_pick("label", label, known, _of_project)["id"] for label in labels]
