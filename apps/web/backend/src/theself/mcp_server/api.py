"""Calls to the REST API of this application from inside a tool, as the agent that called the tool."""
import json as jsonlib
import re
from typing import Any

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError

from ..auth import SPACE_HEADER

PREFIX = "/api/v1"
# What a path built by a tool may look like: segments of letters, digits, dashes and underscores
_SAFE_PATH = re.compile(r"(/[A-Za-z0-9_-]+)+")


class Conflict(ToolError):
    """The task changed since the version the edit was made from. `task` is the task as it is now."""

    def __init__(self, message: str, task: dict):
        super().__init__(message)
        self.task = task


class Conflicts(ToolError):
    """A batch of edits was refused because some of its tasks changed since they were read: `tasks` are those, as they are now."""

    def __init__(self, message: str, conflicts: list[dict]):
        super().__init__(message)
        self.conflicts = conflicts


def _error_text(status: int, detail: Any) -> str:
    """What went wrong, in words an agent can act on: the API's message and the values it offers."""
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):  # validation errors
        parts = []
        for item in detail:
            where = ".".join(str(part) for part in item.get("loc", []) if part != "body")
            parts.append(f"{where}: {item.get('msg')}" if where else str(item.get("msg")))
        return "; ".join(parts)
    if isinstance(detail, dict):
        text = str(detail.get("message") or f"The request was refused ({status})")
        for key in ("sections", "spaces"):
            if detail.get(key) is not None:
                names = ", ".join(f"{item['name']!r} ({item['id']})" for item in detail[key]) or "none"
                text += f". Available {key}: {names}"
        return text
    return f"The request was refused ({status})"


class Api:
    def __init__(self, app):
        # The application is asked directly, in this process: no socket, no second server
        self._transport = httpx.ASGITransport(app=app)

    async def call(
        self, method: str, path: str, *, space: str | None = None,
        params: dict | None = None, json: Any = None, headers: dict | None = None,
    ) -> httpx.Response:
        """One request to the REST API. Raises ToolError (Conflict for a 409 that carries the task) on a refusal."""
        token = get_access_token()
        if token is None:
            raise ToolError("Not authenticated")
        # Ids from the agent are part of the path. One that is not an id must not become another
        # address: "../projects/<id>" in place of a task id would otherwise delete a project.
        if not _SAFE_PATH.fullmatch(path):
            raise ToolError("That is not an id: ids are letters, digits and dashes")
        send = {"Authorization": f"Bearer {token.token}", **(headers or {})}
        if space:
            send[SPACE_HEADER] = space
        clean = {key: value for key, value in (params or {}).items() if value is not None}
        # A client of its own for every request: a client keeps the cookies it is sent, and one
        # shared by every agent would carry them from one caller to the next
        async with httpx.AsyncClient(transport=self._transport, base_url="http://theself.internal") as client:
            response = await client.request(method, PREFIX + path, params=clean, json=json, headers=send)
        if response.status_code < 400:
            return response
        try:
            detail = response.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        if response.status_code == 409 and isinstance(detail, dict) and isinstance(detail.get("task"), dict):
            raise Conflict(str(detail.get("message")), detail["task"])
        if response.status_code == 409 and isinstance(detail, dict) and isinstance(detail.get("conflicts"), list):
            raise Conflicts(str(detail.get("message")), detail["conflicts"])
        if response.status_code == 403:
            raise ToolError(f"Not allowed: {_error_text(403, detail)}")
        raise ToolError(_error_text(response.status_code, detail))

    async def get(self, path: str, **kwargs) -> Any:
        return (await self.call("GET", path, **kwargs)).json()

    async def post(self, path: str, **kwargs) -> Any:
        response = await self.call("POST", path, **kwargs)
        return response.json() if response.content else None

    async def patch(self, path: str, **kwargs) -> Any:
        return (await self.call("PATCH", path, **kwargs)).json()

    async def delete(self, path: str, **kwargs) -> None:
        await self.call("DELETE", path, **kwargs)


def compact(value: Any) -> str:
    """A tool's answer: JSON without the padding. Agents pay for every character they read."""
    return jsonlib.dumps(value, ensure_ascii=False, separators=(",", ":"))
