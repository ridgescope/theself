from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import PlainTextResponse
from starlette.routing import Match, Mount
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import mcp_server as mcp_package
from .config import settings
from .spaces import init_db
from .routers import spaces_router, projects_router, sections_router, labels_router, statuses_router, tasks_router, task_comments_router, task_placement_router, search_router, auth_router, oauth_router
from .tasks import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler()
    # The mounted MCP application does not get a lifespan of its own: its session manager runs in this one
    async with mcp_server.session_manager.run():
        yield
    stop_scheduler()


def docs_urls(config) -> dict:
    """Where the API documents are served: on a development machine only.

    On a public address they would show anyone the whole map of the API; nothing in
    the application reads them (the MCP server calls the routes themselves).
    """
    if config.is_local:
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(title="theself API", version="0.1.0", lifespan=lifespan, **docs_urls(settings))

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Response headers a page of the web apps may read (the others are hidden from scripts by the browser)
    expose_headers=["X-Total-Count", "Idempotent-Replayed"],
)

# The session cookie carries the OAuth state between the redirect to Google and the callback, and
# the authorization requests this browser made as an OAuth client's user (`routers/oauth.py`)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    https_only=not settings.is_local,
    max_age=60 * 60,
)

# Added last, so it is the outermost middleware: the ones above see the scheme
# and client address the reverse proxy reports. Only a proxy on this machine is believed.
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=["127.0.0.1", "::1"])

app.include_router(spaces_router)
app.include_router(projects_router)
app.include_router(sections_router)
app.include_router(labels_router)
app.include_router(statuses_router)
# Before the tasks themselves: `GET /tasks/positions` must not be read as `GET /tasks/{task_id}`
app.include_router(task_placement_router)
app.include_router(tasks_router)
app.include_router(task_comments_router)
app.include_router(search_router)
app.include_router(auth_router)
app.include_router(oauth_router)


@app.get("/api/v1/health")
async def health_check():
    return {"status": "healthy"}


class _ExactPaths(Mount):
    """A mount at the root that takes only the given paths.

    The MCP application must be reached at exactly /mcp (a mount at /mcp would answer with a
    redirect to /mcp/, and behind the proxy that redirect points to http://), with its metadata
    under /.well-known/. A plain mount at the root would do that, but it would also take every
    request no route matched, before the router gets to redirect a trailing slash or answer 405
    for a wrong method. Everything but these paths is therefore left to the router as before.
    """

    def __init__(self, app, paths: set[str]):
        super().__init__("", app=app)
        self._paths = paths

    def matches(self, scope):
        if scope["type"] == "http" and scope["path"] in self._paths:
            return super().matches(scope)
        return Match.NONE, {}


def _without_stream(mcp_app, path: str):
    """The MCP application, answering 405 to GET on its endpoint.

    A client opens `GET /mcp` to listen for messages the server sends on its own, and the SDK
    holds that request open. This server is stateless and sends none, so the stream would carry
    nothing; but a request that never ends keeps a restart waiting for connections to close (the
    development server hung on every reload while a client was connected). The protocol lets a
    server that offers no such stream say 405, and clients go on with POST alone.

    (From protocol revision 2026-07-28 the same stream is asked for with a POST,
    `subscriptions/listen`; the server is built without it, `mcp_server/server.py`.)
    """
    refuse = PlainTextResponse("This server has no event stream; use POST", status_code=405, headers={"Allow": "POST"})

    async def application(scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"] == path:
            await refuse(scope, receive, send)
        else:
            await mcp_app(scope, receive, send)
    return application


# The MCP server, at /mcp
mcp_server, _mcp_app = mcp_package.build(app)
app.router.routes.append(_ExactPaths(_without_stream(_mcp_app, "/mcp"), {route.path for route in _mcp_app.routes}))
