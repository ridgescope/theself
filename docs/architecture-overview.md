# Architecture Overview

## Repository Layout

The repository contains two independent packages under `apps/web/` rather than a unified monorepo build graph:

| Area | Source | Role |
|------|--------|------|
| Web frontend | `apps/web/frontend/` | Next.js SPA task-management UI |
| Backend API & MCP server | `apps/web/backend/` | FastAPI REST API, auth, OAuth 2.1 server, MCP endpoint, MySQL persistence |

## Product Model

`theself` is a task manager for individuals and small teams, operated both through the web UI and by LLM agents acting on a user's behalf.

- **Spaces** partition all operational data. Every user has one `personal` space and can create or join shared `organization` spaces (`owner`, shown as "Administrator", and `member` roles). Each space lives in its own MySQL database.
- **Projects** group tasks within a space. A project supports one level of subprojects, an optional plain-text description shown at the top of its page, and ordered **sections** (used either as Kanban stages or Roadmap phases). Tasks without a project live in the space's **Inbox**.
- **Tasks** carry a title, plain-text description, schedule (`due_date` or `someday`, mutually exclusive), priority (`1`–`4`), optional duration estimate (minutes), labels, optional workflow status, and a comment feed. Tasks can be completed, soft-deleted, and restored. Title and description edits support optimistic concurrency via `version` so humans and agents do not overwrite each other.
- **Labels** are scoped either to an entire space (usable on any task in the space) or to one project (usable on tasks in that project and its subprojects).
- **Statuses** (by default *In progress*, *Waiting*, *Review*, *Blocked*) are a per-space ordered list of optional states for open tasks. Completing a task clears its status.
- **Web views** include Inbox, Today (with an Ongoing lane), Upcoming, No date, Overdue, Completed, per-project pages (sections, subprojects, drag-and-drop, status/label filters), per-label views (URL-addressable), Search, and Settings. Tasks have shareable deep links (`&task=<id>`).
- **LLM agents** (Claude Code, Antigravity, Codex, ChatGPT Plugin and dots, or any Streamable HTTP MCP client) use the built-in MCP server with dedicated agent tokens or OAuth 2.1 grants, and are attributed on comments and task change metadata.

## Shared Architectural Rules

### Backend is the single system of record

- Every client talks directly to `apps/web/backend/`; there is no BFF or client-side sync layer.
- Users, spaces, memberships, invitations, agent grants, OAuth state, projects, sections, tasks, labels, statuses, and comments all live in MySQL.
- All business rules live in the REST API. The MCP server holds no separate domain logic—each tool resolves names to IDs, calls the REST API in-process with the caller's credentials, and returns compact JSON.

### Authentication by client type

- **Web app:** `HttpOnly` JWT cookie (`auth_token`) issued after Google OAuth sign-in.
- **Direct Google ID-token sign-in:** clients that authenticate with Google themselves can exchange a Google ID token for a Bearer JWT (`POST /api/v1/auth/google/mobile`).
- **LLM agents:** dedicated `ts_...` Bearer tokens backed by agent grants—either issued manually in Settings (or via CLI) or obtained through the backend's built-in OAuth 2.1 authorization server.
- Human sign-in is Google-only. New accounts require an email in `ALLOWED_EMAIL` or a pending organization invitation.

### Multi-space database isolation

- A central control database (`theselfcontrol`) stores accounts, spaces, memberships, invitations, agent grants, and OAuth metadata. Each space's operational tables live in its own MySQL database.
- Requests execute under the caller's own MySQL account (per-user for humans and all-spaces agent grants; per-grant for single-space agent grants), whose MySQL privileges cover only the spaces the caller may access. Isolation is enforced by MySQL itself, not only by application code.
- Clients target a space via the `X-Space-Id` header. Omitting it defaults to the user's personal space for humans and the grant's space for single-space agents; all-spaces agent grants must pass it explicitly on single-space operations. Listing and search endpoints also accept `X-Space-Id: all`.
- See [docs/web/backend/architecture.md](web/backend/architecture.md) ("Spaces & Database Isolation").

### Time zones and calendar days

- Every user has a time zone (`users.timezone`, an IANA name). Overdue, `completed_today`, and `completed_within_days` filters on the backend, the MCP `today` and `upcoming` views, and "today" in the web UI are evaluated as calendar days in that user's time zone (or the grant owner's time zone for an agent). Users without a saved time zone fall back to `DEFAULT_TIMEZONE` (`UTC` by default); the web app saves the browser's time zone on first sign-in, and users can change it in **Settings → Account**.
- All timestamps are stored and returned as naive UTC. The frontend computes "today" in the user's configured time zone regardless of browser time zone (only the Completed view buckets `completed_at` into calendar days using the browser's local time zone).

## Key Design Constraints

- **No external migration tool:** Space databases carry a `schema_version` row, and the backend applies idempotent startup migrations and missing foreign-key constraints to every space on boot, alongside additive startup checks on the control database ([docs/web/backend/architecture.md](web/backend/architecture.md), "Application Lifecycle & Schema Evolution").
- **Backend-first compatibility:** A newer backend must remain compatible with the previous web frontend during rolling updates. Additive response fields and optional request parameters are safe; breaking contract changes require a two-step rollout.
- **No long-lived open HTTP streams:** The backend must restart within seconds. Endpoints must not hold indefinite open connections (such as SSE streams or MCP subscription streams).
- **Query-parameter web routing:** The web frontend switches dashboard views via query parameters on `/` rather than separate Next.js route segments per view.

## Documentation Map

| Topic | Document |
|-------|----------|
| Agent-led local setup protocol | [docs/local-setup.md](local-setup.md) |
| User guide: web app and agent workflows | [docs/guide.md](guide.md) |
| Local dev workflow, pre-commit checks, change guides | [docs/development.md](development.md) |
| Backend REST API, database isolation, auth, OAuth 2.1, domain invariants | [docs/web/backend/architecture.md](web/backend/architecture.md) |
| Web frontend views, state management, UI patterns, backend contract | [docs/web/frontend/architecture.md](web/frontend/architecture.md) |
| LLM agents, MCP tools, skills, and testing | [docs/agents/architecture.md](agents/architecture.md) |
| Client-specific MCP setup guides | [Claude Code](agents/claude-code/INSTALL.md) · [Antigravity](agents/antigravity/INSTALL.md) · [Codex](agents/codex/INSTALL.md) · [ChatGPT Plugin](agents/chatgpt/INSTALL.md) · [Other clients](agents/other-clients.md) |
