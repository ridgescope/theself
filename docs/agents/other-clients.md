# theself in Other MCP Clients

`theself` exposes a standard **Streamable HTTP MCP** endpoint, so any MCP client supporting remote HTTP servers with a custom `Authorization` header (such as Cursor, Windsurf, Claude Desktop via remote MCP, or custom scripts) can connect directly. Dedicated setup guides exist for [Claude Code](claude-code/INSTALL.md), [Antigravity](antigravity/INSTALL.md), [Codex](codex/INSTALL.md), and [ChatGPT Plugin](chatgpt/INSTALL.md).

## 1. Issue an Agent Token

In the web app, open **Settings → Agents → New access**, give it the client's name, pick one space or **All my spaces**, choose its permissions, and copy the `ts_...` token shown once.

Or issue one locally from the CLI (while `./scripts/dev.sh start` is running):

```bash
(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name "<Client Name>" [--space <name|id>] [--read-only] [--can-delete])
```

## 2. Configure the MCP Server

- **URL:** `<backend-url>/mcp` (`http://localhost:20001/mcp` for the local setup)
- **Transport:** Streamable HTTP (`POST /mcp`, stateless JSON responses; `GET /mcp` returns `405` intentionally—there is no SSE stream)
- **Header:** `Authorization: Bearer <YOUR_TOKEN>`

Typical JSON configuration (exact keys vary by client, e.g. `url` vs `serverUrl`, or `type: "http"` vs `"streamable-http"`):

```json
{
  "mcpServers": {
    "theself": {
      "url": "http://localhost:20001/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN>"
      }
    }
  }
}
```

## 3. Add a Skill or Rules File (Recommended)

When any client connects to `/mcp`, the server sends concise built-in `INSTRUCTIONS` covering the basics (starting with `get_workspace_overview`, searching before creating, logging progress in comments, leaving schedules to humans, and using `expected_version` on text edits).

Server instructions alone do **not** control client-side triggering (such as ignoring generic *"create a task"* prompts unless `theself` is named or the repo declares `Tasks: theself, space X, project Y.`) or fuller workflow conventions.

If your client supports skills or custom rule files (such as `.cursor/rules` or workspace instructions):

1. Start from one of the shipped skills:
   - [docs/agents/claude-code/theself/SKILL.md](claude-code/theself/SKILL.md) (direct `mcp__*` tool calls)
   - [docs/agents/antigravity/theself/SKILL.md](antigravity/theself/SKILL.md) (lazy-loaded MCP tools)
   - [docs/agents/codex/theself/SKILL.md](codex/theself/SKILL.md) (session tool catalog / search)
2. Adapt only the tool-discovery and invocation syntax to your client; keep the opt-in trigger rule, repo marker format, Kanban/Roadmap rules, and task-writing conventions.

## 4. Verify

Start a new session in your client and ask:

> **"What spaces and projects do I have in theself?"**

The client should call `get_workspace_overview` and return your spaces, projects, statuses, and labels. See [docs/guide.md](../guide.md) for daily workflow conventions.
