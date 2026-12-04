# Frontend Application

## Overview

Web task-management UI built on Next.js App Router, operating primarily as a client-side SPA after initial load.

| Property | Value |
|----------|-------|
| Source | `apps/web/frontend/` |
| Framework | Next.js 16 (App Router, standalone output), React 19, TypeScript (`strict`) |
| Styling | Tailwind CSS v4, shadcn/ui + Radix UI primitives, `lucide-react`, `sonner` |
| State | TanStack React Query v5 + React contexts + URL query parameters |
| Drag-and-Drop | Native HTML5 Drag and Drop API (no external DnD library) |
| Auth | `HttpOnly` JWT cookie (`auth_token`) from backend |
| Port / URL | `http://localhost:20000` (`scripts/dev.sh`) |

## Routes & View Model

Only three Next.js routes exist:

| Route | Purpose |
|-------|---------|
| `/` | Main SPA shell; selects active view, space, search query, and open task modal from URL query parameters |
| `/login` | Minimal Google OAuth sign-in page linking directly to backend `/api/v1/auth/google` (displays alerts for `?error=access_denied` and `?error=google_not_configured`) |
| `/oauth/consent?request=<id>` | Standalone OAuth 2.1 consent screen for connected apps (ChatGPT); bypasses the main app shell and auth redirect gate |

### URL Query Parameters on `/`

- `?view=<selector>` — selects the view (`inbox` when omitted; unknown values fall back to Inbox).
- `?q=<query>` — switches the main column to Search results while keeping `view` and `space` in the URL so clearing search returns to the prior view.
- `?space=<id>` — selects the current space (omitted for the user's personal space; unknown/removed space IDs fall back to personal).
- `?task=<id>` — opens the task detail modal (updated via `router.replace` so opening/closing cards adds no browser history entries).
- `#organization-<id>` — scrolls the matching organization block into view inside `?view=settings`.

### View Matrix

| View | URL | Space Scope | Filters & Controls | Grouping & Layout | Ordering / Drag-and-Drop |
|------|-----|-------------|--------------------|-------------------|--------------------------|
| **Inbox** | `/` or `?view=inbox` | Single (`current`) | Show completed | Flat task list + inline add | Backend project order (no DnD) |
| **Today** | `?view=today` | Multi (`all` if >1 space) | Show completed, Space filter, Project filter | Merges due-today + overdue queries. Top: **Ongoing** lane; bottom: project-grouped tasks (overdue folded into Today) with per-project inline add | Drag between project list and Ongoing lane, and reorder within Ongoing (`ongoing` context) |
| **Upcoming** | `?view=upcoming-projects` | Multi (`all` if >1 space) | Show completed, Space filter, Project filter | Merges **3 queries** (dated ≥ today, overdue, someday): pinned Overdue group (no add), ascending date groups, final Someday group (add prefills Someday) | Client-sorted by date/priority (no DnD) |
| **No date** | `?view=no-date` | Multi (`all` if >1 space) | Show completed, Space filter, Project filter | Undated, non-someday tasks grouped by project/space with compact per-project inline add | None |
| **Overdue** | `?view=overdue` | Multi (`all` if >1 space) | Show completed, Space filter, Project filter | Flat task list showing project badges | None |
| **Completed** | `?view=completed` | Single (`current`; sidebar link opens personal) | Range (`Last day`, `Last 5 days`, `Last 7 days`, `All days`), Project filter | Grouped by **browser-local** completion calendar day (newest first, `"No completion date"` last), no add form | None |
| **Project** | `?view=project-{id}` | Single (`current`) | Per-block Show completed; page-level status + 3-state label filter (client-side) | Project description (opened project only; omitted in inline subproject blocks) + unsectioned tasks + collapsible sections + subproject blocks (`Parent / Child`) | Cross-section & cross-subproject task DnD via `POST /tasks/{id}/move` (disabled while status/label filter is active) |
| **Label** | `?view=label-{id}` | Single (`current`; URL-only, not in sidebar) | Show completed, Project filter | Flat task list showing project badges | None |
| **Search** | `?q={query}` | Single (`current`) | Project filter | Flat task list from backend `/search` (capped at 50) | Backend newest-first |
| **Settings** | `?view=settings` | Account-wide | Single vertical page (not tabs) | **Account** (profile, time zone, global logout), **Agents** (tokens & connected apps), **Organizations** (members & invitations) | N/A |

## Module Layout

```text
apps/web/frontend/src/
├── app/            # Next.js routes (layout, page, login, oauth/consent) and globals.css theme tokens
├── contexts/       # Auth, Space, ProjectFilter, and TaskSelection providers
├── hooks/          # React Query hooks per domain (tasks, projects, sections, spaces, labels, statuses, comments, agents), today rollover, drag reorder, localStorage flags
│   └── tasks/      # Task hooks by concern: queries, shared optimistic-cache helpers, mutations, completion + undo, move/transfer, positions (re-exported by hooks/use-tasks.ts)
├── lib/            # Shared HTTP/error client (http.ts) under API, auth & OAuth clients; QueryClient setup; date/format/priority/project-tree/task-order/link utilities
├── providers/      # Root QueryProvider wrapper
├── types/          # Shared TypeScript API/domain types
├── views/          # Shared TaskViewLayout / FilteredTaskView shells, view implementations, filters, project task DnD
│   └── settings/   # Stacked sections of SettingsView: account, agents, organizations
└── components/
    ├── sidebar/    # Sidebar shell, per-space project tree & DnD, search box, project & space settings dialogs
    ├── task/       # Task rows, project/date/ongoing grouped lists, bulk selection toolbar, status badge, linkified text
    ├── task-detail/# TaskDetailModal (live task card, text editing), ConflictBanner, TaskProperties side column (DurationField, LabelsField), Comments feed
    ├── quick-add/  # Shared task-creation hook + inline and modal forms
    ├── pickers/    # DueDatePicker (with Someday), ProjectPicker (single or all spaces), PriorityPicker
    ├── settings/   # Shared space/project LabelsEditor and row/delete/name/color subcomponents reused by the statuses editor
    └── ui/         # shadcn/ui + Radix wrappers, AutosizeTextarea, ConfirmDialog
```

## Provider Hierarchy & State Architecture

### Provider Stack & Remount Invariant

The root `/` page nests providers in a fixed order:

`QueryProvider` → `AuthProvider` → `AuthGate` → `SpaceProvider` → main shell (`HomeContent`) → `ProjectFilterProvider` → `TaskSelectionProvider`

- `HomeContent` is intentionally **not** keyed by space so switching spaces does not remount the sidebar or reset its scroll position.
- `TaskSelectionProvider` keys its view-change reset on `${currentSpace.id}:${currentView}` so switching to the same view name in a different space still clears bulk selection.

### Authentication & OAuth Consent Flow

- `AuthProvider` calls `GET /api/v1/auth/me` on mount. It distinguishes `401` (unauthenticated → `AuthGate` navigates to `/login`) from network/5xx errors (renders an error screen with a retry button rather than logging the user out).
- `logout()` navigates to `GET /api/v1/auth/logout`; `logoutEverywhere()` calls `POST /api/v1/auth/logout-all` and redirects to `/login` (available from both the sidebar logout confirmation dialog and **Settings → Account**).
- `/oauth/consent` uses its own standalone client (`lib/oauth-api.ts`). When signed out (`401`), it renders a direct link to `/api/v1/auth/google?oauth_request=<id>` so Google OAuth returns straight to the consent screen instead of `/login`.
- **Known gap:** Deep links to tasks (`&task=<id>`) opened while signed out do not survive Google sign-in—`AuthGate` sends the browser to bare `/login`, and standard login redirects back to `/`.

### Server State (React Query)

- **Global defaults:** `staleTime = 1 minute`, `refetchOnWindowFocus = false`.
- **Live freshness overrides:** `refetchOnWindowFocus = true` is enabled on task lists, single-task detail queries, and comments so background changes by agents or teammates appear when returning to the tab. The open task detail modal also polls its task and comments every 30 seconds (pausing task polling while an update mutation is in flight).
- **Midnight rollover:** A single watcher (`useDayWatcher`, mounted in `HomeContent`) checks the calendar day every minute, on tab visibility change, and when the user's time zone changes. On rollover it invalidates `['tasks']` and re-renders every component calling `useTodayKey()`. Any component showing a date relative to today (`formatDueDate`, `daysFromToday`, calendar "today") must call `useTodayKey()` so overnight tabs stay current.
- **Time zone:** "Today" is computed in the user's configured time zone (`lib/dates.ts`, `setTimeZone`), populated from `user.timezone` during `AuthProvider` initialization. If `user.timezone` is `null`, the app sets and saves the browser's IANA time zone via `PATCH /api/v1/auth/me`. Users can change it in **Settings → Account** (`changeTimeZone`), which invalidates task queries.
- **Query key families** (invalidation matches prefixes):
  - `['tasks', { space, ...filters }]` and `['tasks', 'detail', id]`
  - `['search', query, space]`
  - `['spaces']` and `['spaces', spaceId, 'members']`
  - `['projects', space]`, `['sections', space]`, `['statuses', space]`
  - `['labels', space]` (all labels in space) and `['labels', space, projectId]` (labels available to a project or `'inbox'`)
  - `['comments', taskId]`
  - `['taskPositions', contextType, contextKey, space]`
  - `['agents']`
- **Optimistic updates & concurrency:**
  - Single/bulk task updates, drag moves, and completions/uncompletions patch all cached lists, search results, and detail views optimistically, roll back on failure, and defer invalidation until the last overlapping mutation in the same mutation group settles.
  - A failed completion, reopen, or undo restores only its own task in cached lists rather than snapshotting whole lists, so overlapping completions (e.g. bulk Complete) cannot undo each other.
  - Bulk updates group tasks by space and chunk into `POST /tasks/batch-update` calls of up to 50 tasks each (all-or-nothing per batch).
  - Drag moves insert the task only into cached lists of its own space (every space has an Inbox list).
  - **Completion undo (`hooks/tasks/completion.ts`):** After a task completes, a Sonner toast offers **Undo** for 5 seconds. Additional completions within that window batch into the same toast (`"3 tasks completed"`) and reset the timer. Clicking **Undo** calls `POST /tasks/{id}/uncomplete` for each task, reinserts them into cached lists, and restores any cleared `status_id` via `PATCH /tasks/{id}`.
  - Because optimistic completion or move can remove a task from cached lists before the request runs, an in-memory map (`knownTaskSpaces` in `hooks/tasks/cache.ts`) retains the task's `space_id` so follow-up writes target the right space.
  - Project edits/moves, section updates, label edits, and status edits/reorders also apply optimistically.
- **Invalidation rules:** Task mutations invalidate `['tasks']` and `['search']`, plus `['projects']`, `['labels']`, and `['statuses']` whenever open task counts change. Renaming projects or editing labels/statuses invalidates task queries (tasks embed project names, labels, and statuses). Cross-space task transfers update the detail cache, refresh `knownTaskSpaces`, and invalidate comments, positions, and counts.
- **Global error handling:** `QueryCache` and `MutationCache` watch for `404` `"Space not found"` (e.g. removed from an organization) and refresh `['spaces']`. Failed mutations show an error toast via `MutationCache` except `401` (redirects to `/login`) and status codes marked as caller-handled in mutation metadata (such as `409` edit conflicts).

### Client Persistence Inventory

| Storage | State |
|---------|-------|
| `localStorage` | Multi-space filter selection (`theself.spaceFilter`), collapsed sidebar space blocks (`theself.collapsedSpaces`), collapsed project descriptions (`theself.collapsedProjectDescriptions`) |
| Backend server | Collapsed project sections (`Section.collapsed`) |
| Ephemeral React memory | Shared `ProjectFilter`, bulk `TaskSelection`, per-project status/label filter, `Show completed` toggles, `Completed` date range, one-time newly created agent token |

## Spaces & Cross-Space Mechanics

- **Current space** comes from `?space=<id>` (defaulting to personal). `SpaceProvider` mirrors it synchronously into a module-level fallback (`lib/space.ts`) for writes without an explicit space.
- **Deterministic write targeting:** Task and section mutations derive `X-Space-Id` from the newest cached copy of the target entity (or `knownTaskSpaces`) rather than timing-sensitive global state. Creating a task pairs the chosen project with its space (`TaskCreate.space_id`).
- **Multi-space views (`Today`, `Upcoming`, `No date`, `Overdue`):** When the user belongs to multiple spaces, queries use `X-Space-Id: all` (including `projects`), a space filter appears next to the project filter, sidebar counts for No date and Overdue respect the space filter, and project groups from non-personal spaces are prefixed with the space name. A plain "Add task" in these views defaults to the sole active space when the space filter narrows to one.
- **Single-space views (`Inbox`, `Project`, `Label`, `Completed`, `Search`):** Always query the current space.
- **Cross-space Ongoing lane:** `Today` merges `ongoing` positions across visible spaces; reordering writes each space's tasks with their global lane indices (`positions` query parameter on `POST /tasks/reorder`).

## Domain Features & UI Patterns

### Shared View & Form Building Blocks

- `TaskViewLayout` renders loading/error states (including stale-data refetch banners), `ViewHeader`, content, optional inline add toggle, and prunes bulk selection to currently visible tasks. `FilteredTaskView` wraps it for single-query views (`Inbox`, `Overdue`, `No date`, `Label`).
- Quick-add forms share one state/submit hook (`useAddTaskForm`) across `inline` (stays open keeping defaults; `Escape` closes unless a nested picker is open; outside click closes when empty) and `modal` (resets and closes on submit) variants. Quick-add captures core fields (title, description, schedule, priority, project/space, implicit section); labels, status, and duration are edited in `TaskDetailModal`.

### Task Detail Modal & Conflict Handling

- Reads live server state via `useTask(id)` (seeded from cached lists); local state holds only unsaved text drafts, custom duration input, and popover visibility.
- Completing a task inside the modal closes it immediately (uncompleting keeps it open). Opening a missing, deleted, or forbidden `?task=<id>` shows a toast and strips the parameter.
- Description uses `AutosizeTextarea` (single line until populated, then grows with content). URLs inside the task title are extracted and rendered as clickable links below the title field.
- **Optimistic text conflict resolution:** Editing title or description records initial text and `task.version`, then sends only changed text fields with `expected_version`. On `409`:
  - If the server changed only non-overlapping fields (or the other text field), the client silently retries once from the latest version without disturbing local typing.
  - If the same text field changed concurrently, the modal keeps the user's draft, displays who edited the task (`updated_by.name`) and the server's text, and offers `"Discard mine"` or `"Save mine over it"`.
  - All non-text fields (project, schedule, duration, status, priority, labels) save unconditionally.
- **Authorship & comments:** `created_by` and `updated_by` are intentionally omitted from the task card (only conflict banners cite `updated_by.name`). Below the description, the comments feed displays author (with a `Bot` icon for agents), local timestamp, optional `"edited"` badge, linkified text, and a confirmed delete button for the current user's own comments. Comment editing is not implemented in the web UI.

### Projects, Sections, Schedule, Statuses & Labels

- **Projects & sidebar tree:** One-level subproject nesting (`lib/projects.ts` is the sole flat-to-tree builder). Opened project pages show a foldable, in-place editable `ProjectDescription` below the title (inline subproject blocks omit descriptions). Sidebar drag-and-drop reorders or nests childless projects within a space via `POST /projects/{id}/move`.
- **Sections & project task DnD:** Project pages render unsectioned tasks, collapsible server-persisted sections (with open counts and Rename/Delete menu; deleting a section deletes its tasks), and subproject blocks. A single drag context moves tasks across sections and subprojects via `POST /tasks/{id}/move` (optimistically mirroring server placement). Dragging shows a toast and is blocked while the client-side status/label filter is active. Tasks inside collapsed sections remain counted in headers but are excluded from bulk selection.
- **Task schedule & dates:** `due_date` and `someday` are managed as one unified schedule value (`yyyy-MM-dd`, `SOMEDAY`, or `null`) and always sent together. Someday tasks appear in Upcoming's final group and in project/label/search views, never in Today, Overdue, or No date. "Today" and due-date shortcuts use the user's configured time zone (see "Time zone" above); naive-UTC server timestamps must always be parsed via `parseServerDate` (only `CompletedView` buckets `completed_at` into browser-local calendar days).
- **Space settings, statuses & labels:** The `"…"` menu on a sidebar space header opens `SpaceSettingsDialog`:
  - Organization rename (administrators only; requires explicit `"Save"` or `Enter`).
  - Statuses editor (all members: rename, recolor, reorder via up/down arrows, delete with affected-task count, add). On the task card, the status dropdown appears for open tasks (or tasks still holding a status) and clears via a sibling `×` button.
  - Shared `LabelsEditor` (used in both `SpaceSettingsDialog` and `ProjectFormModal` without an inner `<form>` so it nests cleanly; saves immediately on edit and displays inherited parent/space labels read-only underneath).
- **Bulk selection & filters:** `SelectionToolbar` supports bulk **Complete** (with the same 5-second Undo toast), **Change date** (including Someday/No date), and confirmed bulk **Delete**. `Escape` clears selection unless consumed by an open overlay or text field. `ProjectFilter` is shared in memory across cross-project views; `ProjectTaskFilter` is ephemeral per project page (single status + 3-state include/exclude/off labels).
- **Settings view:** Single stacked page with **Account** (profile, time zone, global logout), **Agents** (personal tokens with one-time copy box, `"Connected app"` OAuth entries, single and bulk revoke), and **Organizations** (per-org member/invitation management, admin role edits, member removal, invitation cancellation, non-admin leave, last-admin guard).

### Ordering Model

- **`ongoing`:** The only context using `GET /tasks/positions`, `POST /tasks/reorder`, and `DELETE /tasks/{id}/position` from the frontend (powers Today's Ongoing lane across spaces).
- **Project/section ordering:** Driven entirely by `POST /tasks/{id}/move` on project pages (Inbox has no drag-and-drop).

### Layout, Keyboard & Accessibility

- Full-viewport `h-dvh` shell: fixed `260px` sidebar from `md` upward; slide-over drawer below `md` (closes on navigation, `Escape`, backdrop click, or Add task) reusing one `Sidebar` instance.
- **No global keyboard shortcuts.** Contextual shortcuts: `Enter` saves and `Shift+Enter` inserts a newline in task title, task description, and comment inputs; `⌘↵` / `Ctrl+Enter` saves `ProjectDescription`; `Escape` cancels inline editors, closes overlays/mobile drawer, and clears bulk selection; `Enter` or `Space` opens a focused task row.
- Task titles use keyboard-accessible `role="button"` `div` elements rather than `<button>` so Firefox still allows dragging draggable rows. Hover-only controls also reveal on `:focus-visible`; icon-only buttons carry `aria-label`.
- **Radix Dialog + Popover scroll caveat:** Popovers opened from inside a dialog portal outside it, where Radix Dialog suppresses external scroll events. `PopoverContent` therefore stops wheel and touch-move propagation—any new scrollable overlay opened from a dialog needs the same handling.

## Backend Contract

Configured via `NEXT_PUBLIC_API_URL` (default `http://localhost:20001/api/v1`; **inlined at build time** by `next build`). Requests send `credentials: 'include'` and `X-Space-Id`. Any `401` in the main API client redirects to `/login`. The three clients (`api.ts`, `auth-api.ts`, `oauth-api.ts`) share the base URL, fetch wrapper, and error parser in `lib/http.ts`, differing only in how they handle `401` (hard redirect, unauthenticated state, or consent sign-in link).

| Area | Endpoints Used |
|------|----------------|
| Auth & OAuth | `GET /auth/me`, `PATCH /auth/me`, `GET /auth/google` (optional `?oauth_request=`), `GET /auth/logout`, `POST /auth/logout-all`, `GET /oauth/requests/{id}`, `POST /oauth/requests/{id}/{approve,deny}` |
| Agents | `GET /auth/agents`, `POST /auth/agents`, `DELETE /auth/agents/{id}` |
| Spaces | `GET /spaces`, `POST /spaces`, `PATCH /spaces/{id}`, `GET/POST /spaces/{id}/members`, `PATCH/DELETE /spaces/{id}/members/{user_id}`, `PATCH/DELETE /spaces/{id}/invitations/{email}` |
| Tasks | `GET/POST /tasks`, `GET/PATCH/DELETE /tasks/{id}`, `POST /tasks/batch-update`, `POST /tasks/{id}/{complete,uncomplete,move,transfer}`, `GET /tasks/positions`, `POST /tasks/reorder`, `DELETE /tasks/{id}/position` |
| Comments | `GET/POST /tasks/{id}/comments`, `DELETE /tasks/{id}/comments/{comment_id}` |
| Projects & Sections | `GET/POST /projects`, `PATCH/DELETE /projects/{id}`, `POST /projects/{id}/move`, `GET/POST /sections`, `PATCH/DELETE /sections/{id}` |
| Labels, Statuses, Search | `GET/POST /labels`, `PATCH/DELETE /labels/{id}`, `GET/POST /statuses`, `PATCH/DELETE /statuses/{id}`, `POST /statuses/reorder`, `GET /search?q=` |

## Styling

App components (outside `components/ui/`) use semantic Tailwind v4 `@theme` tokens defined in `src/app/globals.css` rather than raw hex colors or arbitrary pixel font sizes:

- **Color families:** `ink*` (text hierarchy), `brand*` (primary red & soft active tint), `hairline*` (borders/dividers), `surface*` (warm sidebar/panel tint, hover/active states). Exact hex values live in `src/app/globals.css`.
- **Buttons:** Primary red and secondary subtle actions use `components/ui/button.tsx` with `variant="brand"` / `variant="subtle"` and `size="compact"` (32px); do not hand-copy their classes.
- **Monospace:** `font-mono` uses the system monospace stack; no web font is loaded for it.
- **Text-size tokens:** `text-caption`, `text-ui`, `text-body`, `text-title` (font-size only). Any new text-size token **must** also be registered in `tailwind-merge` (`src/lib/utils.ts`), or `cn()` will treat it as a color class and drop it next to `text-ink`.
- **Priority colors:** Sourced solely from `src/lib/priority.ts`.
- **Light-only runtime:** There is no dark theme and no theme provider; the toaster is pinned to `theme="light"`. Leftover `dark:` classes inside shadcn primitives never activate.

## Commands, Config & Caveats

- **Scripts (`package.json`):** `npm run dev` (port `20000`), `npm run build`, `npm start` (port `20000`), `npm run lint` (`eslint src`). Before committing: `npx tsc --noEmit && npm run lint`.
- **`next.config.ts`:** `output: "standalone"`, `images.unoptimized: true` (disables `/_next/image`), `poweredByHeader: false` (omits `X-Powered-By: Next.js`), `agentRules: false` (prevents `next dev` from generating a local `AGENTS.md`).
- **No automated frontend tests:** Verify UI changes manually in a browser.
- **Backend capabilities not yet exposed in the web UI:** comment editing (`PATCH /tasks/{id}/comments/{id}`), server-side `status_id`/`exclude_label_id` filtering (project pages filter client-side), and `labels_add`/`labels_remove` on `POST /tasks/batch-update`.
