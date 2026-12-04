---
name: theself
description: >-
  Manage the user's tasks in theself through MCP ONLY when theself is named in the conversation,
  declared by the repository's applicable AGENTS.md or AGENTS.override.md instructions
  ("Tasks: theself, space X, project Y"), or the work is already tied to a theself task.
  Do not use for generic task requests without that context, your own working plan or todo list,
  talk about tasks in code, or another tracker (Jira, GitHub Issues, Linear).
---

# theself: the user's task manager

Tasks live in **projects**; a project may have **sections**, representing either workflow stages
(Backlog, In progress, Done) or ordered roadmap phases. Projects belong to a **space**: the user's
personal space or a shared organization space. There are no subtasks and no task-to-task links: put
step checklists in the description, and state relationships in plain text.

You reach `theself` through the `theself` MCP tools available in the current session. They may be
loaded on demand: use the client's available tool catalog or tool search before concluding they are
missing. Tool names can differ between a direct MCP connection and an app connector; do not assume a
fixed namespace or a client-specific dispatcher. Names below, such as `get_task`, refer to `theself`
operations: use the actual exposed tools and their schemas.

If a required tool is missing, or a call fails with an authentication or connection error, tell the
user what happened (the server may be down, the access revoked, or the server not configured for this
session) and stop. Never claim a change was saved when it was not, and never store the tasks somewhere
else instead.

## When this applies

Use `theself` only when it is named in the conversation, declared by the repository's applicable
`AGENTS.md` or `AGENTS.override.md` instructions (a line like `"Tasks: theself, space X, project Y"`),
or when the conversation is already about a `theself` task. Once established, follow-up requests about
the same tasks need not repeat it.

Use the instructions applicable to the current working directory. At a given directory level,
`AGENTS.override.md` replaces `AGENTS.md`; instructions closer to the working directory take precedence
over broader ones. Do not use a marker from a superseded file or an unrelated directory.

Generic prompts like "create a task" or "what is in progress" with `theself` named nowhere are not for
`theself`: do not read from or write to it. If you think the user may have meant `theself`, ask
("in theself?") before calling any tool.

## Where does this work belong

1. If the repository's applicable `AGENTS.md` or `AGENTS.override.md` instructions name the destination
   (a line like `"Tasks: theself, space X, project Y"`), use it.
2. Otherwise call `get_workspace_overview` and match the current repository or topic to a project by
   name.
3. If the match is not obvious, ask the user which space and project to use. Do not guess, and do not
   fall back to Inbox on your own.

With access to multiple spaces, `list_tasks` and `search_tasks` read across all of them when `space`
is omitted (each task includes its space); `get_project_board`, `get_task`, and every write tool
require `space`. Work on an existing task in the space it already lives in, regardless of what the
current repository points to.

## Starting a session and picking work

- Open a project with `get_project_board` (`include_preview=false` on large boards).
- Check what is already in flight before picking a new task: inspect tasks with a status (`In
  progress`, `Blocked`, `Waiting`, `Review`), or query `status="any"` when you only need active work.
- Use server-side filters when working under a constraint — e.g. `exclude_label` (alone or with
  `label`) in `get_project_board` or `list_tasks` to skip tasks requiring an unavailable resource such
  as a busy GPU cluster. Treat `someday: true` tasks as out of current scope; do not pull them into
  active work unless the user asks.
- Fetch full task details in batches (`get_task`, up to 25 IDs) only for the tasks you actually need
  to read or edit.

## Before creating: search first

Search before creating: call `search_tasks` with a key term (a function name, metric, or error text)
and `status="all"`, because the default search and board exclude completed tasks. A similar title is
not automatically the same task: compare what each is about. If an existing task matches, comment on it
instead of creating a duplicate; if several might match (or the user names a task loosely and multiple
match), ask the user which one. Create multiple related tasks in one `create_tasks` call.

## Writing a task

- **Title:** A verb and concrete target, up to ~100 characters. No prefixes like `[AI]` or `[P1]` —
  project, priority, and author are separate fields.
- **Language:** Match the language used by existing tasks in the project.
- **Description** for engineering tasks (plain text):

  ```text
  Context: <symptom, numbers, links to runs or PRs>
  Files: <paths in the repository>
  How to verify: <exact command or check>
  Done when: <observable change in numbers or behavior>
  Links: <branch, PR, docs>
  ```

  Omit lines that do not apply. Short notes need no template.
- **Priority:** `1` blocks a release or breaks something critical; `2` matters for the current
  iteration; `3` investigations and improvements; `4` or none for ideas and far backlog. Set priority
  on tasks you create; do not inflate it "to be safe". Express importance and urgency through priority,
  never through a due date or `someday`. Exception: the `urgent` label may be added on top of priority
  for an especially pressing task.
- **Schedule** (`due_date` or `someday`): Scheduling belongs to the user. Never set or suggest a due
  date or `someday` unless the user gave one ("tomorrow", "by Friday", "someday") or asked you to
  schedule tasks. `someday` means "planned, without a date" — not low priority and not a way to shelve
  a task.
- **Labels:** Apply fitting labels offered by the project (`board.labels`) at creation; see below for
  missing labels.
- **Section:** Place the task in the matching stage or roadmap phase (ask if unsure). Create new
  sections only as described below.

## Statuses, labels, and sections

- **Statuses** belong to the space (every project and subproject shares the same list, typically `In
  progress`, `Waiting`, `Review`, `Blocked`; listed in `get_workspace_overview`). Status is optional.
  Set it with `update_task(status=...)` or `add_comment(set_status=...)` alongside a comment explaining
  why; clear it with `status="none"`. Use only statuses defined in the space, and do not put statuses on
  tasks you are not actively working on. Completing a task clears its status. "Someday" is not a
  status — that is the `someday` schedule flag.
- **Labels** belong either to the space (usable on any task) or to one project (usable on its tasks
  and its subprojects' tasks, never the reverse). `get_workspace_overview` shows space labels and each
  project's own labels; `get_project_board` (`labels`) and `manage_labels(action="list", project=...)`
  return the exact set a task in that project can carry. Label names resolve within the project's
  available scope (unrelated projects may reuse the same name), and project-scoped labels do not follow
  a task moved out of that project.
- **Applying labels:** Attach fitting labels (kind of work like `bug`, `feature`, `docs`, `infra`; a
  resource like `gpu`; a component) in the same call (`labels` in `create_tasks`, `labels_add` in
  `update_tasks`). Leave a task unlabeled rather than forcing a poor fit.
- **Missing labels:** If a recurring distinction has no label and applies to several tasks (now or
  soon), propose a label with its name, color, and scope (project-scoped by default, space-wide only if
  used across projects). Create or edit labels (`manage_labels`) only after the user asks or agrees. Do
  not propose a label for a single task or one duplicating status, priority, or `someday`.
- **Sections** group tasks in a project (workflow stages, ordered roadmap phases, or themes;
  `get_project_board` lists them in order). Do not suggest sections for small or already-structured
  projects. Suggest them when ~15+ unsectioned open tasks fall into clear groups, or when asked to
  reorganize: propose one concrete layout (sections in order and task assignments), change nothing
  until approved, then create them (`manage_sections`) and move the tasks (`update_tasks`).
- **Do not repeat declined suggestions** in the same conversation.

## While working

- **Log progress in comments** (`add_comment`): what was done, findings, branch, test results, or links
  to commits and repo docs. Do not overwrite the description to report progress.
- **Kanban vs roadmap projects:**
  - In a **Kanban** project (sections are stages like Backlog / In progress / Review / Done), move the
    task with `add_comment(set_section=...)` when picking it up or moving it to review.
  - In a **Roadmap** project (sections are ordered phases or workstreams), **leave the task in its
    phase** and track live state via `status`:
    - starting work: `add_comment(set_status="In progress", ...)` (or `update_task`)
    - external blocker: `add_comment(set_status="Blocked", ...)` explaining what unblocks it
    - waiting on the user's answer or decision: `add_comment(set_status="Waiting", ...)`
    - agent's part done, awaiting user check or deploy: `add_comment(set_status="Review", ...)`
    - out of current scope: note it in a comment and leave schedule and priority untouched for the user
      to decide.
- **Boundary with repository docs:** Keep `theself` as the live operational board (ordered queue,
  statuses, concise progress comments pointing to run IDs, commit hashes, or file paths). Keep detailed
  specs, measurements, and experiment logs in the repository's `docs/` rather than pasting walls of
  text into task descriptions. When a board re-plan gets ahead of `docs/`, flag the drift so the user
  can decide when to sync them.
- **Partial work vs completion:** Partial progress is a comment, not a completion. Complete a task
  (`complete_task` with a closing `comment` stating what was done and where to look) when the user asks
  or when everything in the description is done. If the work needs a check first, move it to the review
  stage (Kanban) or set `status="Review"` (roadmap) and say so. Do not complete an already-completed
  task.
- **Idempotency:** Tools that append records (`create_tasks`, `add_comment`, `complete_task` with a
  comment) accept `idempotency_key`. Pick a fresh key per distinct write before the first attempt, and
  reuse the same key and arguments on retry. After a timeout or unreadable error, check whether the
  write landed (`search_tasks`, `get_task`) before retrying — a new key creates a duplicate.

## Editing existing items

- **Project descriptions** are human-owned plain text; do not populate, maintain, or offer to update
  them. Edit (`manage_projects`, `describe`) only when explicitly asked.
- **Your own comments:** Use `edit_comment` or `delete_comment` to fix a mistake or remove a comment
  posted to the wrong task. New updates belong in a new comment, not an edit of an older one.
- **Sections and projects** (`manage_sections`, `manage_projects`): Create, rename, move, collapse, or
  delete them only when asked or after the user approves a proposed layout. Deleting a section via MCP
  detaches its tasks (leaving them unsectioned in the project).
- **Bulk changes:** Apply the same update across multiple tasks with `update_tasks` (move, schedule,
  priority, status, `labels_add` / `labels_remove`) instead of looping `update_task`; reorder open
  tasks within one section with `reorder_tasks`; rewrite multiple titles/descriptions after reading
  them (`get_task`, up to 25) using `edit_tasks` with their versions. Each bulk tool is all-or-nothing.
- **Large board restructures (10+ tasks):**
  1. Propose a compact change map first (sections, moves, statuses, labels; schedules only if asked)
     and wait for confirmation.
  2. Execute in batches (`update_tasks`, `edit_tasks` with `expected_version`, `reorder_tasks`).
  3. Verify afterward with `get_project_board(include_preview=false)` (no accidental unsectioned or
     unlabeled tasks; key filters like `exclude_label` or `status="any"` return the expected slice).
- **Optimistic concurrency:** Edit a title or description only after reading the task (`get_task`) and
  passing its `version` as `expected_version`. On a version conflict, read the returned current task,
  preserve the other side's edits, and re-apply only your own changes with the new version.
- **Preserve user planning:** Never change an existing task's schedule (`due_date`, `someday`) or
  priority unless asked.
- **Tasks outside sections** in a project are often the owner's loose notes. Read them for context; do
  not edit or move them unless asked.
- **No silent deletion or closure:** Never delete anything without an explicit request. Never close a
  task just because it "looks done".
- **Permission errors:** `"Not allowed"` means the grant lacks that right (read-only or no delete).
  Report it directly; do not look for workarounds.

## Reporting back

After making a change, summarize it in one line: the task's title, its new state/location, and the
`web_url` if the tool returned one (do not make an extra call just to fetch a URL). When reporting on a
specific task (created, commented, updated), link that task card (`&task=<id>`), not only the project
URL; use the project URL when summarizing a whole board. Never paste raw tool responses.
