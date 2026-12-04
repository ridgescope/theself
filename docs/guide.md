# Using theself

How `theself` structures your workspace, how the web app works, and how humans and LLM agents collaborate without overwriting each other.

---

## 1. Data Model

```text
Space (Personal or Organization — each in its own MySQL database)
├── Inbox                         # Tasks without a project
├── Statuses                      # Space-wide optional states for open tasks
├── Space labels                  # Available on any task in the space
└── Projects (max 1 level of subprojects)
    ├── Project description       # Optional plain-text user note (agents do not manage it)
    ├── Project labels            # Available on this project and its subprojects
    ├── Tasks outside sections    # Loose notes / unsorted items
    └── Sections                  # Workflow stages (Kanban) or ordered phases (Roadmap)
        └── Tasks
            ├── Title & plain-text description
            ├── Priority (1–4)
            ├── Schedule (due date, someday, or none) + optional duration
            ├── Optional status (e.g. In progress, Waiting, Review, Blocked)
            ├── Labels (space labels + project/parent labels)
            └── Comments (chronological progress log with human/agent attribution)
```

### Intentional Limits

- **No subtasks:** Put a checklist or sequence of steps in the task description.
- **No task dependency links:** State relationships in plain text in the description or comments.
- **One level of subprojects:** `Parent / Child` keeps navigation flat and predictable for both humans and agents.
- **Project descriptions are human-owned:** Shown at the top of a project page and foldable to one line. Leave them blank unless you want a note for yourself; agents do not maintain or offer to update them, and edit them only if you explicitly ask.

### Defaults for New Spaces

Every newly created space (personal or organization) starts with:

- **4 statuses:** `In progress`, `Waiting` (paused on an answer or decision), `Review` (done, awaiting check), `Blocked` (blocked externally).
- **5 space labels:** `bug`, `feature`, `docs`, `infra`, `urgent`.

Rename, recolor, reorder, add, or remove them anytime via the space's **`…` → Edit settings** menu in the sidebar. Project-specific labels (for example a component or resource like `backend`, `frontend`, `gpu`) are managed in the project's edit dialog and inherited automatically by its subprojects.

New personal spaces also start with a sample project (**My First Project**) containing example sections, tasks, labels, statuses, and human/agent comments. Rename, edit, or delete it anytime.

---

## 2. Two Ways to Organize a Project

`theself` has no separate "board mode" switch. Sections support two workflows, and the agent skills recognize both:

### Kanban (sections = workflow stages)

Use sections such as `Backlog`, `In progress`, `Review`, `Done` when tasks flow through uniform stages:

- Taking a task moves it into `In progress` (with a comment).
- Finished work awaiting your check moves to `Review`.
- Task statuses are rarely needed here because the section already represents the stage.

### Roadmap (sections = phases or workstreams)

Use sections such as `Phase 1: Auth`, `Phase 2: Billing`, `Backlog` (or thematic groups like `Backend`, `Frontend`, `Infra`) when a project has an ordered plan:

- **Tasks stay in their phase** rather than being pulled into a generic "In progress" column.
- **Live state uses Status:**
  - `In progress` — actively being worked on.
  - `Waiting` — paused on your answer or decision.
  - `Review` — agent's part is done, ready for your check.
  - `Blocked` — waiting on something external (comment explains what unblocks it).
- Completing a task clears its status automatically.

> **Tasks outside sections:** Tasks at the top of a project outside any section are treated by agents as the owner's own notes—agents read them for context, but will not edit or move them unless asked.

---

## 3. Working in the Web App

### Spaces and Organizations

- Every account has one **Personal** space and can create or join shared **Organization** spaces via **+ New organization** in the sidebar or **Settings → Organizations**.
- Organization administrators (`Administrator`) invite people by Google email, assign `Administrator` or `Member` roles, and remove members or cancel pending invitations. Inside a space, all members can view and edit all projects and tasks.

### Views and Cross-Space Filtering

- **Cross-space views:** When you belong to more than one space, **Today**, **Upcoming**, **No date**, and **Overdue** combine tasks across all your spaces and display a **space filter** next to the **project filter** (your space filter selection is saved in the browser).
- **Single-space views:** **Inbox**, **Project**, **Completed**, and **Search** stay scoped to the selected space.
- **Today and Ongoing lane:** **Today** combines tasks due today and overdue tasks. At the top is an **Ongoing** lane spanning your visible spaces—drag tasks into it to track what you are actively working on, reorder inside it, or drag tasks back out to the project list below.
- **Upcoming:** Shows a pinned **Overdue** group at the top, followed by ascending date groups, and a **Someday** group at the bottom.
- **Completed:** Shows tasks completed in the last 1, 5, or 7 days (or all days), grouped by local completion date.
- **Search:** Searches titles, descriptions, and comments (case-insensitive literal match) within the current space.

### Organizing, Filtering, and Editing

- **Drag-and-drop:**
  - In the sidebar, drag projects to reorder them within a space, drag a childless project onto the middle of a top-level project to nest it as a subproject, or drag a subproject back out to top level.
  - On a project page, drag tasks to reorder them, move them across sections (including collapsed sections), or move them between a parent project and its inline subprojects.
- **Project filters:** On any project page, click **Filter** to filter by status and labels. Labels cycle through three states: include (`✓`), exclude (`−`), and off. Dragging tasks is paused while a filter is active.
- **Bulk actions and Undo:** Hover over tasks to select checkboxes (or use **Select all** in a view header) to **Complete**, **Change date** (including Someday / No date), or **Delete** selected tasks at once. Completing one or more tasks shows a 5-second **Undo** toast that reopens them and restores their previous statuses.
- **Moving tasks between spaces:** Open a task and choose a project (or Inbox) in another space from its **Project** picker. The move preserves the task ID, comments, and Ongoing position, matches status by name, and matches or copies labels by name.
- **Deep links:** Click `…` → **Copy link to task** inside any task card to copy a direct `&task=<id>` URL.
- **Account settings:** **Settings → Account** lets you change your time zone (initialized automatically from your browser on first sign-in; drives "Today", "Overdue", and agent `today`/`upcoming` views) and **Log out on all devices** (invalidates all browser sessions without affecting agent tokens).

---

## 4. Human–Agent Collaboration Contract

The MCP server enforces permissions and concurrency rules; the client skill (`SKILL.md`, plus built-in server `INSTRUCTIONS` for clients without skills) defines how agents work in your workspace:

| Area | Human | Agent |
|------|-------|-------|
| **Schedule** (`due_date`, `someday`) | Always yours. `someday` means "planned, without a date"—not low priority. | Never sets, changes, or suggests dates or `someday` unless you explicitly give them or ask to schedule. |
| **Priority (`1`–`4`) & `urgent`** | Can change anytime. | Sets priority (`1` critical/release-blocking, `2` current iteration, `3` improvements, `4` far backlog) on tasks it creates; leaves existing priorities alone unless asked. May add the `urgent` label on top of priority for pressing work. |
| **Descriptions vs Comments** | Owns task statements. | Searches open and completed tasks (`search_tasks` with `status="all"`) first to avoid duplicates. Writes structured plain-text descriptions (`Context`, `Files`, `How to verify`, `Done when`, `Links`) for new engineering tasks. Logs progress, commits, and findings in **comments**—never overwrites descriptions to report progress. |
| **Concurrent text edits** | Edits freely in the web UI (sees a merge banner if an agent edited the same field). | Reads the task first and passes `expected_version` when editing title or description; merges instead of overwriting on conflict. |
| **Project layout** (projects, sections, labels) | Owns the structure. | Uses existing labels and sections. May propose a missing label (fitting several tasks) or sections (when ~15+ unsectioned tasks fall into clear groups) **once**; changes nothing until you agree. |
| **Project description** | Optional note for yourself. | Does not populate or offer to update it; edits only on explicit request. |
| **Completing & deleting** | Final verification and deletion. | Moves work needing a check to `Review` instead of closing silently. Never deletes anything without an explicit request. |

### Boundary Between `theself` and Repository `docs/`

Use `theself` as the **live operational board**: ordered queue, live statuses, and short progress comments pointing to branches, commits, or files. Keep long specs, architecture docs, benchmarks, and experiment logs in your repository's `docs/` folder rather than pasting walls of text into task descriptions.

---

## 5. Connecting a Code Repository (Explicit Opt-In)

By default, agents **never** touch `theself` on a generic prompt like *"create a task"* or *"what is in progress?"*—they assume you may mean their own checklist or another tracker, and ask (*"in theself?"*) before calling any tool.

An agent uses `theself` only when:
1. You name `theself` in the conversation (*"add a task in theself..."*, *"what's in theself?"*), **or**
2. The conversation is already about a `theself` task, **or**
3. The repository opts in with one line in its client instruction file (`CLAUDE.md` or `AGENTS.md` for Claude Code; `AGENTS.md` or `GEMINI.md` for Antigravity; applicable `AGENTS.md` or `AGENTS.override.md` for Codex):

```text
Tasks: theself, space Personal, project Website.
```

With that line present, you do not need to repeat `theself`, the space, or the project inside that repository.

---

## 6. Agent Access and Security

Manage agent tokens and connected apps in **Settings → Agents**.

- **One token per client:** Issue separate grants for `"Claude Code"`, `"Antigravity"`, `"Codex"`, etc. Each agent's name appears next to the bot icon on comments it posts, and you can revoke any client independently.
- **Prefer single-space tokens when possible:** A single-space grant gets its own MySQL account (`a...`) with privileges strictly on that space's database (`SELECT` only for read-only grants). Isolation is enforced by MySQL itself, not only by application code. All-spaces grants work across your personal and organization spaces, and require the agent to pass `space` explicitly on boards, `get_task`, and all writes.
- **Leave delete permission unchecked by default:** In **Settings → Agents**, leave **May delete tasks, sections and projects** unchecked (on the OAuth consent screen, **May delete tasks**). Even with it unchecked, agents can still edit or delete their own comments and remove empty/detached sections if asked. When checked, `delete_task` performs a soft-delete reversible via `restore_task`. MCP omits destructive structural endpoints (deleting projects, deleting sections along with their tasks, deleting labels or statuses).
- **OAuth connections (ChatGPT Plugin):** Connect without copying tokens manually, let you pick space and permissions on a consent screen, and expire automatically after 90 days of inactivity. Revoke them in **Settings → Agents**. OpenAI shares an installed ChatGPT Plugin with Codex sessions on the same account (under the same `"ChatGPT"` grant)—configure a dedicated token in [Codex](agents/codex/INSTALL.md) if you want separate `"Codex"` attribution or permissions.

---

## 7. Example Prompts

**Starting a session:**
- *"What's in progress or waiting in theself right now?"*
- *"Open project API in theself, check what's in Phase 2, and skip tasks labeled `gpu`."*

**Creating tasks cleanly:**
- *"Create tasks in theself (space Acme, project Backend) for these three bugs we just found, with files and verification commands."*

**Working through a task:**
- *"Pick up the top P1 task in theself, mark it In progress, and log our findings in a comment when done—move it to Review before closing."*

**Organizing a growing project:**
- *"Look at the unsectioned tasks in project Website in theself and propose a section layout and any missing labels. Don't change anything until I confirm."*

**Checking attribution and links:**
- After creating or updating a task, the agent returns a direct deep link (`&task=<id>`) straight to the task card in the web UI.

---

## Next Steps

- **Connect an agent:** [Claude Code](agents/claude-code/INSTALL.md) · [Antigravity](agents/antigravity/INSTALL.md) · [Codex](agents/codex/INSTALL.md) · [ChatGPT Plugin](agents/chatgpt/INSTALL.md) · [Other MCP clients](agents/other-clients.md)
