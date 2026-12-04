"""The server: its instructions to agents, who a token belongs to, and the tools it offers.

The tools are few and large: each does what an agent means, not what one REST
route does. They are in `tools_read.py`, `tools_tasks.py` and `tools_layout.py`.
"""
import logging
from typing import Any

import httpx
from mcp.server import MCPServer
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations

from ..config import settings
from .api import PREFIX, Api
from . import tools_layout, tools_read, tools_tasks

INSTRUCTIONS = """\
theself is the task manager of the person (or team) you work for. Tasks live in projects; a project may have \
sections, which usually stand for stages of work (for example Backlog, In progress, Done). Projects belong to a \
space: a person's own, or an organization's.

How to work here:
- Start with get_workspace_overview to see the spaces, projects, sections and labels you can reach.
- A project's description is a plain-text field owned by the user; agents do not use it or offer to update it. \
Edit it (manage_projects, describe) only when the user explicitly asks.
- Search before you create (search_tasks, get_project_board): a task for the thing may already exist.
- Report progress in comments (add_comment), not by rewriting the description. The description is the statement \
of the task, usually written by a person.
- Change a title or a description only with the task's current `version` as expected_version. If the task has \
changed since you read it, you get its current state back: merge, do not overwrite.
- Importance is the priority (1 most urgent, 4 least): set it on tasks you create; do not change it on \
others unless asked to. The label urgent may always be added, on top of the priority, to flag an especially \
pressing task. A date or someday (planned, without a date) is the person's schedule: \
do not set or suggest one unless the person gave it or asked you to schedule tasks; someday is not a priority \
and not a way to put a task aside.
- A space may have statuses for open tasks (the overview lists them, e.g. In progress, Waiting, Review, Blocked). \
A status is optional: set one when it says something a reader needs (you are working on it; it waits for the \
person's answer or review; it is blocked), with update_task or add_comment(set_status=...), and say why in a \
comment. Completing a task removes its status.
- Tasks in a project that are in no section are often the owner's own notes: leave them where they are.
- Do not create, rename, move or delete sections, projects or labels unless asked to, or unless the person \
agreed to your suggestion. Do not delete anything without an explicit request.
- Labels belong to a space (any task can have them) or to a project (its tasks and those of its subprojects \
can). The overview lists both; a task takes only the labels its project is offered: give it the ones that fit \
when you create it. Statuses belong to the space and are the same in all its projects.
- You may suggest, once and only when it helps: a label that is missing, when a distinction applies to several \
tasks; sections, when a project has many tasks outside sections (about 15 or more) that fall into clear groups \
(phases of work that come one after another, or themes), as a concrete layout. Change nothing until the person \
agrees; do not suggest again what they turned down.
- With access to several spaces, list_tasks and search_tasks read all of them unless you name one; every \
tool that changes something, and a board, needs `space`.
- Names work wherever an id does (space, project, section, label). If a name fits several things you are told \
which; choose by id then, never guess.
"""


class TokenVerifier:
    """A bearer token is good if the REST API takes it as an agent's: one rule, in one place."""

    def __init__(self, app):
        self._app = app

    async def verify_token(self, token: str) -> AccessToken | None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self._app), base_url="http://theself.internal") as client:
            response = await client.get(f"{PREFIX}/auth/agent", headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200:
            return None
        grant = response.json()
        scopes = ["read"] + (["write"] if grant["can_write"] else []) + (["delete"] if grant["can_delete"] else [])
        # A token of a connected app says which resource it was issued for; one issued in Settings is for this server
        return AccessToken(token=token, client_id=grant["id"], scopes=scopes, resource=grant.get("resource") or settings.mcp_url)


def build(app) -> tuple[MCPServer, Any]:
    """The server and its ASGI application (one route, `/mcp`), for `app` to mount and to run."""
    api = Api(app)
    mcp = MCPServer(
        "theself",
        title="theself task manager",
        instructions=INSTRUCTIONS,
        token_verifier=TokenVerifier(app),
        # No `subscriptions/listen`: a request a client keeps open for as long as it lives, to hear
        # of changes this server never announces (it is stateless and sends nothing on its own).
        # Served, every connected client held one, and a restart waited for them all: 90 seconds
        # of a stopped API on each restart, until the process was killed. It is the successor
        # (protocol 2026-07-28) of the `GET /mcp` stream, which `main._without_stream` refuses
        # for the same reason. Without it the server does not claim `listChanged` either.
        subscriptions=False,
        # The authorization server is this application (`oauth.py`, `routers/oauth.py`)
        auth=AuthSettings(
            issuer_url=settings.api_url, resource_server_url=settings.mcp_url,
            # the verifier says which resource a token is for; one for another resource is refused
            validate_token_resource=True,
        ),
        log_level="WARNING",
    )

    def tool(kind: ToolAnnotations):
        """A tool of one of the three kinds (READ, WRITE, DELETE). Answers are compact JSON text, not schemas."""
        return mcp.tool(structured_output=False, annotations=kind)

    # In this order: a client lists the tools as they were registered
    tools_read.register(tool, api)
    tools_tasks.register(tool, api)
    tools_layout.register(tool, api)
    tools_tasks.register_removal(tool, api)

    hosts = settings.mcp_hosts
    asgi = mcp.streamable_http_app(
        # No sessions and one JSON answer per request: nothing to keep between calls, nothing for a proxy to buffer
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts),
    )
    # One line per in-process REST call would drown the log
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return mcp, asgi
