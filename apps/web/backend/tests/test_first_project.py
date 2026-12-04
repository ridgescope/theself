"""The sample project of a new personal space."""
from theself import first_project, spaces
from theself.models import Label, Project, Section, Space, Status, Task, TaskComment, User
from theself.models.label import DEFAULT_LABELS
from theself.models.status import DEFAULT_STATUSES
from theself.principal import ACTOR_AGENT, ACTOR_USER

from conftest import TEST_USER_EMAIL

API = "/api/v1"


def _a_new_space(db):
    """What `migrate_space` leaves in a new space: its statuses and labels."""
    db.add_all(Status(name=name, color=color, position=i) for i, (name, color) in enumerate(DEFAULT_STATUSES))
    db.add_all(Label(name=name, color=color) for name, color in DEFAULT_LABELS)
    db.commit()


def test_the_first_project_shows_every_part_of_a_project(client, db, user):
    _a_new_space(db)
    project = first_project.seed(db, user)
    db.commit()

    assert project.name == "My First Project" and project.description
    sections = db.query(Section).filter(Section.project_id == project.id).order_by(Section.position).all()
    assert [section.name for section in sections] == list(first_project.SECTIONS)

    tasks = db.query(Task).filter(Task.project_id == project.id).all()
    assert len(tasks) == len(first_project.TASKS)
    open_tasks = [task for task in tasks if not task.completed]
    assert {task.priority for task in open_tasks} == {1, 2, 3, 4, None}
    assert {task.status.name for task in open_tasks if task.status} == {name for name, _ in DEFAULT_STATUSES}
    assert any(task.section_id is None for task in open_tasks)
    # nothing is scheduled for the person: no dates, only "some day"
    assert not any(task.due_date for task in tasks) and any(task.someday for task in tasks)
    # a finished task has no status and says when it was finished
    done = [task for task in tasks if task.completed]
    assert done and all(task.completed_at and task.status_id is None for task in done)
    # every label named in the data exists: none was dropped silently
    wanted = {name for spec in first_project.TASKS for name in spec.get("labels", ())}
    assert {label.name for task in tasks for label in task.labels} == wanted
    assert {label.name for label in db.query(Label).filter(Label.project_id == project.id)} == {"auth", "perf"}
    # people and an agent both wrote here
    assert {task.created_by_type for task in tasks} == {ACTOR_USER, ACTOR_AGENT}
    assert {comment.actor_type for comment in db.query(TaskComment)} == {ACTOR_USER, ACTOR_AGENT}

    # and the app reads it: the tasks of the project come in the order they are listed
    listed = client.get(f"{API}/tasks", params={"project_id": project.id}).json()
    assert [task["title"] for task in listed] == [spec["title"] for spec in first_project.TASKS]


def test_a_space_without_the_usual_statuses_and_labels_still_gets_the_project(db, user):
    project = first_project.seed(db, user)
    db.commit()
    tasks = db.query(Task).filter(Task.project_id == project.id).all()
    assert len(tasks) == len(first_project.TASKS)
    assert all(task.status_id is None for task in tasks)


def test_only_a_new_personal_space_gets_the_first_project(db, provisioner):
    newcomer = User(email="newcomer@example.com", name="New")
    db.add(newcomer)
    db.commit()
    spaces.ensure_personal_space(db, newcomer)
    assert ("seed_first_project", "newcomer@example.com", "Personal") in provisioner.calls

    # the same person again, and an organization: nothing is seeded
    provisioner.calls.clear()
    spaces.ensure_personal_space(db, db.query(User).filter(User.email == "newcomer@example.com").one())
    spaces.create_space(db, db.query(User).filter(User.email == TEST_USER_EMAIL).one(), "Acme", "organization")
    assert not [call for call in provisioner.calls if call[0] == "seed_first_project"]
    assert db.query(Space).filter(Space.name == "Acme").count() == 1


def test_signing_up_survives_a_failure_of_the_first_project(db, provisioner, monkeypatch):
    def broken(space, user):
        raise RuntimeError("no such table")

    monkeypatch.setattr(provisioner, "seed_first_project", broken)
    newcomer = User(email="late@example.com")
    db.add(newcomer)
    db.commit()
    assert spaces.ensure_personal_space(db, newcomer).kind == "personal"


def test_the_command_adds_the_project_once(db, user, monkeypatch):
    from theself import users

    monkeypatch.setattr(spaces, "admin_space_session", lambda space: spaces.space_session(user, space))
    assert users.add_first_project(db, user) is True
    assert users.add_first_project(db, user) is False
    assert db.query(Project).filter(Project.name == first_project.PROJECT_NAME).count() == 1
