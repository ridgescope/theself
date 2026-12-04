# Local Setup Guide (for Coding Agents)

Protocol for a coding agent (Claude Code, Codex, Antigravity, or another) when the user asks to bring `theself` up locally. You run every shell step yourself; the user handles only browser actions, Google Cloud Console steps, and decisions, one step at a time. The manual equivalent for a human working alone is in [README.md](../README.md) ("Quickstart (Local)").

Verified end-to-end on macOS in December 2026. Google Cloud Console button labels reflect the console UI as of then.

## Working Rules

- **Run shell steps yourself.** Cloning, installing dependencies, starting services, writing `.env`, restarting, and checking health—never ask the user to run a command you can run.
- **Ask the user only for decisions or browser actions** (which Google account to use, which permissions to grant an agent, clicks in Google Cloud Console). State why in one line.
- **One browser screen per message.** Give exact values to enter, then wait for a screenshot or confirmation before giving the next step. If the user sends a screenshot and the console layout differs from this guide, follow what you see on screen.
- **Verify every step before moving on**, using the check listed for it, and report what you verified.
- **Batch values per step.** Ask for the Google Client ID, Client Secret, and email together in one message so you only write `.env` and restart once.
- **Handle secrets safely.** If the user pastes a secret in chat (client secret or agent token), write it directly where it belongs—do not refuse or bounce them back to edit files manually. Never echo secrets back in replies, notes, or command output (report length if needed). Note that `claude mcp list`, `claude mcp get`, and `.logs/backend.log` can contain secrets; redact before quoting.
- **Use the user's language**, keeping UI labels, commands, and form values exact as written here.
- **Never delete data without confirmation:** Docker volumes, databases, or an existing MCP entry pointing to another instance.
- **Clean up data-less leftovers from earlier runs of `theself` yourself, and tell the user what you cleared:** lingering `theself` processes on ports `20000`–`20002`, its `theself-mysql` container/network, or a local-scope MCP entry for `http://localhost:20001/mcp` whose token belonged to an old database. Verify ownership first (process command line, container name, MCP server URL); if something belongs to anything else, ask the user.

## 0. Preflight Checks

```bash
docker --version && docker compose version
uv --version && node --version && npm --version
lsof -nP -iTCP:20000-20002 -sTCP:LISTEN          # empty: all three ports are free
docker ps -a --filter name=theself-mysql
docker volume ls --filter name=theself-local
```

- **Required tools:** Docker (with Compose), [uv](https://docs.astral.sh/uv/) (downloads Python 3.12+ automatically), Node.js 20.9+, `git`, `curl`, `lsof`. If anything is missing, tell the user what is missing and how to install it; do not install system packages unasked.
- **Fixed ports `20000` (frontend), `20001` (API & MCP), `20002` (MySQL) must be free.** If a port is occupied, inspect the process (`ps -o command= -p <pid>` and its working directory). If it is a leftover `theself` backend/frontend process (even from a deleted checkout), stop it and inform the user. Stop a leftover `theself-mysql` container with `./scripts/dev.sh stop` (or `docker rm -f theself-mysql`). For anything unrelated to `theself`, ask the user.
- **Existing volume `theself-local_mysql_data` contains previous `theself` data.** Ask the user whether to keep it (preserving prior users and tasks) or wipe it for a clean start (`docker volume rm theself-local_mysql_data`, after stopping services). Never remove a data volume unasked.

## 1. Clone the Repository

If already inside a checkout (`scripts/dev.sh` exists), skip this step. Otherwise:

```bash
git clone https://github.com/ridgescope/theself.git && cd theself
```

## 2. Install Dependencies and Start Services

```bash
(cd apps/web/frontend && npm ci)
(cd apps/web/backend && uv sync)
./scripts/dev.sh start
```

The backend initializes its databases and tables automatically on boot—there are no manual migrations to run. Verify all three services:

```bash
./scripts/dev.sh status                                                # three lines with ✅
curl -s -m 10 http://localhost:20001/api/v1/health                     # {"status":"healthy"}
curl -s -m 10 -o /dev/null -w '%{http_code}\n' http://localhost:20000  # 200
```

Logs are written to `.logs/backend.log` and `.logs/frontend.log`. Known harmless warnings you can ignore: npm audit notices on dev/linter dependencies, MySQL deprecation warnings about `mysql_native_password`, and Next.js warnings about an unrelated lockfile in a parent directory.

## 3. Sign In

`theself` has no passwords. Ask the user which sign-in method they want:

- **Google OAuth** (standard setup; ~10 minutes once in Google Cloud Console) → Section 3A.
- **Local session token** (~2 minutes, no Google setup; quick way to try the app) → Section 3B.

### 3A. Google OAuth

**First, prepare `.env` and confirm the unconfigured redirect:**

```bash
cp apps/web/backend/.env.example apps/web/backend/.env      # gitignored
curl -s -m 10 -o /dev/null -w '%{redirect_url}\n' http://localhost:20001/api/v1/auth/google
# Expected: http://localhost:20000/login?error=google_not_configured
```

**Guide the user through Google Cloud Console, one step per message.** Confirm which Google account they will sign in with first—that exact address must go into both **Test users** and `ALLOWED_EMAIL`.

1. **Open <https://console.cloud.google.com/>** signed in to that Google account (verify via the avatar at top right). First-time users will be asked to choose a country and accept terms of service.
2. **Create a project:** Click the project picker at top left (next to "Google Cloud") → **New project** → name it `theself` (leave "Organization" as offered if using Google Workspace) → **Create** → click **Select project** in the notification (or select it from the picker). Confirm the top picker shows `theself`.
3. **Configure Google Auth Platform:** Search `Google Auth Platform` in the top search bar, open it, and click **Get started**, advancing with **Next** on each step:
   - *App Information:* App name `theself`, User support email: their email.
   - *Audience:* **External** (Google Workspace users also see **Internal**; choose it only if no external account will ever sign in, in which case skip step 5).
   - *Contact Information:* their email.
   - *Finish:* Agree to the Google API Services User Data Policy → **Continue** → **Create**. Wait for "OAuth configuration created!".
4. **Create the OAuth client:** Click **Create OAuth client** (from Overview, or **Clients → Create client**):
   - Application type: **Web application**; any name.
   - Authorized JavaScript origins: leave empty.
   - Authorized redirect URIs → **Add URI**, exact value:

     ```text
     http://localhost:20001/api/v1/auth/callback
     ```

   - "Use this client for an AI-powered agent": leave unchecked.

   Click **Create**. Copy both **Client ID** and **Client secret** (or click **Download JSON**) before closing the modal—Google shows the secret only once.
5. **Add test user** (*External* audience only): **Audience → Test users → Add users** → add the Google email they will sign in with. While the app is in *Testing*, only test users can sign in.
6. **Request all three values in one message:** Client ID, Client secret, and Google email. (If they prefer not to paste the secret in chat, give them the file path `apps/web/backend/.env` and the three variable names.)

**Write the three values into `apps/web/backend/.env`** (no quotes or spaces around `=`, leaving other lines intact):

```ini
GOOGLE_CLIENT_ID=<client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client-secret>
ALLOWED_EMAIL=<google-email>
```

Restart so the backend reloads `.env` (uvicorn `--reload` watches code, not `.env`), then verify the redirect URL:

```bash
./scripts/dev.sh restart
curl -s -m 10 -o /dev/null -w '%{redirect_url}\n' http://localhost:20001/api/v1/auth/google
```

Confirm the URL starts with `https://accounts.google.com/` and includes the given `client_id` and `redirect_uri=http%3A%2F%2Flocalhost%3A20001%2Fapi%2Fv1%2Fauth%2Fcallback`. (Whether the secret and redirect URI match Google's side is only confirmed during actual sign-in.)

**Have the user sign in:** Open <http://localhost:20000>, click **Sign in with Google**, and pick their account. Google may show an "unverified app" screen (because the app is in *Testing*)—click **Continue** and allow name, email, and profile picture. The app opens.

**Verify** the user was created (Section 6). If sign-in failed:

| What the user sees | Cause | Fix |
|--------------------|-------|-----|
| Login page: `"Google sign-in is not set up on this server"` | Backend has no `GOOGLE_CLIENT_ID` | Check `apps/web/backend/.env` and run `./scripts/dev.sh restart` |
| Google error: `redirect_uri_mismatch` | Client redirect URI does not match exactly | Edit the OAuth client URI to `http://localhost:20001/api/v1/auth/callback` (Google says changes can take a few minutes) |
| Google error: `"Access blocked"` (app in testing) | Signed-in account is not in Test users | Add that exact email under **Audience → Test users** (Step 5) |
| Login page: `"This Google account may not sign in here"` | Email is not in `ALLOWED_EMAIL` | Fix `ALLOWED_EMAIL` in `apps/web/backend/.env` (watch out for the `you@example.com` placeholder) and restart |

### 3B. Local Session Token

Ask for the user's email and display name (suggest their Google email if they might set up Google sign-in later, so both share the same account). Then run:

```bash
(cd apps/web/backend && uv run python -m theself.users create --email <email> --name "<name>")
(cd apps/web/backend && uv run python -m theself.users token --email <email>)
```

The second command outputs a JWT starting with `eyJ`. Have the user open <http://localhost:20000>, open Developer Tools → Console (two `401` errors are expected; Chrome and Firefox may require typing `allow pasting` first), run the line below with the printed token in place of `<token>`, and reload:

```js
document.cookie = "auth_token=<token>; path=/; max-age=31536000"
```

If you are driving a browser directly (for example via Playwright), set the `auth_token` cookie on `localhost` and open `http://localhost:20000`.

## 4. Summarize What Is Running

Tell the user briefly:

- The web app is running at <http://localhost:20000>. Their personal space includes **My First Project**—a sample project with sections, priorities, statuses, labels, and human/agent comments that they can edit or delete.
- Stop and restart anytime from the repo root with `./scripts/dev.sh stop` and `./scripts/dev.sh start`. Data persists in the Docker volume `theself-local_mysql_data`.
- Offer to connect their coding agent to `theself` via MCP (Section 5).

## 5. Connecting an Agent (Optional)

Offer this step; do not configure an agent without asking. The MCP endpoint is already running at `http://localhost:20001/mcp` inside the backend.

**Ask first:** Which spaces the agent should access (all spaces or one specific space) and its permissions (default: all spaces, read + write, no delete).

If the user is using **Antigravity** or **Codex**, follow [docs/agents/antigravity/INSTALL.md](agents/antigravity/INSTALL.md) or [docs/agents/codex/INSTALL.md](agents/codex/INSTALL.md) while applying the same safety rules below (check existing entries first, never overwrite another instance, never print the token). For **Claude Code**, follow the steps below.

### Check Existing `theself` MCP Entry First

The server name must be `theself` (the skill and tool names expect it). If the user already has a user-scope `theself` entry pointing at another instance, do not overwrite it:

```bash
claude mcp get theself 2>/dev/null | grep -v -i 'authorization\|bearer'   # URL without token
```

- **No existing entry:** add at user scope (`--scope user`) so all sessions see it.
- **Existing entry pointing to another URL:** **do not remove or replace it** (even if `claude mcp list` warns about multiple scopes). Ask the user for one working directory and add the local instance there with `--scope local`.
- **Existing `--scope local` entry for `http://localhost:20001/mcp` in the target directory:** leftover from an earlier run whose database/token may be gone—remove (`claude mcp remove --scope local theself`) and re-add with the new token, and tell the user you replaced it. If a `--scope user` entry already points at `http://localhost:20001/mcp`, ask before replacing it.

### Issue Grant and Register Without Printing the Token

```bash
TOKEN="$(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name "Claude Code")" \
  && (cd <directory> && claude mcp add --transport http --scope <user|local> theself http://localhost:20001/mcp \
        --header "Authorization: Bearer $TOKEN") ; unset TOKEN
```

`theself.agents create` prints only the token. Add `--space <name|id>`, `--read-only`, or `--can-delete` to match the permissions the user chose.

### Install the Skill

```bash
mkdir -p ~/.claude/skills/theself
diff -q docs/agents/claude-code/theself/SKILL.md ~/.claude/skills/theself/SKILL.md 2>/dev/null \
  || cp docs/agents/claude-code/theself/SKILL.md ~/.claude/skills/theself/SKILL.md
```

If an existing `~/.claude/skills/theself/SKILL.md` differs, tell the user before overwriting it.

### Verify Without User Interaction

Running sessions do not reload newly added MCP servers or skills, so test with a one-off `claude -p` session:

```bash
cd <directory>
claude mcp list 2>/dev/null | grep '^theself' | sed -E 's/(Bearer )[^ ]+/\1…/'
claude -p "What spaces and projects do I have in theself?" --allowedTools 'mcp__theself__*'
```

`Connected` alone only proves an HTTP endpoint responded; verify the URL shows `http://localhost:20001/mcp` and the `claude -p` answer lists the user's space with `http://localhost:20000` links. To verify writes, create a test task and confirm `created_by` shows the agent (e.g. `"Claude Code (agent)"` in MCP `get_task`, or `type: "agent"` in REST).

Remind the user to start a new agent session so the server and skill load, and note that Claude Code asks for confirmation on the first tool call.

## 6. Verification Commands

The local Docker MySQL root password is in `infra/docker-compose.yml` (`MYSQL_ROOT_PASSWORD`, default `rootpassword`).

```bash
docker exec -e MYSQL_PWD=rootpassword theself-mysql mysql -u root -t -e \
  "SELECT email, name, google_sub IS NOT NULL AS google, created_at FROM theselfcontrol.users;
   SELECT name, kind, db_name FROM theselfcontrol.spaces;"
```

- After sign-in, expect one user matching `ALLOWED_EMAIL` (`google = 1` after Google OAuth) and one `Personal` space (`kind = personal`). Its space database (`db_name`) starts with 4 statuses, 5 space labels, 2 project labels, and **My First Project** (15 tasks: 13 open, 2 completed).
- Always count rows with `SELECT COUNT(*)`—`information_schema.TABLES.TABLE_ROWS` is an estimate and may report `0` initially.
- **Direct API check** using a read-only session token from `theself.users token` (pass space via `X-Space-Id`, not a query parameter):

  ```bash
  T="$(cd apps/web/backend && uv run python -m theself.users token --email <email>)"
  curl -s -m 10 -H "Authorization: Bearer $T" http://localhost:20001/api/v1/auth/me
  curl -s -m 10 -H "Authorization: Bearer $T" http://localhost:20001/api/v1/spaces
  curl -s -m 10 -H "Authorization: Bearer $T" -H "X-Space-Id: <space-id>" http://localhost:20001/api/v1/projects
  unset T
  ```

- In `.logs/backend.log`, a successful Google sign-in logs `GET /api/v1/auth/google 302`, `GET /api/v1/auth/callback?... 302`, and `GET /api/v1/auth/me 200`. Do not paste the full callback line—its query string contains Google's one-time authorization code.

## Steps Requiring the User

| Action | Why |
|--------|-----|
| Choose Google OAuth vs session token, and which Google account to use | User decision |
| Google Cloud Console steps (project, Auth Platform, OAuth client, test users) | Requires their Google login |
| Provide Client ID, Client secret, and email | Visible only to them |
| Click **Sign in with Google** and approve Google's consent screen | Their browser and Google account |
| Choose agent permissions and how to handle an existing `theself` MCP entry | Their data and local client config |
| Start a new agent session and approve the first MCP tool prompt | Running sessions cannot hot-load MCP servers |
| Confirm before deleting a Docker volume or database | Holds user data |
