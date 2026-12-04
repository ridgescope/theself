# Backend Application

## Overview

FastAPI service acting as the single system of record for the web frontend and LLM agents via MCP.

| Property | Value |
|----------|-------|
| Source | `apps/web/backend/` |
| Framework & Language | FastAPI, Python 3.12+ |
| Package Manager | `uv` |
| ORM & Database | SQLAlchemy 2.x, MySQL 8 via `PyMySQL` |
| Auth | Humans: Google OAuth / ID token → HS256 JWT (cookie or bearer). Agents: `ts_...` bearer tokens via Settings/CLI or built-in OAuth 2.1 server |
| MCP | Official `mcp` SDK v2 mounted in-process at `/mcp` |
| Scheduler | APScheduler background scheduler |
| Port | `20001` (`scripts/dev.sh`) |

## Module Layout

```text
apps/web/backend/src/theself/
├── main.py             # FastAPI app, middleware stack, lifespan, health route, exact-path MCP mount
├── config.py           # Environment-backed Pydantic settings and startup secret validation
├── database.py         # Control-database engine and server-level admin engine
├── spaces.py           # Space provisioning, per-account engine pool, sessions, startup migrations & reconciliation
├── first_project.py    # Sample "My First Project" seeder for new personal spaces
├── auth.py             # Token extraction, Principal resolution, @agent_access enforcement, X-Space-Id routing
├── principal.py        # Request caller abstraction (human user vs agent grant, effective permissions)
├── users.py            # User creation, session token, and first-project CLI (`python -m theself.users`)
├── agents.py           # Agent grant lifecycle, token hashing, reconciler, CLI (`python -m theself.agents`)
├── oauth.py            # OAuth 2.1 authorization server logic, metadata document clients, CLI (`python -m theself.oauth`)
├── attribution.py      # Task version bumping and actor attribution metadata
├── idempotency.py      # Per-actor Idempotency-Key storage and replay handling
├── label_scope.py      # Space- vs project-scoped label availability, uniqueness, and cleanup
├── params.py           # Strict query parameter enforcement on list/search routes
├── serializers.py      # Model-to-schema serialization and grouped task/comment counts
├── timeutil.py         # Naive-UTC clock and user-timezone calendar helpers (`zone_of`, `today`, `day_bounds_utc`)
├── tasks.py            # APScheduler periodic maintenance jobs
├── move_project.py     # Cross-space task transfer logic and admin project-move CLI (`python -m theself.move_project`)
├── mcp_server/         # Built-in MCP server: server.py (instructions, token verifier), tools_{read,tasks,layout}.py, shared.py (schemas, compact formatting), api.py (in-process ASGI bridge), resolve.py (name-to-ID lookups)
├── models/             # SQLAlchemy models (`control.py` for control DB; task/project/section/label/status/comment/etc. for space DBs)
├── routers/            # FastAPI routers (auth, oauth, spaces, projects, sections, labels, statuses, search; tasks split across tasks.py, task_comments.py, task_placement.py over task_common.py)
└── schemas/            # Pydantic request/response schemas per domain
```

Three small legacy `migrate_*.py` modules remain alongside the package solely to upgrade pre-spaces databases during one-time legacy adoption; do not add to them.

## Application Lifecycle & Schema Evolution

The FastAPI lifespan executes in order:

1. **Database initialization & reconciliation** (idempotent, via `admin_engine`):
   - Ensures the control database exists, creates missing control tables, and runs additive control-schema sync (adds newer columns such as `users.google_sub`, `users.timezone`, and `invitations.role`; drops retired columns/tables).
   - If no spaces are registered yet and a pre-spaces `LEGACY_DATABASE` containing a `users` table exists with a single user, automatically adopts it as that user's personal space without moving data and detaches the legacy `users` table (refusing databases with multiple users).
   - Migrates every registered space database: creates missing tables (`create_all`), applies pending versioned schema steps sequentially, and runs non-fatal foreign-key constraint backfill.
   - Reconciles MySQL user accounts and grants against control-database memberships, then runs a full agent-grant reconciliation (resetting derived passwords and aligning grants).
2. **Background scheduler** starts.
3. **MCP session manager** starts (note: a single `MCPServer` instance's session manager can only be entered once, which matters for test harnesses).
4. On shutdown, the MCP session manager exits and the scheduler stops.

### Schema Evolution Rules

There is no external migration tool (such as Alembic).

- **Space databases** track a one-row `schema_version` table (currently `SCHEMA_VERSION = 8`). New tables require only importing the model so `create_all` creates them. Column or structural changes increment `SCHEMA_VERSION` and append an idempotent migration step applied on startup to every space (each step must be safe to re-run because MySQL DDL is non-transactional). Brand-new spaces initialize directly at the latest version and seed the default statuses (`models/status.py`) and default space labels (`models/label.py`) once.
- **Collation constraint:** Space databases use `utf8mb4_0900_ai_ci`. New tables must inherit the database collation or MySQL rejects foreign keys (error 3780) at startup.
- **Foreign keys on existing tables:** Because `create_all` never adds constraints to existing tables, startup cleans dangling references and adds missing foreign keys (`projects.parent_id`, `tasks.section_id`, `tasks.status_id`, `labels.project_id`). Failures are logged rather than blocking boot.
- **Control database:** Has no version table; startup checks and applies additive schema updates directly.

### Middleware & OpenAPI Exposure

Middleware executes outermost to innermost:

1. **`ProxyHeadersMiddleware`** — trusts `X-Forwarded-*` headers strictly from loopback (`127.0.0.1`, `::1`: a reverse proxy on the same machine).
2. **`SessionMiddleware`** — signed cookie (`max_age=3600`, `Secure` outside localhost) using a key HMAC-derived from `JWT_SECRET` (distinct from the JWT signing key). Holds Google OAuth state and browser-bound OAuth authorization request IDs.
3. **`CORSMiddleware`** — allows only `FRONTEND_URL` with credentials, exposing `X-Total-Count` and `Idempotent-Replayed`.

Interactive OpenAPI endpoints (`/docs`, `/redoc`, `/openapi.json`) are enabled **only** in local mode (`COOKIE_DOMAIN=localhost`) and return `404` otherwise.

## Spaces & Database Isolation

A **space** is an isolated set of projects, sections, tasks, labels, statuses, and comments stored in its own MySQL database. Every user owns one `personal` space; shared spaces are `organization` spaces.

| Database | Contents | Accessed As |
|----------|----------|-------------|
| Control (`theselfcontrol`) | `users`, `spaces`, `memberships`, `invitations`, `agent_grants`, `agent_credentials`, `oauth_clients`, `oauth_requests` | Control account (`CONTROL_DATABASE_URL`), privileged on this DB only |
| Space (`space<32 hex>`, or legacy `theself`) | Operational task tables and `schema_version` | Calling user's MySQL account (`u<30 hex>`) or single-space agent account (`a<30 hex>`) |

### Database-Enforced Isolation

- **Per-user MySQL accounts:** Each user has a generated alphanumeric MySQL account (`u<30 hex>`) whose password is never stored; it is derived on demand as `HMAC-SHA256(SPACE_MASTER_KEY, "db-user:<user_id>")` (truncated to 32 hex chars). Alphanumeric-only database and account names keep `_` and `%` wildcards out of MySQL `GRANT` targets.
- **Exact privilege boundary:** Each user account holds `SELECT, INSERT, UPDATE, DELETE` solely on the databases of spaces where the user has a membership, and no DDL privileges. An application bug cannot read or modify another user's space because MySQL refuses access.
- **Admin engine isolation:** `ADMIN_DATABASE_URL` creates databases and accounts, manages grants, runs startup migrations, seeds `first_project`, runs hourly idempotency cleanup, and backs the `move_project` CLI. No HTTP request handler reads or writes space data with the admin engine.
- **Per-account engine pool:** SQLAlchemy engines are cached per MySQL account in a thread-safe LRU map (capped at 100 accounts, small per-account pool) and bound to a space database via `schema_translate_map`. Revoking access disposes the cached engine so pooled connections cannot linger.
- **Membership concurrency:** Adding/removing members, changing roles, and issuing single-space agent grants serialize on a row lock on the space row. Grants execute before commit on membership addition; revokes execute before commit on removal (revoking the user's single-space agent grants before revoking the user's own DB rights). Pending invitations are claimed by deletion on acceptance.
- **Threat boundary:** Anyone controlling the backend process or host holds `ADMIN_DATABASE_URL` and `SPACE_MASTER_KEY` and can access all spaces.

### Space Routing (`X-Space-Id`)

- **Single-space endpoints:**
  - Header omitted: resolves to the user's personal space (humans), the grant's space (single-space agents), or returns `400` listing available spaces (all-spaces agents—never silently falls back to personal).
  - Header is a space ID: targets that space; returns `404` if unknown or not permitted.
  - Header is `all`: returns `400` (single-space endpoints require one space).
- **Multi-space listing/search endpoints (`X-Space-Id: all`):** Supported on **8 routes**: `GET /tasks`, `GET /tasks/summary` (disallows `offset > 0` with `all`), `GET /projects`, `GET /sections`, `GET /labels`, `GET /statuses`, `GET /search`, and `GET /search/summary`. Iterates permitted spaces sequentially—closing each session before opening the next to stay within small per-user connection pools. Most listings return rows space by space (each carrying `space_id`); search merges results newest-first across spaces. **Caveat:** combining `X-Space-Id: all` with a specific `project_id` on `GET /labels` returns `404` on spaces that do not contain that project.
- Inside a space, all members see and edit all items (`user_id` records the creator, not an access filter).

### Sign-Up & Organizations

- Sign-in is Google-only (`email_verified` required). Accounts are permanently bound to Google's `sub` claim (`users.google_sub`): a different Google account reusing an old email is rejected, while the same `sub` under a renamed email updates the stored email.
- New accounts require either an email in `ALLOWED_EMAIL` (comma-separated) or a pending organization invitation. First sign-in locks the user row to provision the personal space once and converts matching invitations into memberships.
- Any signed-in user can create an organization (becoming `owner`, displayed as "Administrator"). Organization administrators add people by email with a role (`owner` or `member`), change member or invitation roles, and remove members or cancel invitations. Members can only leave. The last administrator of an organization cannot be demoted or removed. There is no endpoint to delete a space.

## Authentication, Agent Grants & OAuth 2.1

### Request Authentication & Route Boundaries

Token extraction checks `Authorization: Bearer <token>` (case-insensitive scheme) before the `auth_token` cookie. A Bearer header always decides—even if empty or invalid, the backend never falls back to the cookie.

- **Public (unauthenticated) routes:** `GET /api/v1/health`, `GET /api/v1/auth/google`, `GET /api/v1/auth/callback`, `POST /api/v1/auth/google/mobile`, `GET /api/v1/auth/logout` (clears browser cookie and redirects to `/login`), `/.well-known/*`, `GET /oauth/authorize`, `POST /oauth/token`.
- **Human-only routes (`403` to agents):** `PATCH /api/v1/auth/me`, agent grant management (`/auth/agents*`), OAuth consent API (`/api/v1/oauth/requests/*`), `POST /auth/logout-all`, and organization creation/renaming/membership/invitation endpoints.
- **Agent-accessible routes:** Default-deny; every data route open to agents must carry an explicit `@agent_access` level (`READ`, `WRITE`, or `DELETE`).
  - `READ`: all `GET` routes on tasks, comments, projects, sections, labels, statuses, search, plus `GET /auth/me`, `GET /auth/agent`, `GET /spaces`.
  - `WRITE`: create, update, move, restore, complete/uncomplete, reorder/arrange, batches, `DELETE /tasks/{id}/position`, editing/deleting the agent's own comment, and `DELETE /sections/{id}?tasks=detach`.
  - `DELETE` (requires `can_write` and `can_delete`): `DELETE` on tasks, projects, labels, statuses, and sections with `?tasks=delete` (the default).
  - `POST /tasks/{id}/transfer`: requires `WRITE` **and** an all-spaces grant (single-space grants lack MySQL privileges on any destination database).

### Human Sessions

- **Web OAuth:** `GET /api/v1/auth/google` redirects to Google (if `GOOGLE_CLIENT_ID` is empty, redirects to `FRONTEND_URL/login?error=google_not_configured` instead); `GET /api/v1/auth/callback` sets an `HttpOnly`, `SameSite=Lax` (`Secure` outside localhost) `auth_token` cookie and redirects to `FRONTEND_URL` (or back to `/oauth/consent?request=<id>` if initiated mid-OAuth consent).
- **Google ID-token sign-in** (for clients that sign in with Google directly rather than through the browser redirect): `POST /api/v1/auth/google/mobile` verifies the Google ID token locally (RS256 against cached Google JWKS keys, validating expiry, issuer, and `aud == GOOGLE_CLIENT_ID`; returns `401` on invalid token, `503` if JWKS cannot be fetched) and returns a Bearer JWT.
- **Stateless revocation:** Human JWTs expire after 365 days and embed `User.token_version`. `GET /auth/logout` clears only the calling browser's cookie; `POST /auth/logout-all` increments `token_version` to invalidate all human sessions across devices without affecting agent grants.

### Agent Grants

Agents authenticate with `Authorization: Bearer ts_<8-char prefix><43-char secret>` (~256 bits of entropy). Only the prefix and SHA-256 hash of the full token are stored (`agent_credentials`), verified in constant time.

- **Database isolation:** A single-space grant gets its own MySQL account (`a<30 hex>`, password derived via `HMAC-SHA256(SPACE_MASTER_KEY, "db-grant:<grant_id>")`) granted `SELECT` (read-only) or `SELECT, INSERT, UPDATE, DELETE` (writable) on that space's DB only. Writable grants with `can_delete=False` still need MySQL `DELETE` for join, position, and comment rows; `can_delete` is enforced at the FastAPI route layer, whereas read-only and single-space isolation are enforced by MySQL. All-spaces grants (`db_user=NULL`) execute under the owner's MySQL account with permissions enforced by the application.
- **State machine:** `provisioning` → `active` → `revoking` → `revoked`. Only `active` grants authenticate.
  - *Issuing* a single-space grant commits `provisioning` under the space lock, creates and grants the MySQL account, then flips to `active` before returning the token (cleaning up on failure).
  - *Revoking* commits `revoking` first (immediately invalidating credentials), revokes MySQL privileges before `DROP USER` (so already-open connections fail on their next statement), disposes the pooled engine, and marks `revoked`.
  - *Member removal* revokes and drops that user's space-scoped grants before revoking the user's own DB rights.
- **Activity & Reconciliation:** `last_used_at` is throttled to at most once per minute without bumping `updated_at`. A reconciler runs on startup (full pass resetting derived passwords) and every minute via the scheduler: discards stale `provisioning` grants (>1 min), completes interrupted `revoking` grants, revokes expired / ex-member / >90-day-idle OAuth grants, deletes dead OAuth credentials >1 day past expiry or grant revocation, repairs drifted MySQL accounts/privileges, and drops orphaned MySQL `a<30 hex>` accounts.

### OAuth 2.1 Authorization Server

Connected applications that cannot hold a manually pasted token (such as ChatGPT) obtain an `oauth`-kind agent grant through the built-in OAuth 2.1 authorization server:

- **Discovery:** `GET /.well-known/oauth-authorization-server` (RFC 8414), `GET /.well-known/oauth-protected-resource`, and `GET /.well-known/oauth-protected-resource/mcp` (RFC 9728). Issuer is strictly `API_URL`; protected resource is strictly `API_URL/mcp`.
- **Clients:** Public clients only (`token_endpoint_auth_methods_supported: ["none"]`), mandatory PKCE (`S256`), RFC 9207 `iss` parameter on every authorization redirect (including errors). No open dynamic client registration—a client must either:
  1. Present an HTTPS Client ID Metadata Document URL on an allowed host (`OAUTH_CLIENT_HOSTS`, default `chatgpt.com`), fetched without redirects (5s timeout, 64 KB cap, cached 1h on success / 1m on failure), whose JSON `client_id` matches the URL; or
  2. Be pre-registered manually via `uv run python -m theself.oauth add-client` (`remove-client` deletes the client registration without revoking existing grants).
- **Flow & security invariants:**
  1. `GET /oauth/authorize` validates client, exact `redirect_uri` (defaults when omitted if client has a single URI), PKCE `S256`, and optional `resource`; stores a pending `OAuthRequest`, records its ID in the signed browser session cookie (up to 5 recent IDs), and redirects to `FRONTEND_URL/oauth/consent?request=<id>`.
  2. If unauthenticated on the consent screen, signing in via `GET /api/v1/auth/google?oauth_request=<id>` preserves the request ID in the session (only if initiated in the same browser) and returns to the consent screen after Google callback.
  3. Consent endpoints (`GET /api/v1/oauth/requests/{id}`, `POST .../approve`, `POST .../deny`) require the matching browser session cookie (`404` otherwise, preventing cross-browser consent phishing) and an HMAC `consent_token` bound to `(request_id, user_id)` (`409` if another account signed into the same browser). Approval records the chosen space/rights and a one-time hashed authorization code without creating a grant yet.
  4. `POST /oauth/token` (`Cache-Control: no-store`; accepts `client_id` in form body or HTTP Basic auth):
     - `authorization_code`: atomically claims the code (`approved → used`), verifies PKCE, issues the grant + access token + refresh token in one commit, and revokes any earlier active OAuth grants of the same `(user, client_id)` ("reconnecting replaces"). Presenting a code twice revokes the grant issued by the first exchange (retained for 1 day past request expiry).
     - `refresh_token`: rotates into a new access + refresh pair and marks the previous refresh token replaced. Reusing a replaced refresh token within a 60s network-retry grace period succeeds; reuse after 60s revokes the entire grant (theft detection). Refreshing updates `last_used_at` but revokes grants already idle past 90 days.
  5. Scopes carry no permission semantics (rights are chosen interactively on the consent screen); `scope` is echoed on `authorization_code` exchange only.

| OAuth Lifetime / Limit | Value |
|------------------------|-------|
| Authorization request | 10 min |
| Authorization code | 1 min (single use) |
| Access token | 1 hour |
| Refresh token | No fixed expiry; grant revoked after 90 days idle |
| Replaced refresh-token retry grace | 60 seconds |
| Completed request retention (replay detection) | 1 day past request expiry (purged hourly) |
| Dead OAuth credential retention | 1 day past expiry/revocation (purged every minute) |

## MCP Server Integration

The MCP endpoint (`/mcp`) runs inside the FastAPI process:

- **Exact-path mount:** Mounted at the root matching strictly `/mcp` and `/.well-known/oauth-protected-resource/mcp`. Mounting at `/mcp` directly would trigger trailing-slash redirects behind a reverse proxy, while a catch-all root mount would break FastAPI's normal 405/trailing-slash/404 behavior.
- **Stateless JSON-only transport:** Runs Streamable HTTP with `stateless_http=True`, `json_response=True`, and `subscriptions=False`. `GET /mcp` is intercepted before auth and answered with `405 Method Not Allowed` (`Allow: POST`), preventing SSE or `subscriptions/listen` connections from hanging server reloads and restarts.
- **Host validation:** Refuses requests whose `Host` header is outside `MCP_ALLOWED_HOSTS` (`421`).
- **Token verification:** Validates Bearer agent tokens in-process against `GET /api/v1/auth/agent` (human JWTs receive `404` there and are rejected with `401` + `WWW-Authenticate` resource metadata) and enforces OAuth `resource` matching (`validate_token_resource=True`, checked at `/mcp` only—REST routes do not check `grant.resource`).
- **In-process REST bridge:** Every MCP tool resolves names and executes REST calls over an in-process ASGI transport using the caller's token and `X-Space-Id`, with strict ID and path-segment regex validation to block path traversal.

For the 21-tool catalog, annotations, multi-space tool rules, skills, and testing guides, see [docs/agents/architecture.md](../../agents/architecture.md).

## Configuration

Loaded from `apps/web/backend/.env` via `pydantic-settings` (unknown keys ignored). On startup, whenever `COOKIE_DOMAIN != "localhost"`, the backend refuses to boot if `JWT_SECRET` or `SPACE_MASTER_KEY` is missing, shorter than 32 characters, or equal to its development default.

| Setting | Default | Purpose |
|---------|---------|---------|
| `CONTROL_DATABASE_URL` | `mysql+pymysql://theself:theself123@localhost:20002/theselfcontrol` | Control database connection |
| `ADMIN_DATABASE_URL` | `mysql+pymysql://root:rootpassword@localhost:20002/` | Provisioning, migrations, scheduler, `move_project` CLI |
| `DB_USER_HOST` | `%` | Host part of provisioned MySQL accounts (`localhost` when backend and MySQL share a host, `%` with Docker MySQL) |
| `SPACE_MASTER_KEY` | dev placeholder | Secret deriving per-user and per-grant MySQL passwords (required non-local) |
| `LEGACY_DATABASE` | `theself` | Pre-spaces DB name for automatic first-boot adoption |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | empty | Google OAuth credentials (`GOOGLE_CLIENT_ID` also validates ID-token `aud`) |
| `JWT_SECRET` | dev placeholder | Human JWT signing key and root secret for derived `SessionMiddleware` key (required non-local) |
| `ALLOWED_EMAIL` | empty | Comma-separated allowlist for self-signup; empty means invitations only |
| `COOKIE_DOMAIN` | `localhost` | Auth cookie domain; `localhost` enables local dev mode (relaxes secret checks and `Secure` flag, enables OpenAPI docs) |
| `FRONTEND_URL` | `http://localhost:20000` | Allowed CORS origin, OAuth redirects, and MCP `web_url` links |
| `API_URL` | `http://localhost:20001` | Public API base URL; OAuth issuer and MCP resource prefix (`API_URL/mcp`) |
| `MCP_ALLOWED_HOSTS` | empty (defaults to host of `API_URL`, `localhost`, and `127.0.0.1`, with any port) | Allowed `Host` headers on `/mcp` |
| `OAUTH_CLIENT_HOSTS` | `chatgpt.com` | Comma-separated hosts permitted for OAuth Client ID Metadata Documents |
| `DEFAULT_TIMEZONE` | `UTC` | Fallback IANA time zone when `users.timezone` is `NULL` |

## Data Model

Standard models inherit UUID string `id` and naive-UTC `created_at` / `updated_at` timestamps (exceptions: `SchemaVersion` has integer `id=1` and `version` only; `task_labels` is a composite join table).

### Control Database

- **`User`:** `email` (unique), `name`, `picture`, `google_sub` (unique, nullable), `token_version`, `timezone` (IANA string, nullable), `db_user` (unique).
- **`Space`:** `name`, `kind` (`personal` | `organization`), `db_name` (unique).
- **`Membership`:** `(user_id, space_id)` unique pair, `role` (`owner` | `member`).
- **`Invitation`:** `(space_id, email)` unique pair, `invited_by`, `role` (`owner` | `member`).
- **`AgentGrant` & `AgentCredential`:** grant identity, scope, rights, status machine, OAuth client/resource metadata, and hashed credentials (`personal` | `access` | `refresh`) with rotation links.
- **`OAuthClient` & `OAuthRequest`:** manually registered OAuth clients and short-lived authorization request state.

### Space Databases

Identical schema in every space database:

- **`SchemaVersion`:** single row tracking applied migration version (`SCHEMA_VERSION = 8`).
- **`Project`:** `name`, `description` (plain text, up to 20,000 UTF-8 bytes), `parent_id` (self-FK, max 1 nesting level), `position`, `user_id`.
- **`Section`:** `name`, `project_id` (FK), `position`, `collapsed`, `user_id`.
- **`Label`:** `name`, `color` (`#rrggbb`), `project_id` (nullable FK `ON DELETE CASCADE`; null = space-wide), `user_id`, M2M `task_labels`.
- **`Status`:** `name`, `color` (`#rrggbb`, stored lowercase), `position`, `user_id`. Empty new spaces seed four default statuses (*In progress*, *Waiting*, *Review*, *Blocked*, `models/status.py`) and five space labels (*bug*, *feature*, *docs*, *infra*, *urgent*, `models/label.py`) once in `spaces.migrate_space`; existing spaces are never re-seeded.
- **Sample project (`first_project.py`):** New *personal* spaces also receive `"My First Project"` (4 sections, 15 tasks covering priorities, statuses, space/project labels, `someday`, human/agent comments, and 2 completed tasks; no due dates). `spaces.ensure_personal_space` triggers seeding once on creation and logs failures without failing sign-up. Organizations and existing spaces are not seeded automatically.
- **`Task`:** `title`, `description` (up to 60,000 UTF-8 bytes), `due_date`, `someday`, `priority` (`1`–`4`), `duration` (minutes, `0`–`60,000`), `project_id`, `section_id`, `status_id` (`ON DELETE SET NULL`), `completed`, `completed_at`, `deleted`, `version`, `created_by_{type,id,name}`, `updated_by_{type,id,name}`, `user_id`.
- **`TaskPosition`:** unique `(task_id, context_type, context_key)` + `position`, indexed on `(context_type, context_key, position)`. Contexts: `project` (key: project ID or `inbox`) and `ongoing`.
- **`TaskComment`:** `task_id`, `body` (up to 60,000 UTF-8 bytes), `actor_{type,id,name}`, microsecond-precision timestamps (`DATETIME(6)` on MySQL so rapid agent comments preserve strict order).
- **`IdempotencyKey`:** unique `(actor_id, key)`, `operation`, `request_hash`, `status_code`, `response_json` (`MEDIUMTEXT`).

## REST API Surface

All business endpoints live under `/api/v1` (except OAuth discovery/authorize/token routes at root).

### Auth & OAuth

| Method | Path | Notes |
|--------|------|-------|
| `GET` | `/api/v1/auth/google`, `/auth/callback` | Web Google OAuth flow (accepts `?oauth_request=` continuation) |
| `POST` | `/api/v1/auth/google/mobile` | Exchange Google ID token for Bearer JWT |
| `GET` | `/api/v1/auth/me` | Current user (grant owner for an agent), including `timezone` |
| `PATCH` | `/api/v1/auth/me` | Update caller's `timezone` (valid IANA name; `422` otherwise; human-only) |
| `GET` | `/api/v1/auth/logout` | Clear auth cookie and redirect to `/login` (public) |
| `POST` | `/api/v1/auth/logout-all` | Increment `token_version` to revoke all human sessions (human-only) |
| `GET` | `/api/v1/auth/agent` | Current agent grant metadata (`404` for humans) |
| `GET` / `POST` / `DELETE` | `/api/v1/auth/agents`, `/auth/agents/{id}` | List, issue (returns `token` once; supports optional `expires_in_days` 1–3650), and revoke agent grants (human-only) |
| `GET` | `/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource[/mcp]` | OAuth 2.1 / MCP discovery metadata |
| `GET` / `POST` | `/oauth/authorize`, `/oauth/token` | OAuth 2.1 authorization and token exchange/refresh |
| `GET` / `POST` | `/api/v1/oauth/requests/{id}[/approve\|/deny]` | Browser-bound consent screen API (human-only) |

### Spaces (control DB; ignore `X-Space-Id`)

| Method | Path | Notes |
|--------|------|-------|
| `GET` / `POST` | `/api/v1/spaces` | List caller's spaces (personal first, then orgs by name); create organization (`409` on duplicate user space name) |
| `PATCH` | `/api/v1/spaces/{id}` | Rename organization (admin-only; personal space `400`; case/whitespace-insensitive uniqueness across user's spaces) |
| `GET` / `POST` | `/api/v1/spaces/{id}/members` | List members + pending invitations; invite/add by email with role (admin-only) |
| `PATCH` / `DELETE` | `/api/v1/spaces/{id}/members/{user_id}` | Change role (admin-only); remove member (admin) or leave (self) |
| `PATCH` / `DELETE` | `/api/v1/spaces/{id}/invitations/{email}` | Change invited role or cancel invitation (admin-only) |

### Tasks & Comments

| Method | Path | Notes |
|--------|------|-------|
| `GET` | `/api/v1/tasks`, `/tasks/summary` | Filtered task list (full vs compact paginated with `limit` ≤ 500, `offset`, `X-Total-Count`); supports `X-Space-Id: all` and strict query validation |
| `POST` | `/api/v1/tasks` | Create task (`Idempotency-Key`) |
| `POST` | `/api/v1/tasks/batch` | Atomic creation of 1–50 tasks in one project, optional `create_missing_sections` (`Idempotency-Key`) |
| `POST` | `/api/v1/tasks/batch-update` | Atomic field/move/label/status update across 1–50 tasks |
| `POST` | `/api/v1/tasks/batch-edit` | Atomic version-checked title/description edits across 1–50 tasks (`409` returns all conflicts) |
| `POST` | `/api/v1/tasks/arrange` | Reorder 2–200 open tasks within one section among their existing slots |
| `GET` / `PATCH` / `DELETE` | `/api/v1/tasks/{id}` | Read (including deleted), update (optional `expected_version`), soft-delete |
| `POST` | `/api/v1/tasks/{id}/restore` | Restore soft-deleted task |
| `POST` | `/api/v1/tasks/{id}/complete`, `/uncomplete` | Complete (optional closing `{comment}`, `Idempotency-Key`; clears status) or reopen |
| `GET` / `POST` | `/api/v1/tasks/{id}/comments` | List oldest first; add comment with optional atomic `set_section_id` / `set_status_id` (`Idempotency-Key`) |
| `PATCH` / `DELETE` | `/api/v1/tasks/{id}/comments/{cid}` | Edit or delete caller's own comment only (`403` otherwise) |
| `POST` | `/api/v1/tasks/{id}/move` | Move to `project_id`, `section_id`, and dense `index` (optional `expected_version`) |
| `POST` | `/api/v1/tasks/{id}/transfer` | Move task to another space of the user (all-spaces access required) |
| `GET` / `PATCH` / `DELETE` / `POST` | `/api/v1/tasks/positions`, `/{id}/position`, `/reorder` | Read, place, remove, or replace explicit context positions (used by frontend `ongoing` lane) |

**Shared task list filters** (strictly validated—unknown query params return `422` on `/tasks`, `/tasks/summary`, `/search`, and `/search/summary`): `project_id` (`inbox` or ID), `include_subprojects`, `section_id` (`none` or ID), `label_id`, `exclude_label_id`, `status_id` (`any`, `none`, or ID), `priority` (`1`–`4` or `none`), `due_date`, `due_date_from`, `due_date_to`, `has_due_date`, `someday`, `overdue`, `completed`, `completed_today`, `completed_within_days`, `updated_since`, `deleted`.

### Projects, Sections, Statuses, Labels, Search & Health

| Resource | Endpoints | Notes |
|----------|-----------|-------|
| **Projects** | `GET /projects`, `POST /projects`, `GET/PATCH/DELETE /projects/{id}`, `POST /projects/{id}/move` | `GET` supports `X-Space-Id: all`; `PATCH` updates `name`, `description`, or `position`; `DELETE` soft-deletes project's own tasks, deletes its sections and labels, and promotes subprojects to top-level |
| **Sections** | `GET /sections`, `POST /sections`, `PATCH /sections/{id}`, `POST /sections/rename`, `POST /sections/reorder`, `DELETE /sections/{id}` | `GET` supports `X-Space-Id: all`; `POST /sections/rename` atomically renames multiple sections (allowing swaps); `DELETE` supports `?tasks=delete` (default, soft-deletes tasks) or `?tasks=detach` (keeps tasks unsectioned) |
| **Statuses** | `GET /statuses`, `POST /statuses`, `PATCH/DELETE /statuses/{id}`, `POST /statuses/reorder` | `GET` supports `X-Space-Id: all` with open task counts; max 20 per space; `DELETE` clears `status_id` without bumping task versions |
| **Labels** | `GET /labels`, `POST /labels`, `GET/PATCH/DELETE /labels/{id}` | `GET` supports `X-Space-Id: all` and `?project_id=` (`inbox` or ID) for available labels; `PATCH` changes `name` and `color` only (scope is immutable) |
| **Search** | `GET /search?q=`, `GET /search/summary?q=` | Case-insensitive literal substring search (`%`/`_` escaped) across titles, descriptions, and comments (`limit` default 50, max 200); optional `project_id`, `completed`; supports `X-Space-Id: all`; `/summary` adds a match `snippet` |
| **Health** | `GET /api/v1/health` | Basic liveness check (`{"status": "healthy"}`) |

## Core Domain Rules & Invariants

### Concurrency, Locking & Versioning

- **Lock ordering:** Mutations lock task rows (`SELECT ... FOR UPDATE`, sorted by ID in batches) **before** locking positions, projects, or sections. Project and section deletions read affected task IDs and lock those task rows first before locking the project tree or removing positions—reversing this order deadlocks with concurrent task moves. Project tree mutations lock the `schema_version` row before locking all `projects` rows so empty-table concurrent creates serialize cleanly.
- **Task `version`:** Starts at `1`. Incremented on any task payload mutation (any field sent to `PATCH`, label/status/project/section changes, `POST /tasks/{id}/move` including pure reorders, completion/uncompletion, delete/restore, cross-space transfer, project/section cascade deletes, and `DELETE /sections/{id}?tasks=detach`). **Not** incremented by list-only ordering (`/arrange`, `/reorder`, `/position`), plain comments (without `set_section_id`/`set_status_id`), deleting a label or status, dropping unavailable labels during a project reparent, empty `PATCH` payloads, or idempotent no-ops (e.g. completing an already completed task).
- **Optimistic concurrency:** `expected_version` is supported on `PATCH /tasks/{id}`, `POST /tasks/{id}/move`, and `POST /tasks/batch-edit`. Mismatches return `409` containing the current task snapshot(s).
- **Attribution:** `created_by` and `updated_by` carry `{type, id, name}` (`user` or `agent`; `maintenance` sentinel for the `move_project` CLI).
- **Deleted tasks:** Readable via `GET /tasks/{id}` and restorable via `POST /tasks/{id}/restore` (returning to Inbox if their project was deleted); other mutations return `404` (except idempotent `DELETE /tasks/{id}` → `204` and `DELETE /tasks/{id}/position`).

### Schedule, Dates & Time Zone

- All stored and returned datetimes are naive UTC; clients must interpret them as UTC.
- `due_date` is a plain calendar date, the only date field on a task. `due_date` and `someday` are mutually exclusive (`422` if sent together); updating `due_date` (even to `null`) clears `someday`, and setting `someday: true` clears `due_date`.
- `has_due_date=true` selects dated tasks; `has_due_date=false` selects completely unscheduled tasks (no `due_date` and not `someday`). Someday tasks are never overdue.
- `overdue`, `completed_today`, and `completed_within_days` use the calendar days of the requesting user's time zone (`users.timezone`; for an agent, its owner's; `DEFAULT_TIMEZONE` when unset), converted to UTC ranges.

### Projects, Sections & Task Ordering

- Project nesting is strictly one level deep (`422` on deeper nesting or moving a parent under another project). Project names are unique per space (case/whitespace-insensitive) across all nesting levels; `"Inbox"` is reserved (`422`).
- Section names are unique per project (case/whitespace-insensitive).
- A project maintains a single `project` ordering context across all its tasks; sections group that list rather than owning separate orders.
- **Section/project consistency:** `POST /tasks` and `PATCH /tasks/{id}` infer `project_id` from `section_id` (rejecting mismatched pairs with `422`), and changing `project_id` alone clears `section_id`. By contrast, `POST /tasks/{id}/move` does not auto-infer `project_id` from `section_id` (requires them to match) and always bumps `version`.
- `POST /tasks/arrange` reorders open tasks within a single section among their existing slots without affecting other tasks or bumping versions; `POST /tasks/reorder` rewrites explicit positions for an entire context.

### Labels & Statuses

- **Label scoping:** A task may carry space labels (`project_id=NULL`), its own project's labels, and its parent project's labels (Inbox tasks carry space labels only). Uniqueness is enforced across labels visible together (space + ancestors + self + descendants) on label create/rename—**not** on project moves, so reparenting a project can occasionally create same-name parent/child labels. Moving a task or reparenting a project drops labels no longer in scope (note: project reparenting drops labels silently without bumping task versions or `updated_at`). Label scope cannot be changed after creation.
- **Label edits on tasks:** `PATCH /tasks/{id}` accepts either full replacement (`label_ids`) or concurrent-safe deltas (`labels_add`, `labels_remove`), not both (`422`).
- **Statuses:** Per-space ordered list (max 20, unique names). Tasks hold at most one optional `status_id`. Completing a task clears its status (reopening does not restore it), and completed tasks silently ignore status assignment. Deleting a status nulls `status_id` without bumping task versions.

### Comments, Bulk Operations & Idempotency

- **Comments:** Only the exact author (`actor_type` + `actor_id`) can edit or delete a comment (`403` otherwise); `edited` is derived dynamically (`updated_at - created_at > 1s`). Comment operations bump the task's `updated_at` (so `updated_since` catches activity) while leaving `version` and `updated_by` untouched. On `POST /tasks/{id}/comments`, `set_section_id: null` and `set_status_id: null` are no-ops (cannot clear via comment), and `set_status_id` on a completed task is silently ignored.
- **Idempotency (`Idempotency-Key`):** Supported on **4 routes**—`POST /tasks`, `POST /tasks/batch`, `POST /tasks/{id}/comments`, and `POST /tasks/{id}/complete`. Keys (`1`–`255` chars) are scoped per `(actor_id, key)` and hashed with the operation, target task ID (when applicable), and request body inside the same transaction. Matching replays return the cached response with `Idempotent-Replayed: true`; mismatched payloads return `422`; concurrent failure of the in-flight request returns `409`; failed requests do not consume the key; keys expire after 1 day.

### Cross-Space Moves

- **Single task (`POST /tasks/{id}/transfer`):** Runs in one transaction over the caller's own connection (requiring membership in both spaces). Preserves task ID, comments, and `ongoing` position; clears `section_id`; bumps `version` and `updated_at`; matches `status` by exact name (or clears); maps labels by name (preferring destination space/project scope, otherwise creating a space label in the destination).
- **Whole project CLI (`python -m theself.move_project`):** Runs via `ADMIN_DATABASE_URL` in one transaction. Moves any project without subprojects (including subprojects, which arrive as top-level projects in the destination) along with sections, all tasks (open/completed/deleted), positions, comments, and project-owned labels (mapping inherited space labels and statuses by name).

## Management CLIs

Run from `apps/web/backend/` using `uv run python -m ...`:

```bash
# Users & local session tokens
uv run python -m theself.users create --email <email> [--name "<name>"]
uv run python -m theself.users token --email <email>
uv run python -m theself.users first-project --email <email>

# Agent grants
uv run python -m theself.agents create --user <email> --name "<name>" [--space <name|id>] [--read-only] [--can-delete]
uv run python -m theself.agents list --user <email>
uv run python -m theself.agents revoke --id <grant-id>

# Manual OAuth 2.1 clients
uv run python -m theself.oauth add-client --name "<name>" --redirect-uri <uri>
uv run python -m theself.oauth list-clients
uv run python -m theself.oauth remove-client --id <client-id>

# Cross-space project migration (admin connection)
uv run python -m theself.move_project --from-space <id|name> --to-space <id|name> --project <id|name>
```

## Background Scheduler

APScheduler runs three periodic jobs:

- **Every minute:** Agent grant reconciler (cleanup, expiry/90-day-idle revocation, privilege repair, orphan MySQL account drop).
- **Every hour:** Purge idempotency keys older than 1 day across all space databases (via admin engine).
- **Every hour:** Purge OAuth authorization requests older than 1 day past expiry.

## Testing Strategy

Run `uv run --extra dev pytest -q` from `apps/web/backend/`. The suite has two tiers:

1. **Fast SQLite API/unit tests:** Use a shared in-memory SQLite database for both control and space schemas, a fake provisioner, and overridden auth (`get_principal` defaults to a test user; opt into real JWT/agent authentication with the `real_auth` fixture). The scheduler is not started.
   - **Critical footgun:** Never call `monkeypatch.undo()` inside a test—it restores the real MySQL provisioner and space-session factory, which can reach the local development MySQL server and drop active dev agent accounts. Use `with monkeypatch.context():` for temporary patches.
2. **MySQL integration tests (`tests/test_mysql_*.py`):** Run against the local MySQL container (`ADMIN_DATABASE_URL`) using throwaway databases (`testspace...`, `testcontrol...`) and prefixed accounts (`t...`, `x...`—distinct from `a...` so the dev server's reconciler does not drop them). They verify DB-enforced space/agent isolation, concurrent row locks and deadlock avoidance, schema migrations from v1 through the latest version, and `move_project`.
   - These tests **skip silently** when local MySQL is unreachable—always verify zero tests were skipped before committing.
