# theself

A task manager for individuals and small teams, built to work alongside LLM agents (Claude Code, Antigravity, Codex, ChatGPT Plugin, or any Streamable HTTP MCP client).

You keep control of schedules, priorities, and project layout. Agents inspect the board, check for duplicates before creating tasks, log progress in comments with bot attribution, and use version checks so they do not overwrite concurrent edits.

![Project board with spaces, sections, statuses, and labels](docs/images/project-board.png)

![Task card showing structured description and an agent progress comment](docs/images/task-card-agent.png)

## Overview

- **Isolated spaces:** Every user has a personal space and can create shared organization spaces. Each space lives in its own MySQL database, with access enforced by MySQL accounts rather than application code alone.
- **Flat, agent-friendly model:** Projects (up to one level of subprojects), sections (Kanban stages or Roadmap phases), optional workflow statuses, space- and project-scoped labels, priorities (`1`–`4`), schedules (`due_date` or `someday`), duration estimates, and comments.
- **Built-in MCP server and OAuth 2.1:** 21 MCP tools mounted at `/mcp`, optimistic concurrency (`version`) on title/description edits, idempotent writes, and database-enforced isolation for single-space agent grants.
- **Explicit human–agent contract:** Client skills (`SKILL.md`) prevent agents from touching `theself` unless explicitly named or opted in per repository, leave dates to humans, and keep ongoing updates in comments. See **[Using theself](docs/guide.md)**.
- **Self-hosted stack:** Next.js web frontend, FastAPI backend (REST + MCP + OAuth 2.1), MySQL 8.

---

## Quickstart (Local)

**With a coding agent (Claude Code, Codex, Antigravity, or another):** tell it *"clone https://github.com/ridgescope/theself and bring theself up locally"*. It follows **[docs/local-setup.md](docs/local-setup.md)**, runs the shell steps itself, and walks you through the browser steps (Google Cloud Console, sign-in, and optional agent setup). The steps below do the same thing manually.

**Prerequisites:** Docker (with Compose), [uv](https://docs.astral.sh/uv/) (manages Python 3.12+), Node.js 20.9+ (24 LTS recommended), `git`, `curl`, and `lsof` (macOS and most Linux distributions include `curl` and `lsof`).

```bash
git clone https://github.com/ridgescope/theself.git && cd theself

# 1. Install dependencies once (frontend + backend)
(cd apps/web/frontend && npm ci)
(cd apps/web/backend && uv sync)

# 2. Start MySQL (localhost:20002), API & MCP (localhost:20001), and Web UI (localhost:20000)
./scripts/dev.sh start          # also: status, restart, stop
```

No `.env` file is needed to start the services—defaults target the local Docker MySQL container and `localhost`. Service logs go to `.logs/`.

3. Sign in. `theself` has no passwords; sign in with Google, or use a local session token to try it first.

### Sign in with Google

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Open **Google Auth Platform** (via the top search bar; in older console layouts, **APIs & Services → OAuth consent screen**) and configure it: any app name, your email as support and contact address, audience **External**. Under **Audience → Test users**, add the Google account you will sign in with (while the app is in *Testing*, only test users can sign in).
3. Under **Clients**, create a **Web application** OAuth client (older layout: **Credentials → Create credentials → OAuth client ID**) with this **Authorized redirect URI**:

   ```text
   http://localhost:20001/api/v1/auth/callback
   ```

   Leave JavaScript origins empty; no extra scopes are needed (`theself` requests only `openid email profile`). Copy the client ID and client secret immediately, or download the JSON—Google shows the secret only once.
4. From the repository root, create the backend's `.env` file:

   ```bash
   cp apps/web/backend/.env.example apps/web/backend/.env
   ```

   Set these three values in `apps/web/backend/.env`:

   ```ini
   GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=<client-secret>
   ALLOWED_EMAIL=you@gmail.com
   ```

   `ALLOWED_EMAIL` is a comma-separated list of Google addresses allowed to self-sign-up (it must match the test user above). Any other Google account is turned away unless it has a pending organization invitation.
5. Restart the backend and sign in:

   ```bash
   ./scripts/dev.sh restart
   ```

   Open `http://localhost:20000` and click **Sign in with Google**. Your first sign-in creates your user account and personal space.

### Or: sign in with a session token (no Google setup)

To try `theself` without setting up Google OAuth, create a user from the CLI and set its session cookie in your browser. With the services running, from the repository root:

```bash
(cd apps/web/backend && uv run python -m theself.users create --email you@example.com --name "Your Name")
(cd apps/web/backend && uv run python -m theself.users token --email you@example.com)
```

The second command prints a JWT starting with `eyJ`. Open `http://localhost:20000` (it shows the sign-in page), open the browser developer console, and run the snippet below with the printed token in place of `<token>`. Two `401` responses in the console are expected before sign-in, and Chrome or Firefox may ask you to type `allow pasting` first.

```js
document.cookie = "auth_token=<token>; path=/; max-age=31536000"
```

Reload the page to open the app. (You can also add the cookie manually under Application/Storage → Cookies: name `auth_token`, domain `localhost`, path `/`.) The token is valid for one year or until you click **Log out on all devices**. If you enable Google sign-in later, use the same email address so Google attaches to this account; log out first to reach the sign-in page.

### Default workspace data

- **Every new space** starts with 4 statuses (*In progress*, *Waiting*, *Review*, *Blocked*) and 5 space labels (`bug`, `feature`, `docs`, `infra`, `urgent`). Customize them anytime from the space's **`…` → Edit settings** menu in the sidebar.
- **Your personal space** starts with a sample project, **My First Project**, showing sections, priorities, statuses, labels, and human/agent comments. It is a regular project—edit, rename, or delete it freely.

---

## Connecting Agents (MCP)

Agents connect to the backend's MCP endpoint: `http://localhost:20001/mcp` in the local setup above.

### 1. Issue a Token

In the web app, open **Settings → Agents → New access**. Give the token the client's name (shown next to the bot icon on comments it posts), choose one space or **All my spaces**, pick its permissions, and click **Create**. Copy the `ts_...` token shown once.

![Settings → Agents: an access for Claude Code, and its token shown once](docs/images/settings-agents.png)

Or issue one from the CLI:

```bash
(cd apps/web/backend && uv run python -m theself.agents create --user you@example.com --name "Claude Code" [--space Acme] [--read-only] [--can-delete])
```

### 2. Connect Your Client and Install the Skill

**Claude Code** (full guide: [docs/agents/claude-code/INSTALL.md](docs/agents/claude-code/INSTALL.md)):

```bash
read -rs THESELF_TOKEN   # paste token without saving it to shell history
claude mcp add --transport http --scope user theself http://localhost:20001/mcp --header "Authorization: Bearer $THESELF_TOKEN"
unset THESELF_TOKEN
claude mcp list          # theself: ✓ Connected
# Already have `theself` connected to another instance? Use `--scope local` in one directory
# instead of replacing your user-scope entry.

# Install the skill (or use `ln -sf "$(pwd)/..."` to stay synced on git pull)
mkdir -p ~/.claude/skills/theself && cp docs/agents/claude-code/theself/SKILL.md ~/.claude/skills/theself/SKILL.md
```

**Antigravity (`agy`)** (full guide: [docs/agents/antigravity/INSTALL.md](docs/agents/antigravity/INSTALL.md)):

```bash
read -rs THESELF_TOKEN
agy mcp add --type http --header "Authorization: Bearer $THESELF_TOKEN" theself http://localhost:20001/mcp
unset THESELF_TOKEN

mkdir -p ~/.gemini/config/skills/theself && cp docs/agents/antigravity/theself/SKILL.md ~/.gemini/config/skills/theself/SKILL.md
```

- **Codex:** reuses an installed ChatGPT Plugin automatically (install the skill only), or connects directly with its own token via `codex mcp add` — see [docs/agents/codex/INSTALL.md](docs/agents/codex/INSTALL.md).
- **ChatGPT Plugin (and dots):** connects via OAuth 2.1 over HTTPS (not `localhost`) and exposes `theself` to Codex on the same OpenAI account — see [docs/agents/chatgpt/INSTALL.md](docs/agents/chatgpt/INSTALL.md).
- **Other MCP clients (Cursor, Windsurf, etc.):** any Streamable HTTP MCP client works — see [docs/agents/other-clients.md](docs/agents/other-clients.md).

### 3. Verify the Connection

Start a new agent session (or run `/skills reload` in Antigravity) and try:

1. **Inspect your workspace:** *"What spaces, projects, statuses, and labels do I have in theself?"*
2. **Create and comment on a task:** *"Create a P2 task in theself in my Personal Inbox: 'Test agent workflow', mark it In progress, and leave a comment."* Open the returned task link (`&task=...`) to see the agent badge in the web UI.
3. **Check opt-in safety:** in any directory without a repository marker, ask *"Create a task to refactor utils"* (without naming `theself`) — the agent should ask *"in theself?"* instead of calling `theself` silently.

To bind a code repository to a project so you do not have to name `theself` in every prompt, add one line to that repo's instruction file (`CLAUDE.md` / `AGENTS.md` / `GEMINI.md` / `AGENTS.override.md`):

```text
Tasks: theself, space Acme, project API.
```

See **[docs/guide.md](docs/guide.md)** for workflows, the human–agent contract, token security, and example prompts.

---

## Documentation

### Using theself

- **[Local Setup Guide (for Coding Agents)](docs/local-setup.md)** — step-by-step local setup protocol for agents guiding a user
- **[Using theself](docs/guide.md)** — data model, Kanban vs Roadmap, web app features, human–agent contract, repo binding, token security, and example prompts
- **Connecting agents:** [Claude Code](docs/agents/claude-code/INSTALL.md) · [Antigravity](docs/agents/antigravity/INSTALL.md) · [Codex](docs/agents/codex/INSTALL.md) · [ChatGPT Plugin](docs/agents/chatgpt/INSTALL.md) · [Other MCP clients](docs/agents/other-clients.md)

### Development and Architecture

- **[Architecture Overview](docs/architecture-overview.md)** — package map, product model, and shared invariants
- **[Development Guide](docs/development.md)** — local workflow, pre-commit checks, and cross-layer change guides
- **Component docs:** [Backend API & Isolation](docs/web/backend/architecture.md) · [Web Frontend](docs/web/frontend/architecture.md) · [Agents & MCP Internals](docs/agents/architecture.md)

---

## Repository Structure

```text
README.md                         # Quickstart, screenshots, and documentation map
apps/
└── web/
    ├── backend/                  # FastAPI: REST API, MCP server, OAuth 2.1, .env.example
    └── frontend/                 # Next.js web application
infra/
└── docker-compose.yml            # Local MySQL 8 container
scripts/
├── dev.sh                        # Start/stop/status/restart local services
└── mcp_local.sh                  # Point Claude Code in one directory at localhost MCP
docs/
├── guide.md                      # User guide: web app and agent workflows
├── local-setup.md                # Agent-led local setup protocol
├── architecture-overview.md      # System overview and shared constraints
├── development.md                # Contributor workflow and verification checks
├── agents/
│   ├── claude-code/              # INSTALL.md + SKILL.md
│   ├── antigravity/              # INSTALL.md + SKILL.md
│   ├── codex/                    # INSTALL.md + SKILL.md + openai.yaml
│   ├── chatgpt/                  # INSTALL.md (ChatGPT Plugin via OAuth 2.1)
│   ├── other-clients.md          # Generic Streamable HTTP MCP clients
│   └── architecture.md           # Agent & MCP internals (for contributors)
├── web/                          # Backend & frontend architecture docs
└── images/                       # Screenshots used in README
```

---

## License

`theself` is source-available under the [Functional Source License, Version 1.1, MIT Future License](LICENSE.md) (`FSL-1.1-MIT`).

- **You may** use it, run it for yourself or inside your company, modify it, and redistribute it for any non-competing purpose.
- **You may not** offer it to others as a commercial product or service that substitutes for `theself` or provides the same or substantially similar functionality.
- **After two years**, each version converts to the MIT license.

The license text in [LICENSE.md](LICENSE.md) governs; this summary is informational only.
