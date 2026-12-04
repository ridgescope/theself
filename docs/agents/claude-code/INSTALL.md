# theself in Claude Code

Connecting Claude Code to `theself` takes two steps: registering the MCP server and installing the `theself` skill (`SKILL.md`).

## 1. Issue an Agent Token

In the web app, go to **Settings → Agents → New access**. Name it `"Claude Code"`, choose one space or **All my spaces**, select its permissions (read/write by default; **May delete tasks, sections and projects** is a separate checkbox), and click **Create**. Copy the `ts_...` token shown once.

Or issue one against your local environment (while `./scripts/dev.sh start` is running):

```bash
(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name "Claude Code" [--space <name|id>] [--read-only] [--can-delete])
```

Single-space tokens are enforced at the MySQL level. All-spaces tokens read across spaces on overview and unfiltered list/search calls, and require specifying `space` on boards, `get_task`, and writes.

## 2. Connect the MCP Server

Replace `<address>` with your backend URL (`http://localhost:20001` for the local setup):

```bash
read -rs THESELF_TOKEN   # paste token without saving it to shell history
claude mcp add --transport http --scope user theself <address>/mcp --header "Authorization: Bearer $THESELF_TOKEN"
unset THESELF_TOKEN
```

This writes the server entry and token to `~/.claude.json`. Run `claude mcp list` to verify (`theself: ✓ Connected`).

**Already connected to another instance at user scope?** Keep the server name as `theself` (the skill expects it), and connect to a second instance in one working directory using `--scope local` instead of overwriting your user-scope entry. Sessions started in that directory use the local entry; everywhere else uses user scope. (Ignore the `claude mcp list` warning about duplicate scopes. Note also that `claude mcp list` and `claude mcp get` print tokens in plain text—do not paste their output unredacted.)

To switch tokens or servers (a token belongs only to the instance that issued it), remove and re-add the entry:

```bash
claude mcp remove --scope user theself
```

## 3. Install the Skill

Copy the skill from this repository:

```bash
mkdir -p ~/.claude/skills/theself && cp docs/agents/claude-code/theself/SKILL.md ~/.claude/skills/theself/SKILL.md
```

Or symlink it to pick up updates automatically on `git pull`:

```bash
mkdir -p ~/.claude/skills/theself && ln -sf "$(pwd)/docs/agents/claude-code/theself/SKILL.md" ~/.claude/skills/theself/SKILL.md
```

Start a new Claude Code session after installing or updating the skill (running sessions keep what was loaded at startup).

## 4. Opt a Repository Into `theself` (Optional)

By default, the skill triggers **only** when `theself` is named in the conversation or declared by the repository. To bind a repository to a space and project, add one line to its `CLAUDE.md` or `AGENTS.md`:

```text
Tasks: theself, space <space name>, project <project name>.
```

Without that line, generic task prompts (like *"create a task"*) prompt Claude Code to ask whether you meant `theself` rather than touching your tasks silently.

## 5. Verify

In a new Claude Code session:

1. Ask: **"What spaces and projects do I have in theself?"** — Claude Code loads the skill, calls `get_workspace_overview`, and lists your workspace.
2. In an unmarked folder (without mentioning `theself`), ask: **"Create a task to update dependencies"** — Claude Code should **not** touch `theself` automatically (it may ask *"in theself?"*).

To verify non-interactively from the command line:

```bash
claude -p "What spaces and projects do I have in theself?" --allowedTools 'mcp__theself__*'
```

`✓ Connected` only confirms an HTTP endpoint answered; verify the URL in `claude mcp list` and confirm the response lists your spaces. Tasks and comments written by Claude Code carry the agent as author rather than your user account.

See [docs/guide.md](../../guide.md) for daily workflow conventions and example prompts.
