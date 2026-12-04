# Agents & MCP Architecture

LLM agents (Claude Code, Antigravity, Codex, ChatGPT Plugin and dots, or any Streamable HTTP MCP client) manage tasks in `theself` through the backend's built-in MCP server. This document covers the end-to-end architecture, the 21-tool MCP surface, skill conventions, isolating local testing from another instance, and verification procedures. For backend security internals (MySQL grant isolation, REST permissions, OAuth 2.1 protocol, and ASGI hosting), see [docs/web/backend/architecture.md](../web/backend/architecture.md).

## Architecture Overview

```text
 User in an agent session
        │  "Create a task in theself: ..."
        ▼
 Client skill (Claude Code / Antigravity / Codex)  Trigger rules & workflow conventions
        │                                     (ChatGPT uses MCP server INSTRUCTIONS instead)
        ▼
 MCP client ── Authorization: Bearer ts_... ──► /mcp  (personal token or OAuth access token)
                                                  │
 MCP server (in-process in backend)               │  21 tools, name resolution, compact JSON
        │  each tool calls REST in-process over ASGI with caller's token & X-Space-Id
        ▼
 REST API (/api/v1)                           @agent_access rights, spaces, versions, idempotency
        │  runs as grant's MySQL account (single-space) or owner's account (all-spaces)
        ▼
 MySQL space database                         Database-enforced isolation boundary
```

| Layer | Responsibility | Source / Location |
|-------|----------------|-------------------|
| Client skill | Trigger rules, repository mapping, task-writing & workflow conventions | Repo: `docs/agents/{claude-code,antigravity,codex}/theself/SKILL.md`; user installs: `~/.claude/skills/theself/`, `~/.gemini/config/skills/theself/`, `~/.agents/skills/theself/` (Codex also supports repo-local `.agents/skills/theself/`) |
| Server instructions | Concise conventions sent on MCP connect for skill-less clients (ChatGPT) | `INSTRUCTIONS` in `apps/web/backend/src/theself/mcp_server/server.py` |
| MCP tools | Name-to-ID resolution, compact agent-friendly inputs/outputs, error formatting | `apps/web/backend/src/theself/mcp_server/` |
| REST API | All business rules, permissions (`@agent_access`), optimistic versioning, idempotency | `apps/web/backend/src/theself/routers/`, `auth.py`, `idempotency.py` |
| Grants & OAuth 2.1 | Token issuance/revocation, per-grant MySQL accounts, OAuth consent & token rotation | `apps/web/backend/src/theself/agents.py`, `oauth.py`, `spaces.py` ([backend architecture](../web/backend/architecture.md)) |

### Design Invariants

1. **Single source of domain rules:** The MCP server enforces no separate business rules. Every tool resolves names to IDs, calls the REST API with the caller's token, and trims the response. New domain rules belong in REST so the web UI and agents follow identical invariants.
2. **Atomic operations:** Multi-step workflows (comment + section/status update, complete + closing note, bulk task creation/updates/edits) execute as single REST transactions so failures never leave partial state and retries do not duplicate data.
3. **Human–agent coexistence:** Title and description edits require `expected_version` (conflicts return the latest task snapshot for merging); progress updates belong in comments, which never conflict with field edits.
4. **Compact responses:** Listing tools return compact JSON summaries (names instead of IDs, optional previews, empty fields omitted); full descriptions and comments are loaded on demand via `get_task`.
5. **No guessing:** Ambiguous names fail with an error listing matching candidates; generic task prompts without naming `theself` or a repo marker never touch `theself`.
6. **No event streams:** The MCP server runs stateless JSON-over-HTTP only (`GET /mcp` returns `405`; `subscriptions=False`) so clients never hold open connections across backend restarts.

## MCP Tool Inventory (21 Tools)

All 21 tools declare MCP annotations with `openWorldHint=False`: **5 `READ`**, **14 `WRITE`**, and **2 `DELETE`** (destructive: `delete_task` and `delete_comment`).

### Multi-Space Rule

When an agent holds an all-spaces grant and omits `space`:
- **Always cross-space:** `get_workspace_overview` (accepts optional `space` to narrow to one).
- **Cross-space unless filtered:** `list_tasks` (requires `space` when passing `offset`, `project`, `label`, `exclude_label`, or a named `status` other than `"any"`/`"none"`), `search_tasks` (requires `space` when filtering by `project`).
- **Always requires `space`:** `get_project_board`, `get_task`, and all 16 write/delete tools (including `manage_sections(action="list")` and `manage_labels(action="list")`).

For a single-space grant, `space` is optional and defaults to the grant's space.

### Tools Reference

| Tool | Kind | Purpose, Key Limits & Notes | Backing REST Endpoints |
|------|------|-----------------------------|------------------------|
| `get_workspace_overview` | `READ` | Access rights, permitted spaces (or one via optional `space`), nested projects (with open counts, sections, project-owned labels), space labels, statuses, `web_url` | `/auth/agent`, `/spaces`, `/projects`, `/sections`, `/labels`, `/statuses`, `/tasks/summary` |
| `get_project_board` | `READ` | One project (or `"inbox"`) grouped by sections + unsectioned (+ optional subprojects), project description, available labels; filters (`section`, `priority`, `status`, `label`, `exclude_label`, `updated_since`, `include_completed`, `include_subprojects`, `include_preview`); `limit` 1–200 (default 100), `offset` | `/tasks/summary`, `/sections`, `/labels` (+ `/statuses` if filtered) |
| `list_tasks` | `READ` | Cross-project views (`inbox`, `today`, `overdue`, `upcoming`, `no_date`, `all`) or flat project list (`include_subprojects`); filters (`priority`, `status`, `label`, `exclude_label`, `updated_since`, `include_completed`); `limit` 1–200 (default 50), `offset` (single-space) | `/tasks/summary` (+ `/auth/me` for `today`/`upcoming` timezone) |
| `search_tasks` | `READ` | Literal substring search across titles, descriptions, and comments with match snippet; `status` filters completion (`open` \| `completed` \| `all`, default `open`); `limit` 1–100 (default 20) | `/search/summary` |
| `get_task` | `READ` | Fetch 1–25 tasks in full (including soft-deleted tasks) with comments and `web_url` | `/tasks/{id}`, `/tasks/{id}/comments` |
| `create_tasks` | `WRITE` | Atomically create 1–25 tasks in one project (or `"inbox"`); sections by name or ID; optional `create_missing_sections`, `duration` (≥1 min), `idempotency_key`; returns per-task `web_url` (plus `project_url` if >1 created) | `POST /tasks/batch` |
| `update_task` | `WRITE` | Partial update; `title`/`description` require `expected_version` (conflicts return full current task); supports `duration` (`0` removes), `status` (`"none"` clears), `labels_add`/`labels_remove` | `PATCH /tasks/{id}` |
| `update_tasks` | `WRITE` | Atomic identical update across 1–25 tasks (project, section, schedule, priority, status, label deltas; does not set `duration`) | `POST /tasks/batch-update` |
| `edit_tasks` | `WRITE` | Atomic version-checked title/description edits across 1–25 tasks (conflicts return all conflicting tasks) | `POST /tasks/batch-edit` |
| `reorder_tasks` | `WRITE` | Reorder 2–200 open tasks within one section (or unsectioned in one project) among their existing slots without changing task versions | `POST /tasks/arrange` |
| `add_comment` | `WRITE` | Add progress comment; optional atomic `set_section` and/or `set_status` (`"none"` rejected); `idempotency_key`; returns `web_url` | `POST /tasks/{id}/comments` |
| `edit_comment` | `WRITE` | Edit text of the agent's own comment (`403` on others') | `PATCH /tasks/{id}/comments/{comment_id}` |
| `delete_comment` | `DELETE` | Delete the agent's own comment (`403` on others'; destructive MCP hint, though REST requires only `can_write`) | `DELETE /tasks/{id}/comments/{comment_id}` |
| `move_task` | `WRITE` | Move task to project (`"inbox"`), section (`"none"`), and position (`top`, `bottom`, or index); automatically retries version conflicts (up to 3 attempts total) | `GET /tasks/{id}`, `POST /tasks/{id}/move` |
| `complete_task` | `WRITE` | Mark complete (clears status) with optional closing `comment` in the same transaction; `idempotency_key` | `POST /tasks/{id}/complete` |
| `reopen_task` | `WRITE` | Reopen a completed task (does not restore prior status) | `POST /tasks/{id}/uncomplete` |
| `manage_sections` | `WRITE` | `list`, `create`, `rename` (single or atomic multi-rename map), `reorder`, `collapse`, `expand`, `delete` (always detaches tasks, keeping them in the project) | `/sections`, `/sections/{id}`, `/sections/rename`, `/sections/reorder`, `DELETE /sections/{id}?tasks=detach` |
| `manage_projects` | `WRITE` | `create` (top-level or subproject, with description), `rename`, `describe` (`""` clears), `move` (parent/`"top"` + position); no list or delete | `/projects`, `/projects/{id}`, `/projects/{id}/move` |
| `manage_labels` | `WRITE` | `list`, `create` (space-wide or project-scoped), `rename`, `recolor`; no delete | `/labels`, `/labels/{id}` |
| `delete_task` | `DELETE` | Soft-delete task (requires grant with `can_write` + `can_delete`) | `DELETE /tasks/{id}` |
| `restore_task` | `WRITE` | Restore soft-deleted task (returns to Inbox if its project was deleted) | `POST /tasks/{id}/restore` |

### Behavioral Details

- **`list_tasks` views vs web views:** `today` returns strictly tasks due today (excluding overdue), `upcoming` excludes today/overdue/someday, and `no_date` excludes `someday`—all evaluated in the grant owner's time zone (`GET /auth/me`). By contrast, the web Today view combines today + overdue, and web Upcoming includes overdue, today, and someday.
- **MCP vs REST capability boundary:** MCP deliberately omits destructive structural actions and cross-space moves (deleting projects, deleting sections with their tasks, deleting labels/statuses, editing space statuses, and `POST /tasks/{id}/transfer`). Those remain available via REST if a grant has the needed permissions; account, grant, OAuth consent, and organization/member endpoints are strictly human-only (`403` to all agents).
- **Tighter per-call limits than REST:** Task batches cap at 25 (vs 50 in REST), list/board `limit` caps at 200 (vs 500), and search `limit` caps at 100 (vs 200).
- **Annotation trade-offs:** `delete_comment` carries `destructiveHint=True` even though REST requires only `can_write`. Conversely, `manage_sections(action="list")` and `manage_labels(action="list")` share `WRITE`-annotated tools, so clients that confirm writes (like ChatGPT) prompt on those `list` calls too.
- **Name resolution and `idempotency_key`:** Names match case-insensitively and trimmed (`space`, `project`, `section`, `label`, `status`; labels resolve inside the target project's scope when known). Because name lookup runs before REST checks `Idempotency-Key`, retrying after an entity was renamed fails at lookup with a reminder to inspect whether the first call already succeeded.
- **`web_url` links:** Single-task responses include the direct deep link (`/?space=<sid>[&view=project-<pid>]&task=<id>`), matching the web app's "Copy link to task" format.

## Skills & Server Instructions

Claude Code, Antigravity, and Codex load a Markdown skill (`SKILL.md`). Frontmatter `description` controls when the model selects the skill; the body loads on selection. Codex also supports explicit `$theself` invocation and UI metadata in `agents/openai.yaml` while keeping implicit selection enabled.

- **Explicit opt-in rule:** `theself` applies **only** when explicitly named in the conversation, declared in the repository's instruction file (`Tasks: theself, space X, project Y`), or when continuing work already tied to a `theself` task. Marker files are client-specific: Claude Code reads `CLAUDE.md` or `AGENTS.md`; Antigravity reads `AGENTS.md` or `GEMINI.md`; Codex reads applicable `AGENTS.md` or `AGENTS.override.md` instructions. Generic task prompts without a marker prompt the agent to ask first.
- **Keeping skills and server instructions in sync:** The three skills in `docs/agents/{claude-code,antigravity,codex}/theself/SKILL.md` share an identical workflow body from `## Starting a session and picking work` onward, differing only in frontmatter, tool discovery, and repository marker filenames. Rules needed by skill-less clients (like ChatGPT) also belong in `INSTRUCTIONS` in `mcp_server/server.py`. Sync is manual—update all copies together.
- **Statuses, labels, sections, and project descriptions:** Agents apply fitting labels offered by the project; they may propose a missing label (fitting several tasks) or sections (when ~15+ unsectioned open tasks fall into clear groups) once, waiting for user approval and never repeating a declined suggestion. Project descriptions are human-owned and edited only when explicitly requested.

## Connecting Clients & Local Testing Isolation

Client setup guides:
- [Claude Code](claude-code/INSTALL.md)
- [Antigravity](antigravity/INSTALL.md)
- [Codex](codex/INSTALL.md)
- [ChatGPT Plugin (and dots)](chatgpt/INSTALL.md)
- [Other Streamable HTTP MCP clients](other-clients.md)

Issue a separate grant per client so comment attribution identifies the client and each grant can be revoked independently.

### Token Scope Across Instances

Personal tokens (`ts_...`) do not encode a server URL; validity is checked against the control database of whichever server receives the request:

- A token issued by one instance does not exist in another.
- **OAuth tokens** are bound to one server URL as well: `/mcp` checks that `grant.resource` matches `API_URL/mcp`.
- Always check the configured server URL before running write tests rather than relying on auth failures to distinguish instances.

### Isolating Local Testing From a Live Instance

- **Claude Code:** If your user-scope `theself` entry points at a live instance, configure a dedicated empty testing directory at **local scope** pointing to `http://localhost:20001/mcp` (local scope overrides user scope for the same server name). Run `./scripts/mcp_local.sh <testing-dir>` to revoke any prior local test grant, issue a fresh one, and write the local-scope MCP entry.
- **Antigravity:** Global config (`~/.gemini/config/mcp_config.json`) takes precedence over a workspace `.agents/mcp_config.json` entry of the same name (the opposite of Claude Code). If global `theself` points to a live instance, switch the global config temporarily when testing against `localhost` (see [docs/agents/antigravity/INSTALL.md](antigravity/INSTALL.md)). `scripts/mcp_local.sh` configures Claude Code only.
- **Codex:** In a dedicated trusted testing directory, override `mcp_servers.theself` in `.codex/config.toml` with `http://localhost:20001/mcp` and a separate `bearer_token_env_var = "THESELF_LOCAL_TOKEN"`:
  ```toml
  [mcp_servers.theself]
  url = "http://localhost:20001/mcp"
  bearer_token_env_var = "THESELF_LOCAL_TOKEN"
  ```
  Trusted project config overrides `~/.codex/config.toml` (untrusted directories ignore project config). Verify the active URL with `codex mcp get theself` and `/mcp` before running write tests. **Watch for `codex_apps`:** if the ChatGPT Plugin is also installed on the same OpenAI account, Codex exposes `codex_apps.theself.*` alongside `[mcp_servers.theself]`—disable the app connector or confirm `web_url` starts with `http://localhost:20000` before testing writes.
- **ChatGPT Plugin:** Connects only over HTTPS to an internet-reachable instance (cannot reach `localhost`). Test the OAuth backend locally with a manually registered client (below).

Note that while MCP server URLs can be isolated per directory in Claude Code, the installed `SKILL.md` is shared globally across sessions.

## Testing

1. **Automated backend suite:** Run `cd apps/web/backend && uv run --extra dev pytest -q` (verify zero skipped tests so MySQL isolation tests run alongside SQLite MCP/OAuth/agent tests; see [docs/development.md](../development.md)).
2. **Direct MCP JSON-RPC call (local):**
   ```bash
   TOKEN=$(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name check --read-only)
   curl -s -m 20 -X POST http://localhost:20001/mcp \
     -H "Authorization: Bearer $TOKEN" -H 'Accept: application/json, text/event-stream' -H 'Content-Type: application/json' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_tasks","arguments":{"view":"today"}}}'
   ```
   Inspect `result.content[0].text` and `result.isError`, then revoke the test grant (`cd apps/web/backend && uv run python -m theself.agents revoke --id <id>`).
3. **End-to-end skill and trigger verification (Claude Code):** Run in an empty local testing directory configured via `scripts/mcp_local.sh` (only run read-only checks outside that directory if user scope points to a live instance):
   ```bash
   cd <testing-dir> && claude -p "What do I have in theself for today?" \
     --allowedTools 'mcp__theself__*,Skill' --output-format stream-json --verbose
   ```
   Verify the trigger matrix after skill edits:
   - Generic task prompt without mentioning `theself` in an unmarked directory → skill not loaded; agent asks whether `theself` was meant.
   - Prompt naming `theself` with a project → skill loaded; tools invoked.
   - Prompt naming `theself` to create a task with no project/space → overview + search, then asks for space/project without creating.
   - Generic task prompt inside a repo containing `Tasks: theself, ...` (use a read-only prompt if pointing at a live instance) → skill loads without repeating `theself`.
   - Request naming another tracker (e.g. Jira) → skill not loaded.
4. **Inspecting results in the local web UI:** Sign in locally with a session cookie ([docs/development.md](../development.md), "Creating a Local User and Signing In"). Agent comments show the bot icon next to the author name; task cards omit creator/updater metadata (visible via API/`get_task`).
5. **Testing the OAuth 2.1 flow locally:** Run `tests/test_oauth.py`, or register a temporary local client:
   ```bash
   cd apps/web/backend
   uv run python -m theself.oauth add-client --name "Local test" --redirect-uri http://localhost:20999/callback
   # In a browser signed in locally, open with your own PKCE S256 pair:
   #   http://localhost:20001/oauth/authorize?response_type=code&client_id=<id>&redirect_uri=http%3A%2F%2Flocalhost%3A20999%2Fcallback&state=x&code_challenge=<challenge>&code_challenge_method=S256
   # Click Allow; capture `code` from the redirect to localhost:20999 and exchange it:
   curl -s -m 10 -X POST http://localhost:20001/oauth/token -d grant_type=authorization_code \
     -d client_id=<id> -d code=<code> -d redirect_uri=http://localhost:20999/callback -d code_verifier=<verifier>
   uv run python -m theself.oauth remove-client --id <id>   # revoke any issued grant separately
   ```
   `remove-client` deletes the client registration only; revoke any issued grant in Settings or via `theself.agents revoke`. Testing mid-flow Google sign-in requires Google OAuth configured in `.env`.

## Where To Change What

| Goal | Edit | Follow-up |
|------|------|-----------|
| Change skill trigger or agent conventions | All applicable `docs/agents/{claude-code,antigravity,codex}/theself/SKILL.md` (and `INSTRUCTIONS` in `mcp_server/server.py` if all clients need it) | Reinstall affected skills; re-run trigger checks |
| Change MCP tool inputs, outputs, or annotations | `apps/web/backend/src/theself/mcp_server/` | Update MCP tests and the tool table in this doc; click Refresh in ChatGPT if connected |
| Change what agents are allowed to do | REST `@agent_access` decorator in `routers/` / `auth.py` | Update agent permission tests (all data routes must be explicitly marked) |
| Add a capability missing from REST | Add/update REST endpoint first, then expose via MCP tool | Test both REST and MCP layers; update backend + agent docs |
| Change OAuth client allowlist or lifetimes | `oauth.py` / `OAUTH_CLIENT_HOSTS` | Update OAuth tests and [backend architecture](../web/backend/architecture.md) |
| Add a new MCP client | Add `docs/agents/<client>/INSTALL.md` (and `SKILL.md` if supported); issue a dedicated grant | Verify connection and trigger behavior |
