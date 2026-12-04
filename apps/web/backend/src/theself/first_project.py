"""The project a new person finds in their personal space: "My First Project".

A made-up piece of work, laid out the way a real project is kept here: sections
for the areas of the work, tasks with priorities, statuses and labels,
descriptions that say what is to be done and when it is done, comments from a
person and from an agent, finished tasks. It shows what the parts are for
before the person has made anything of their own; it is an ordinary project,
to be renamed, changed or deleted.

`seed` writes it into a space through a session on that space. It runs once,
when the personal space is created (`spaces.ensure_personal_space`).
"""
from datetime import timedelta

from sqlalchemy.orm import Session

from .models import Project, Section, Status, Task, TaskComment, TaskPosition, User
from .models.label import Label
from .principal import ACTOR_AGENT, ACTOR_USER
from .timeutil import utcnow

PROJECT_NAME = "My First Project"
PROJECT_DESCRIPTION = (
    "A sample project: it shows how work is laid out here. Sections group the tasks; a task has a priority "
    "(P1 is the most urgent) and may have a status and labels; its description says what is to be done and "
    "when it is done, and the progress is written in comments, by people and by agents alike. "
    "Rename it, change it or delete it."
)

# The name the agent of the sample goes by. It is nobody's access: no grant has this id.
AGENT_NAME = "Claude Code"

# Labels of the project itself, next to the labels every space starts with (`models.label.DEFAULT_LABELS`)
PROJECT_LABELS = (
    ("auth", "#7c3aed"),
    ("perf", "#ea580c"),
)

SECTIONS = ("Core API", "Web app", "Observability", "Release")

# One task: its section (None: outside sections), title and the rest. `by` is who created it; a comment is
# (who, text). Tasks stand in the order they are listed. No task has a date: when to do something is the
# person's own plan, and a made-up one would fill their Today and Overdue with work that is not theirs.
TASKS: tuple[dict, ...] = (
    {
        "section": "Core API",
        "title": "Add rate limiting to the token endpoint",
        "priority": 1,
        "status": "In progress",
        "labels": ("feature", "auth"),
        "description": (
            "Context: POST /oauth/token has no per-IP or per-client limit yet, so one client can call it as fast "
            "as the server answers.\n"
            "Files: src/api/routers/oauth.py, tests/test_oauth.py\n"
            "How to verify: pytest tests/test_oauth.py -k rate_limit\n"
            "Done when: more than 30 requests a minute from one address get 429 with a Retry-After header."
        ),
        "comments": (
            (ACTOR_USER, "Keep the limiter in memory for now: one instance is deployed, Redis is not needed yet."),
            (ACTOR_AGENT, "Sliding-window limiter (30 requests a minute per address) is on the branch "
                          "feat/oauth-rate-limit, with 4 unit tests, all passing. Still to check: the Retry-After "
                          "value at the edge of the window. Then to Review."),
        ),
    },
    {
        "section": "Core API",
        "title": "Fix pagination cursor drift on filtered queries",
        "priority": 2,
        "status": "Review",
        "labels": ("bug", "perf"),
        "by": ACTOR_AGENT,
        "description": (
            "Context: with a filter on status, the second page of GET /incidents repeats the last two rows of "
            "the first: the cursor is the offset in the unfiltered list.\n"
            "Files: src/api/pagination.py, tests/test_pagination.py\n"
            "How to verify: pytest tests/test_pagination.py; then page through 500 filtered rows and compare "
            "the ids with one unpaged query.\n"
            "Done when: no id is repeated or missed across pages, with any filter."
        ),
        "comments": (
            (ACTOR_AGENT, "The cursor is now the (created_at, id) of the last row, not an offset. 500 filtered "
                          "rows page through without a repeat or a gap; the query uses the existing index. "
                          "Moved to Review: the change touches every list endpoint."),
        ),
    },
    {
        "section": "Core API",
        "title": "Reject uploads over 10 MB before reading the body",
        "priority": 2,
        "labels": ("bug",),
        "description": (
            "Context: an attachment of any size is read into memory and refused only then; a 2 GB upload takes "
            "the worker down.\n"
            "Files: src/api/routers/attachments.py\n"
            "Done when: a request whose Content-Length is over the limit gets 413 at once, and a body that "
            "grows past it is cut off."
        ),
    },
    {
        "section": "Core API",
        "title": "Document the webhook retry and backoff schedule",
        "priority": 3,
        "labels": ("docs",),
        "description": "The schedule is in the code only (src/api/webhooks/delivery.py). Write it down in "
                       "docs/webhooks.md: the delays, the number of attempts, what counts as a failure.",
    },
    {
        "section": "Web app",
        "title": "Signed-in user sees the login page for a moment before the app",
        "priority": 2,
        "status": "Waiting",
        "labels": ("bug", "auth"),
        "description": (
            "Context: the login page renders before the session is checked, so every reload flashes it.\n"
            "Files: src/web/app/login/page.tsx, src/web/contexts/auth-context.tsx\n"
            "Done when: a signed-in user never sees the login page, and a signed-out one sees it without a "
            "blank frame first."
        ),
        "comments": (
            (ACTOR_AGENT, "Two ways to fix it: hold the page until the session is known (a blank frame of about "
                          "100 ms), or decide on the server from the cookie (no blank frame, but the page stops "
                          "being static). Which one? Waiting for the answer."),
        ),
    },
    {
        "section": "Web app",
        "title": "Show an empty state on the incidents page",
        "priority": 3,
        "labels": ("feature",),
        "description": "A team with no incidents sees an empty table and takes it for an error. Say that there "
                       "are none and offer to create the first.",
    },
    {
        "section": "Web app",
        "title": "Keyboard shortcut to acknowledge an incident",
        "priority": 4,
        "labels": ("feature",),
        "someday": True,
        "description": "Asked for twice by on-call people. `a` on the focused row; not before the incidents "
                       "page is reworked.",
    },
    {
        "section": "Observability",
        "title": "Export OpenTelemetry traces for background jobs",
        "priority": 2,
        "status": "Blocked",
        "labels": ("infra",),
        "by": ACTOR_AGENT,
        "description": (
            "Context: requests are traced, background jobs are not, so a slow import cannot be told from a "
            "stuck one.\n"
            "Files: src/worker/runner.py, deploy/otel-collector.yaml\n"
            "How to verify: run one import and find its trace, with a span for every batch.\n"
            "Done when: every job has a trace linked to the request that queued it."
        ),
        "comments": (
            (ACTOR_AGENT, "Blocked: the collector in staging accepts traces only from the API's network. The "
                          "worker's network has to be allowed in the firewall first, and I have no access to "
                          "it. The code is ready on feat/worker-traces."),
        ),
    },
    {
        "section": "Observability",
        "title": "Add a slow-query log alert threshold",
        "priority": 3,
        "labels": ("perf", "infra"),
        "description": "Alert when more than 5 queries a minute take over 500 ms. Today the slow-query log is "
                       "read only after someone complains.",
    },
    {
        "section": "Observability",
        "title": "Benchmark the batch import on files of up to 50k rows",
        "priority": 4,
        "labels": ("perf",),
        "someday": True,
    },
    {
        "section": "Release",
        "title": "Cut release v0.4.0",
        "priority": 1,
        "labels": ("urgent",),
        "description": (
            "Goes out when everything in Review is closed.\n"
            "1. Merge the release branch, tag v0.4.0.\n"
            "2. Deploy to staging, run the smoke tests.\n"
            "3. Deploy to production, watch the error rate for 30 minutes.\n"
            "4. Publish the changelog."
        ),
    },
    {
        "section": "Release",
        "title": "Write the changelog for v0.4.0",
        "priority": 3,
        "labels": ("docs",),
    },
    {
        "section": None,
        "title": "Questions for the next team call",
        "description": "- Do we keep supporting API v1 after v0.4.0?\n- Who is on call during the release?",
    },
    {
        "section": None,
        "title": "Set up CI: lint, type check and tests on every push",
        "priority": 2,
        "labels": ("infra",),
        "by": ACTOR_AGENT,
        "completed": True,
        "comments": (
            (ACTOR_AGENT, "The workflow runs on every push and pull request: lint, type check, tests, about "
                          "4 minutes in all. The main branch now requires it to pass."),
        ),
    },
    {
        "section": None,
        "title": "Choose the queue for background jobs",
        "priority": 3,
        "completed": True,
        "comments": (
            (ACTOR_USER, "Decided: a table in the database we already have. No new service until the jobs "
                         "outgrow it."),
        ),
    },
)


def seed(db: Session, user: User) -> Project:
    """Write the sample project into the space of `db` as the work of `user`. The caller commits.

    Statuses and labels of the space are found by name: a task whose status or label
    the space does not have is written without it.
    """
    now = utcnow()
    # The project reads as work of the last few days: begun three days ago, talked over since
    begun = now - timedelta(days=3)
    person = {"type": ACTOR_USER, "id": user.id, "name": user.name or user.email}
    agent = {"type": ACTOR_AGENT, "id": None, "name": AGENT_NAME}
    actors = {ACTOR_USER: person, ACTOR_AGENT: agent}

    last = db.query(Project.position).filter(Project.parent_id.is_(None)).order_by(Project.position.desc()).first()
    project = Project(
        name=PROJECT_NAME, description=PROJECT_DESCRIPTION, position=(last[0] + 1) if last else 0, user_id=user.id,
    )
    db.add(project)
    db.flush()

    sections = {
        name: Section(name=name, project_id=project.id, position=position, user_id=user.id)
        for position, name in enumerate(SECTIONS)
    }
    db.add_all(sections.values())
    labels = {label.name: label for label in db.query(Label).filter(Label.project_id.is_(None)).all()}
    for name, color in PROJECT_LABELS:
        labels[name] = Label(name=name, color=color, project_id=project.id, user_id=user.id)
        db.add(labels[name])
    statuses = {status.name: status for status in db.query(Status).all()}
    db.flush()

    for position, spec in enumerate(TASKS):
        by = actors[spec.get("by", ACTOR_USER)]
        completed = spec.get("completed", False)
        status = None if completed else statuses.get(spec.get("status", ""))
        section = sections.get(spec["section"])
        task = Task(
            title=spec["title"],
            description=spec.get("description"),
            priority=spec.get("priority"),
            project_id=project.id,
            section_id=section.id if section else None,
            status_id=status.id if status else None,
            someday=spec.get("someday", False),
            completed=completed,
            # An hour ago: the Completed view opens on the last day
            completed_at=now - timedelta(hours=1) if completed else None,
            deleted=False,
            user_id=user.id,
            created_at=begun + timedelta(minutes=position),
            updated_at=begun + timedelta(minutes=position),
            version=1,
            created_by_type=by["type"], created_by_id=by["id"], created_by_name=by["name"],
            updated_by_type=by["type"], updated_by_id=by["id"], updated_by_name=by["name"],
        )
        task.labels = [labels[name] for name in spec.get("labels", ()) if name in labels]
        db.add(task)
        db.flush()
        db.add(TaskPosition(task_id=task.id, context_type="project", context_key=project.id, position=position))
        for number, (who, body) in enumerate(spec.get("comments", ())):
            author = actors[who]
            # The first a day after the task was written, the next ones three hours apart
            written = begun + timedelta(days=1, minutes=position) + timedelta(hours=3 * number)
            db.add(TaskComment(
                task_id=task.id, body=body, actor_type=author["type"], actor_id=author["id"],
                actor_name=author["name"], created_at=written, updated_at=written,
            ))
    db.flush()
    return project
