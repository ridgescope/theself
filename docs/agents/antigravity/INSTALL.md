# theself in Antigravity

Connecting Antigravity (`agy`) to `theself` takes two steps: registering the Streamable HTTP MCP server and installing the `theself` skill (`SKILL.md`).

## 1. Issue an Agent Token

In the web app, go to **Settings → Agents → New access**. Name it `"Antigravity"`, choose one space or **All my spaces**, select its permissions (read/write by default; **May delete tasks, sections and projects** is a separate checkbox), and click **Create**. Copy the `ts_...` token shown once.

Or issue one against your local environment (while `./scripts/dev.sh start` is running):

```bash
(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name "Antigravity" [--space <name|id>] [--read-only] [--can-delete])
```

Single-space tokens are enforced at the MySQL level. All-spaces tokens read across spaces on overview and unfiltered list/search calls, and require specifying `space` on boards, `get_task`, and writes.

## 2. Connect the MCP Server

Antigravity supports Streamable HTTP MCP servers globally or per workspace.

### Global (all workspaces)

Writes the server and token to `~/.gemini/config/mcp_config.json` (shared across Antigravity CLI, App, and IDE). Flags must precede the server name; replace `<address>` with your backend URL (`http://localhost:20001` for the local setup):

```bash
read -rs THESELF_TOKEN   # paste token without saving it to shell history
agy mcp add --type http --header "Authorization: Bearer $THESELF_TOKEN" theself <address>/mcp
unset THESELF_TOKEN
```

`agy mcp list` lists globally configured servers. To switch tokens or servers (a token belongs only to the instance that issued it), remove the existing entry first:

```bash
agy mcp remove theself
```

### Workspace Scope (when no global entry exists)

To connect `theself` in one directory only, create `<directory>/.agents/mcp_config.json` (`chmod 600`, kept out of version control):

```json
{
  "mcpServers": {
    "theself": {
      "serverUrl": "http://localhost:20001/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```

> **Precedence:** Unlike Claude Code, Antigravity gives global `~/.gemini/config/mcp_config.json` precedence over a workspace `.agents/mcp_config.json` entry with the same name (`theself`). If a global `theself` entry exists, sessions use the global server even when a workspace config is present.

`agy mcp list` reads global config only; inside an interactive session, `/mcp` shows all active servers including workspace-level ones.

## 3. Install the Skill

Copy the skill into the global skills folder so Antigravity CLI, App, and IDE discover it everywhere:

```bash
mkdir -p ~/.gemini/config/skills/theself && cp docs/agents/antigravity/theself/SKILL.md ~/.gemini/config/skills/theself/SKILL.md
```

Or symlink it to pick up updates automatically on `git pull`:

```bash
mkdir -p ~/.gemini/config/skills/theself && ln -sf "$(pwd)/docs/agents/antigravity/theself/SKILL.md" ~/.gemini/config/skills/theself/SKILL.md
```

Run `/skills reload` in an open session or start a new session after installing or updating the skill.

## 4. Opt a Repository Into `theself` (Optional)

By default, the skill triggers **only** when `theself` is named in the conversation or declared by the repository. To bind a repository to a space and project, add one line to its `AGENTS.md` or `GEMINI.md`:

```text
Tasks: theself, space <space name>, project <project name>.
```

Without that line, generic task prompts (like *"create a task"*) prompt Antigravity to ask whether you meant `theself` rather than touching your tasks silently.

## 5. Verify

In a new Antigravity session (or after `/skills reload`):

1. Ask: **"What spaces and projects do I have in theself?"** — Antigravity loads the skill, calls `get_workspace_overview`, and lists your workspace.
2. In an unmarked folder (without mentioning `theself`), ask: **"Create a task to update dependencies"** — Antigravity should **not** touch `theself` automatically (it may ask *"in theself?"*).

See [docs/guide.md](../../guide.md) for daily workflow conventions and example prompts.
