# Development Guide

How to run `theself` locally, verify changes before committing, and make cross-layer changes safely. For system design and component internals, see [docs/architecture-overview.md](architecture-overview.md) and each component's architecture document.

## Local Environment

### Prerequisites

- **Docker** with Compose (runs local MySQL 8 via `infra/docker-compose.yml`)
- **[uv](https://docs.astral.sh/uv/)** (manages Python 3.12+ and backend dependencies)
- **Node.js 20.9+** (24 LTS recommended)
- **`git`**, **`curl`**, and **`lsof`**
- On a fresh checkout, install dependencies once before starting services (`scripts/dev.sh` does not install them):
  ```bash
  (cd apps/web/frontend && npm ci)
  (cd apps/web/backend && uv sync)
  ```
- `apps/web/backend/.env` is optional for local development: `config.py` defaults target local Docker MySQL and `localhost`. Only Google OAuth sign-in requires creating `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ALLOWED_EMAIL`). See `apps/web/backend/.env.example` for common overrides.
- `.env.local` at the repository root (gitignored; copy from `.env.local.example`) is optional and only sets `THESELF_EMAIL` as a default user email for `scripts/mcp_local.sh`. The same variable works from the shell environment.

### Starting and Stopping Services

```bash
./scripts/dev.sh start     # also: stop, restart, status
```

`restart` restarts the backend and frontend processes while leaving the Docker MySQL container running.

| Component | Location |
|-----------|----------|
| Web frontend | `http://localhost:20000` |
| Backend REST API | `http://localhost:20001/api/v1` (OpenAPI docs at `http://localhost:20001/docs` in local mode only) |
| MCP server | `http://localhost:20001/mcp` |
| MySQL container (`theself-mysql`) | `localhost:20002` (`root` / `rootpassword`) |
| Process logs | `.logs/backend.log`, `.logs/frontend.log` |

The backend runs with `--reload` watching `apps/web/backend/` and runs idempotent startup database initialization (tables, pending schema migrations, MySQL accounts/grants) on every start.

### Creating a Local User and Signing In

A fresh database starts with no users. For local development without Google OAuth, create a user and print a session token:

```bash
./scripts/dev.sh start
cd apps/web/backend
uv run python -m theself.users create --email you@example.com --name "Your Name"
uv run python -m theself.users token --email you@example.com
```

- `create` initializes/migrates the databases (it works even before starting the backend) and creates the user with a personal space seeded with **My First Project**. Re-running it is a no-op.
- `uv run python -m theself.users first-project --email <email>` seeds **My First Project** into an existing personal space that does not have one.
- `token` prints a 1-year session JWT (valid until **Log out on all devices** in Settings).

Use the printed token in any of three ways:

- **Web browser:** set the `auth_token` cookie on `http://localhost:20000` (Developer Tools → Application/Storage → Cookies, or `document.cookie = "auth_token=<token>; path=/; max-age=31536000"` in Console) and reload.
- **Direct API calls:** pass `-H "Authorization: Bearer <token>"` and optionally `-H "X-Space-Id: <space-id|all>"`.
- **Playwright CLI:** `open http://localhost:20000`, then `cookie-set auth_token "<token>" --domain=localhost`. Save temporary screenshots to `/tmp/` only and remove `.playwright-cli/` when done.

To test Google sign-in locally instead, follow [README.md#sign-in-with-google](../README.md#sign-in-with-google). Signing in with Google using the same email attaches to the existing user account.

## Checks Before Committing

There is no CI pipeline in this repository. Run these checks locally before committing:

```bash
cd apps/web/backend && uv run --extra dev pytest -q
cd apps/web/frontend && npx tsc --noEmit && npm run lint
```

Verification rules:

- **Zero skipped MySQL tests:** The MySQL integration suite (`tests/test_mysql_*.py`) skips silently when local MySQL is unreachable. Ensure the Docker MySQL container is running and pytest reports zero skipped tests.
- **Leftover MySQL test state:** A forcefully killed test run can leave throwaway databases (`testspace...`, `testcontrol...`) or accounts (`t...`, `x...`) on the local MySQL instance.
- **Frontend verification:** `npm run lint` runs `eslint src`. There is no automated frontend test suite, so verify UI changes manually in a browser.
- **Timeouts on manual HTTP checks:** Always pass a timeout (for example, `curl -m 10`) because a reloading backend can stall requests briefly.
- **No unbounded open streams:** The backend deliberately serves no long-lived streaming connections so restarts finish within seconds. Any new streaming or long-poll endpoint needs an explicit timeout and justification.

## Common Change Guides

### Adding or Changing a Task Field

Task field changes usually touch every layer:

1. **Database model and startup migration (`apps/web/backend/`):**
   - Add the column to `models/task.py`. Because SQLAlchemy's `create_all` never alters existing tables, increment `SCHEMA_VERSION` in `spaces.py` and add an idempotent migration step that applies the DDL only if missing ([docs/web/backend/architecture.md](web/backend/architecture.md), "Application Lifecycle & Schema Evolution").
   - If the column adds a foreign key on an existing table, register it in `_add_missing_constraints()`.
   - Update `tests/test_mysql_spaces.py` (which tests migrations and asserts the current schema version). Do not add to the legacy pre-spaces `migrate_*.py` scripts.
2. **API schemas and serialization:**
   - Update create, update, batch create, batch update, full response, summary response, and query filter schemas as needed, then update `serializers.py`.
3. **Endpoints and invariants:**
   - Wire the field into task creation and the shared update helper (`routers/task_common.py`, used by single update, bulk update, and bulk edit). Keep row-lock ordering, version-bumping rules, and `@agent_access` annotations intact.
4. **Cross-space transfers:**
   - `move_project.py` copies columns by name; extra handling is only needed if the field references space-scoped IDs (like statuses or labels) or requires remapping across spaces.
5. **MCP server (if agent-visible):**
   - Expose the field in `mcp_server/shared.py` (`short_task` / `full_task` / `NewTask`) and relevant write tools, and add MCP HTTP tests in `tests/test_mcp.py`.
6. **Web frontend (`apps/web/frontend/`):**
   - Update `src/types/index.ts`, API client calls if request shapes changed, and affected UI components (task detail modal, task row, pickers, or quick-add form). Remember that only `title` and `description` use `expected_version` conflict handling; other fields save unconditionally.
7. **Tests and docs:**
   - Cover backend changes with SQLite tests and (where locking or migrations apply) MySQL tests, verify the UI in a browser, and update the relevant architecture docs.

**Compatibility invariant:** A new backend must work with the previous frontend release while services update backend-first. Additive response fields and optional request parameters are safe; breaking changes to existing contracts require a two-step rollout.

### Adding a REST Route, MCP Tool, or Skill Rule

See [docs/agents/architecture.md](agents/architecture.md) ("Where To Change What") for the workflow across REST permissions, MCP tool definitions, server instructions, and client skills.

## Commit Messages

Write commit messages in English: a concise summary line describing what changed, followed by a body explaining why and any non-obvious constraints.
