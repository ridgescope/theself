"""The MCP server: the task manager as a small set of tools for LLM agents.

It is part of the backend, served at `/mcp` (Streamable HTTP, stateless, plain
JSON answers). A tool does its work by calling the REST API of this same
application in-process, with the token of whoever called the tool: rights,
spaces, versions and idempotency are decided in one place, the REST API.

`main.py` builds it with `build(app)`, mounts the returned application at the
root (after every route of its own) and runs `server.session_manager` inside
its lifespan.
"""
from .server import build

__all__ = ["build"]
