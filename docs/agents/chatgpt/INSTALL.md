# theself in ChatGPT Plugin (and dots)

ChatGPT connects to the same `/mcp` endpoint as other agents, using OAuth 2.1 with an interactive consent screen where you choose the space and permissions. Because ChatGPT connects over the internet, your `theself` backend must be reachable over HTTPS—ChatGPT cannot connect to `localhost`.

ChatGPT does not load a local `SKILL.md`; its behavior comes from the MCP server's built-in `INSTRUCTIONS` and tool schemas.

## Connecting

1. Open `chatgpt.com/plugins` → **+** → **Add custom MCP server** (no developer mode required).
2. Set **Name** to `theself` and **Server URL** to your backend's HTTPS URL followed by `/mcp`.
3. Choose **OAuth** authentication and leave advanced OAuth fields blank: ChatGPT discovers the authorization server automatically and identifies itself via its Client ID Metadata Document.
4. Click **Create as a plugin**, then install it (the plugin stays private to your account).
5. On the redirected `theself` consent screen, sign in with Google if prompted, pick the space (**All my spaces** by default, or one space) and permissions (read/write by default; **May delete tasks** is a separate checkbox), and click **Allow**.
6. Mention `@theself` in chats. ChatGPT `dots` gain access automatically once the plugin is installed, and **Codex sessions signed in to the same OpenAI account** inherit the plugin tools (`codex_apps.theself.*`).

## Notes

- **Shared with Codex on the same OpenAI account:** OpenAI shares installed plugins with Codex on the same account under this `"ChatGPT"` OAuth grant. To get workflow rules in Codex, install the [Codex skill](../codex/INSTALL.md), or configure a direct token there if you want separate `"Codex"` attribution, independent permissions, or `localhost` access.
- **One connection per user:** Reconnecting (for example, to change spaces or permissions) revokes any previous active ChatGPT OAuth grant for the same user automatically.
- **Revoking access:** Revoke the **Connected app** entry in `theself` **Settings → Agents**. Removing the plugin inside ChatGPT does not notify `theself`; unused OAuth connections expire automatically after 90 days of inactivity.
- **"This screen is out of date" on consent:** Shown if a different account signed in within the same browser after the consent page loaded—reload the page.
- **Confirmation prompts and tool annotations:** ChatGPT acts on MCP tool annotations:
  - The 5 `READ` tools (`get_workspace_overview`, `get_project_board`, `list_tasks`, `search_tasks`, `get_task`) run without confirmation and work in background read-only execution.
  - The 14 `WRITE` tools (including `manage_sections` and `manage_labels`, even for their `list` actions) prompt for confirmation.
  - The 2 `DELETE` tools (`delete_task`, `delete_comment`) are marked destructive.
- **Refreshing after server updates:** When MCP tools or server `INSTRUCTIONS` change, click **Refresh** on the plugin page in ChatGPT and start a new chat so ChatGPT fetches the updated definitions.
- **Attribution:** Comments posted through the connection show the bot icon and the client's `client_name` from its metadata document (typically `"ChatGPT"`).
- **Client allowlist:** Only metadata-document hosts listed in `OAUTH_CLIENT_HOSTS` (default `chatgpt.com`) are accepted automatically. Other OAuth clients require adding their host to `OAUTH_CLIENT_HOSTS` or registering manually via `uv run python -m theself.oauth add-client --name <name> --redirect-uri <uri>`.

See [docs/guide.md](../../guide.md) for daily workflow conventions and example prompts.
