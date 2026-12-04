# theself in Codex

Connecting Codex to `theself` takes two steps: configuring the MCP connection and installing the `theself` skill.

## Choose How Codex Connects

1. **Via an installed ChatGPT Plugin (HTTPS instances only):** If you already connected `theself` as a [ChatGPT Plugin](../chatgpt/INSTALL.md) on the same OpenAI account, Codex automatically exposes its tools under `codex_apps.theself.*` with no extra MCP config—skip straight to **Step 3 (Install the Skill)**.
   - *Trade-offs:* comments are attributed to `"ChatGPT"` (not `"Codex"`), permissions and revocation are shared with ChatGPT, and it cannot reach `localhost`.
2. **Direct MCP server with a dedicated `Codex` token (recommended for separate attribution, independent permissions, or local testing):** Follow **Steps 1–2** below.
   - *Two-connector note:* if the ChatGPT Plugin is also enabled on the same OpenAI account, Codex sees **both** `codex_apps.theself.*` (as `"ChatGPT"`) and your direct `theself` MCP server. Disable the `theself` app connector in Codex or verify which tool/server is called so writes go to the intended instance and grant.

---

## 1. Issue an Agent Token (Direct Connection Only)

In the web app, go to **Settings → Agents → New access**. Name it `"Codex"`, choose one space or **All my spaces**, select its permissions (read/write by default; **May delete tasks, sections and projects** is a separate checkbox), and click **Create**. Copy the `ts_...` token shown once.

Or issue one against your local environment (while `./scripts/dev.sh start` is running):

```bash
(cd apps/web/backend && uv run python -m theself.agents create --user <email> --name "Codex" [--space <name|id>] [--read-only] [--can-delete])
```

Single-space tokens are enforced at the MySQL level. All-spaces tokens read across spaces on overview and unfiltered list/search calls, and require specifying `space` on boards, `get_task`, and writes.

## 2. Connect the MCP Server (Direct Connection Only)

Replace `<address>` with your backend URL (`http://localhost:20001` for the local setup):

```bash
codex mcp add theself --url "<address>/mcp" --bearer-token-env-var THESELF_TOKEN
```

This writes the server URL and environment variable name to `~/.codex/config.toml` (Codex reads the token from `THESELF_TOKEN` in its process environment; see Step 5). Equivalent TOML:

```toml
[mcp_servers.theself]
url = "<address>/mcp"
bearer_token_env_var = "THESELF_TOKEN"
```

Use `codex mcp get theself` to inspect the entry. To switch tokens or servers (a token belongs only to the instance that issued it), run `codex mcp remove theself` and re-add it. See [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp).

## 3. Install the Skill

From the repository root, copy the full skill directory (including `agents/openai.yaml`):

```bash
mkdir -p ~/.agents/skills/theself
cp -R docs/agents/codex/theself/. ~/.agents/skills/theself/
```

Or symlink it to pick up updates automatically on `git pull`:

```bash
mkdir -p ~/.agents/skills
ln -s "$(pwd)/docs/agents/codex/theself" ~/.agents/skills/theself
```

To enable the skill in one repository only, copy it to that repository's `.agents/skills/theself/` instead (avoid installing in both places at once).

Codex picks up skill changes automatically; restart if an update does not show up. `agents/openai.yaml` keeps implicit selection enabled so requests naming `theself` load the skill without typing `$theself`, while excluding unrelated task prompts. See [Codex skills](https://learn.chatgpt.com/docs/build-skills).

## 4. Opt a Repository Into `theself` (Optional)

Add one line to the repository's applicable `AGENTS.md` (or `AGENTS.override.md` when an override is in use):

```text
Tasks: theself, space <space name>, project <project name>.
```

At the same directory level, `AGENTS.override.md` supersedes `AGENTS.md`, and closer directories take precedence over outer ones. See [Codex instruction discovery](https://learn.chatgpt.com/docs/agent-configuration/agents-md).

Without that line (or an ongoing `theself` task context), generic task prompts do not trigger `theself`.

## 5. Verify

If using a direct MCP connection (Steps 1–2), start Codex with `THESELF_TOKEN` set in its environment (without saving the token to shell history):

```bash
read -rs THESELF_TOKEN
export THESELF_TOKEN
codex
unset THESELF_TOKEN
```

Paste the token at `read` and press Enter (`unset` runs when Codex exits). Desktop and IDE Codex clients also need `THESELF_TOKEN` in their process environment. (When using the ChatGPT Plugin connector, `THESELF_TOKEN` is not needed.)

Inside Codex, `/mcp` lists active servers and `/skills` lists installed skills. Run these read-only checks:

1. **"What spaces and projects do I have in theself?"** — loads the skill, calls `get_workspace_overview`, and lists your workspace (check `access.name`: `"Codex"` for a direct token or `"ChatGPT"` for the shared ChatGPT Plugin).
2. In an unmarked folder: **"What tasks are in progress?"** — does **not** call `theself` without asking.
3. In a repository with the marker from Step 4: **"What tasks are in progress?"** — reads the declared space and project automatically.
4. **"List my GitHub Issues"** — does not select `theself`.

See [docs/guide.md](../../guide.md) for daily workflow conventions and example prompts.
