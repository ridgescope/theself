"""What only MySQL can show: a user's own database account reaches that user's spaces and nothing else.

These tests use the local MySQL container through the admin account
(`ADMIN_DATABASE_URL`, by default root on localhost:20002). They create
throwaway databases and accounts and drop them afterwards. Without a reachable
MySQL they are skipped.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from theself import first_project, spaces
from theself.database import admin_engine
from theself.models import Label, Project, Section, Space, Task, TaskComment, TaskPosition, User
from theself.move_project import move_project
from theself.principal import Principal

from conftest import REAL_PROVISIONER, REAL_SPACE_SESSION


def _mysql_available() -> bool:
    try:
        with admin_engine.connect() as conn:
            return conn.dialect.name == "mysql" and conn.execute(text("SELECT 1")).scalar() == 1
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _mysql_available(), reason="local MySQL (admin account) is not reachable")


@pytest.fixture
def mysql(monkeypatch):
    """Real provisioning, plus factories for throwaway users and spaces that are dropped afterwards."""
    monkeypatch.setattr(spaces, "provisioner", REAL_PROVISIONER)
    monkeypatch.setattr(spaces, "space_session", REAL_SPACE_SESSION)
    # names, not rows: a test may hand the rows to a session that expires them
    created_users: list[str] = []
    created_spaces: list[str] = []

    class Factory:
        def user(self) -> User:
            user = User(id=str(uuid.uuid4()), email=f"{uuid.uuid4().hex}@example.com", db_user="t" + uuid.uuid4().hex[:30])
            REAL_PROVISIONER.ensure_db_user(user)
            created_users.append(user.db_user)
            return user

        def space(self, *members: User) -> Space:
            space = Space(id=str(uuid.uuid4()), name="test", kind="organization", db_name="testspace" + uuid.uuid4().hex)
            REAL_PROVISIONER.create_database(space.db_name)
            REAL_PROVISIONER.migrate_space(space.db_name)
            created_spaces.append(space.db_name)
            # The tests here start from a space without the labels a new space is given
            with admin_engine.begin() as conn:
                conn.execute(text(f"DELETE FROM {space.db_name}.labels"))
            for member in members:
                REAL_PROVISIONER.grant(member, space)
            return space

    yield Factory()

    with admin_engine.begin() as conn:
        for db_user in created_users:
            spaces.drop_engine(db_user)
            conn.execute(text(f"DROP USER IF EXISTS {spaces._account(db_user)}"))
        for db_name in created_spaces:
            conn.execute(text(f"DROP DATABASE IF EXISTS {spaces._ident(db_name)}"))


def _add_project(user: User, space: Space, name: str) -> str:
    with spaces.space_session(user, space) as db:
        project = Project(name=name, position=0, user_id=user.id)
        db.add(project)
        db.commit()
        return project.id


def _project_names(user: User, space: Space) -> list[str]:
    with spaces.space_session(user, space) as db:
        return [project.name for project in db.query(Project)]


def _denied(user: User, space: Space) -> bool:
    try:
        _project_names(user, space)
    except DBAPIError as error:
        # 1142: command denied on the table; 1044: access denied to the database
        return error.orig.args[0] in (1142, 1044)
    return False


def test_user_reads_and_writes_only_their_own_space(mysql):
    alice, bob = mysql.user(), mysql.user()
    alices, bobs = mysql.space(alice), mysql.space(bob)

    _add_project(alice, alices, "alice's project")
    _add_project(bob, bobs, "bob's project")

    assert _project_names(alice, alices) == ["alice's project"]
    assert _project_names(bob, bobs) == ["bob's project"]
    assert _denied(alice, bobs)
    assert _denied(bob, alices)


def test_raw_sql_cannot_cross_into_another_space(mysql):
    """Even a query written by an attacker, naming the other database outright, is refused by MySQL."""
    alice, bob = mysql.user(), mysql.user()
    alices, bobs = mysql.space(alice), mysql.space(bob)
    _add_project(bob, bobs, "secret")

    with spaces.space_session(alice, alices) as db:
        for statement in (
            f"SELECT name FROM {bobs.db_name}.projects",
            f"SELECT a.id FROM {alices.db_name}.projects a JOIN {bobs.db_name}.projects b ON 1 = 1",
            f"INSERT INTO {bobs.db_name}.projects (id, name, position) VALUES ('x', 'planted', 0)",
            f"DROP TABLE {bobs.db_name}.projects",
            "SELECT User FROM mysql.user",
            f"SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = '{bobs.db_name}'",
        ):
            try:
                rows = db.execute(text(statement)).all()
            except DBAPIError as error:
                # refused for lack of rights (on the table, on the database), not because the statement is wrong anyway
                assert error.orig.args[0] in (1142, 1044), (statement, error.orig.args)
                db.rollback()
                continue
            # information_schema answers, but only about what the account may see
            assert rows == [], statement
    assert _project_names(bob, bobs) == ["secret"]


def test_user_account_cannot_change_the_schema_of_its_own_space(mysql):
    alice = mysql.user()
    space = mysql.space(alice)
    with spaces.space_session(alice, space) as db:
        for statement in ("DROP TABLE tasks", "ALTER TABLE tasks ADD COLUMN x INT", "CREATE TABLE extra (id INT)"):
            with pytest.raises(DBAPIError) as refused:
                db.execute(text(statement.replace("tasks", f"{space.db_name}.tasks").replace("extra", f"{space.db_name}.extra")))
            assert refused.value.orig.args[0] == 1142, (statement, refused.value.orig.args)  # command denied
            db.rollback()


def test_membership_is_a_grant_and_removal_is_a_revoke(mysql):
    alice, bob = mysql.user(), mysql.user()
    org = mysql.space(alice)
    _add_project(alice, org, "shared")

    assert _denied(bob, org)
    REAL_PROVISIONER.grant(bob, org)
    assert _project_names(bob, org) == ["shared"]

    # One connection of the member sees both of their spaces
    bobs = mysql.space(bob)
    _add_project(bob, bobs, "private")
    with spaces.space_session(bob, bobs) as db:
        both = db.execute(text(
            f"SELECT name FROM {bobs.db_name}.projects UNION ALL SELECT name FROM {org.db_name}.projects ORDER BY name"
        )).scalars().all()
    assert both == ["private", "shared"]

    REAL_PROVISIONER.revoke(bob, org)
    assert _denied(bob, org)
    assert _project_names(bob, bobs) == ["private"]
    assert REAL_PROVISIONER.granted_databases(bob) == {bobs.db_name}


def test_password_is_derived_and_reset_by_ensure(mysql):
    alice = mysql.user()
    space = mysql.space(alice)
    with admin_engine.begin() as conn:
        conn.execute(text(f"ALTER USER {spaces._account(alice.db_user)} IDENTIFIED BY 'something-else'"))
    spaces.drop_engine(alice.db_user)
    with pytest.raises(DBAPIError):
        _project_names(alice, space)

    REAL_PROVISIONER.ensure_db_user(alice)
    spaces.drop_engine(alice.db_user)
    assert _project_names(alice, space) == []


def test_move_project_between_spaces(mysql):
    alice = mysql.user()
    personal, org = mysql.space(alice), mysql.space(alice)

    with spaces.space_session(alice, personal) as db:
        parent = Project(name="Parent", position=0)
        db.add(parent)
        db.flush()
        child = Project(name="Child", position=0, parent_id=parent.id)
        other = Project(name="Stays", position=1)
        db.add_all([child, other])
        db.flush()
        section = Section(name="S", project_id=child.id, position=0)
        label, unused = Label(name="urgent", color="#ff0000"), Label(name="unused", color="#00ff00")
        db.add_all([section, label, unused])
        db.flush()
        open_task = Task(title="open", project_id=child.id, section_id=section.id, labels=[label])
        done_task = Task(title="done", project_id=child.id, completed=True)
        kept_task = Task(title="kept", project_id=other.id, labels=[label])
        db.add_all([open_task, done_task, kept_task])
        db.flush()
        db.add_all([
            TaskPosition(task_id=open_task.id, context_type="project", context_key=child.id, position=0),
            TaskPosition(task_id=kept_task.id, context_type="project", context_key=other.id, position=0),
            TaskComment(task_id=open_task.id, body="by person", actor_type="user", actor_id=alice.id, actor_name="A"),
            TaskComment(task_id=done_task.id, body="by agent", actor_type="agent", actor_id="g", actor_name="Claude"),
            TaskComment(task_id=kept_task.id, body="stays behind", actor_type="user", actor_id=alice.id, actor_name="A"),
        ])
        db.commit()
        child_id, parent_id = child.id, parent.id
    with spaces.space_session(alice, org) as db:
        db.add_all([Project(name="Existing", position=0), Label(name="urgent", color="#0000ff")])
        db.commit()

    with admin_engine.begin() as conn:
        with pytest.raises(ValueError):
            move_project(conn, personal.db_name, org.db_name, parent_id)  # it has a subproject
        moved = move_project(conn, personal.db_name, org.db_name, child_id)
    assert moved == {"projects": 1, "sections": 1, "tasks": 2, "task_positions": 1, "task_comments": 2, "task_labels": 1}

    with spaces.space_session(alice, org) as db:
        projects = [(p.name, p.parent_id, p.position) for p in db.query(Project).order_by(Project.position)]
        assert projects == [("Existing", None, 0), ("Child", None, 1)]
        tasks = {t.title: t for t in db.query(Task)}
        assert set(tasks) == {"open", "done"}
        assert tasks["open"].section_id == db.query(Section).one().id
        # the destination's own label of that name is reused, not duplicated
        assert [(l.name, l.color) for l in db.query(Label)] == [("urgent", "#0000ff")]
        assert [l.name for l in tasks["open"].labels] == ["urgent"]
        assert db.query(TaskPosition).count() == 1
        assert sorted((c.body, c.actor_type, c.actor_name) for c in db.query(TaskComment)) == [("by agent", "agent", "Claude"), ("by person", "user", "A")]
        assert {task.version for task in db.query(Task)} == {2} and {task.updated_by_name for task in db.query(Task)} == {"maintenance"}
    with spaces.space_session(alice, personal) as db:
        assert db.query(TaskComment).one().body == "stays behind"
        assert sorted(p.name for p in db.query(Project)) == ["Parent", "Stays"]
        assert [t.title for t in db.query(Task)] == ["kept"]
        assert db.query(Section).count() == 0
        assert db.query(TaskPosition).count() == 1
        assert sorted(l.name for l in db.query(Label)) == ["unused", "urgent"]
        assert [l.name for l in db.query(Task).one().labels] == ["urgent"]


def test_first_project_is_written_into_a_real_space(mysql):
    """The sample project goes in with the admin account, and its owner reads it with their own."""
    owner = mysql.user()
    space = mysql.space(owner)
    REAL_PROVISIONER.seed_first_project(space, owner)
    with spaces.space_session(owner, space) as db:
        project = db.query(Project).one()
        assert project.name == first_project.PROJECT_NAME
        tasks = db.query(Task).filter(Task.project_id == project.id).all()
        assert len(tasks) == len(first_project.TASKS)
        # the statuses of a new space are there, so the tasks that have one keep it
        assert {task.status.name for task in tasks if task.status} == {"In progress", "Waiting", "Review", "Blocked"}


def test_schema_version_is_recorded(mysql):
    space = mysql.space()
    with admin_engine.connect() as conn:
        assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalars().all() == [spaces.SCHEMA_VERSION]
    # running it again changes nothing
    REAL_PROVISIONER.migrate_space(space.db_name)
    with admin_engine.connect() as conn:
        assert conn.execute(text(f"SELECT COUNT(*) FROM {space.db_name}.schema_version")).scalar() == 1


def test_pending_schema_steps_run_once_and_are_recorded(mysql, monkeypatch):
    space = mysql.space()
    ran = []
    monkeypatch.setattr(spaces, "SCHEMA_VERSION", spaces.SCHEMA_VERSION + 2)
    monkeypatch.setattr(spaces, "MIGRATIONS", {
        spaces.SCHEMA_VERSION - 1: lambda conn, db_name: ran.append("first"),
        spaces.SCHEMA_VERSION: lambda conn, db_name: ran.append("second"),
    })
    REAL_PROVISIONER.migrate_space(space.db_name)
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert ran == ["first", "second"]
    with admin_engine.connect() as conn:
        assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalar() == spaces.SCHEMA_VERSION


def test_listing_many_spaces_uses_one_connection_at_a_time(mysql, monkeypatch):
    """A user's pool has a handful of connections; "all spaces" must work with more spaces than that."""
    from theself import auth

    alice = mysql.user()
    many = [mysql.space(alice) for _ in range(7)]
    for index, space in enumerate(many):
        _add_project(alice, space, f"project {index}")
    monkeypatch.setattr(auth, "_requested_spaces", lambda *args, **kwargs: many)

    dependency = auth.get_dbs(request=None, principal=Principal.of_user(alice), control=None)
    names, busiest = [], 0
    for db in next(dependency):
        names += [project.name for project in db.query(Project)]
        busiest = max(busiest, spaces.user_engine(alice).pool.checkedout())
    dependency.close()

    assert names == [f"project {index}" for index in range(7)]
    assert busiest == 1
    assert spaces.user_engine(alice).pool.checkedout() == 0


def _legacy_database(mysql, user_rows):
    """A database shaped like the one of the time before spaces: space tables plus `users`, referenced by tasks."""
    legacy = mysql.space()
    with admin_engine.begin() as conn:
        db = spaces._ident(legacy.db_name)
        conn.execute(text(
            f"CREATE TABLE {db}.users (id VARCHAR(36) PRIMARY KEY, email VARCHAR(255), name VARCHAR(255), "
            "picture VARCHAR(500), token_version INT, created_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text(f"DROP TABLE {db}.schema_version"))
        for user_id, email in user_rows:
            conn.execute(text(f"INSERT INTO {db}.users VALUES (:id, :email, 'N', NULL, 3, NOW(), NOW())"), {"id": user_id, "email": email})
        conn.execute(text(f"ALTER TABLE {db}.tasks ADD CONSTRAINT tasks_user FOREIGN KEY (user_id) REFERENCES {db}.users (id)"))
        conn.execute(text(f"INSERT INTO {db}.tasks (id, title, user_id, someday) VALUES ('t1', 'kept', :id, 0)"), {"id": user_rows[0][0]})
    return legacy.db_name


def _legacy_state(db_name):
    with admin_engine.connect() as conn:
        has_users = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = :db AND TABLE_NAME = 'users'"
        ), {"db": db_name}).scalar()
        foreign_keys = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = :db AND REFERENCED_TABLE_NAME = 'users'"
        ), {"db": db_name}).scalar()
        tasks = conn.execute(text(f"SELECT title FROM {db_name}.tasks")).scalars().all()
    return bool(has_users), foreign_keys, tasks


def test_legacy_database_becomes_its_users_personal_space(mysql, db, monkeypatch):
    from theself.config import settings
    from theself.models import Membership

    legacy = _legacy_database(mysql, [("legacy-user-1", "Legacy@Example.com")])
    monkeypatch.setattr(settings, "legacy_database", legacy)

    spaces._adopt_legacy_database(db)
    # the control rows are committed before anything is dropped: an interruption here loses nothing
    adopted = db.query(Space).filter(Space.db_name == legacy).one()
    owner = db.query(User).filter(User.id == "legacy-user-1").one()
    assert (owner.email, owner.token_version, adopted.kind) == ("legacy@example.com", 3, "personal")
    assert db.query(Membership).filter(Membership.user_id == owner.id, Membership.space_id == adopted.id).one().role == "owner"
    assert _legacy_state(legacy) == (True, 1, ["kept"])

    # the next step (also what a restart after an interruption runs) finishes it, and is repeatable
    spaces._detach_legacy_users(db)
    assert _legacy_state(legacy) == (False, 0, ["kept"])
    spaces._detach_legacy_users(db)
    assert _legacy_state(legacy) == (False, 0, ["kept"])


def test_legacy_database_of_several_users_is_not_adopted(mysql, db, monkeypatch):
    from theself.config import settings

    legacy = _legacy_database(mysql, [("legacy-a", "a@example.com"), ("legacy-b", "b@example.com")])
    monkeypatch.setattr(settings, "legacy_database", legacy)

    with pytest.raises(RuntimeError):
        spaces._adopt_legacy_database(db)
    db.rollback()
    assert db.query(Space).filter(Space.db_name == legacy).count() == 0
    assert _legacy_state(legacy) == (True, 1, ["kept"])


def test_move_task_between_spaces(mysql):
    from theself.move_project import move_task

    alice = mysql.user()
    personal, org = mysql.space(alice), mysql.space(alice)

    with spaces.space_session(alice, personal) as db:
        project = Project(name="Home", position=0)
        db.add(project)
        db.flush()
        section = Section(name="S", project_id=project.id, position=0)
        urgent, fresh = Label(name="urgent", color="#ff0000"), Label(name="fresh", color="#00ff00")
        db.add_all([section, urgent, fresh])
        db.flush()
        task = Task(title="moving", project_id=project.id, section_id=section.id, priority=2, due_date=date(2026, 12, 1), labels=[urgent, fresh])
        stays = Task(title="stays", project_id=project.id, labels=[urgent])
        db.add_all([task, stays])
        db.flush()
        db.add_all([
            TaskPosition(task_id=task.id, context_type="project", context_key=project.id, position=0),
            TaskPosition(task_id=task.id, context_type="ongoing", context_key="ongoing", position=4),
            TaskPosition(task_id=stays.id, context_type="project", context_key=project.id, position=1),
        ])
        db.commit()
        task_id = task.id
    with spaces.space_session(alice, org) as db:
        work = Project(name="Work", position=0)
        db.add_all([work, Label(name="urgent", color="#0000ff")])
        db.flush()
        existing = Task(title="existing", project_id=work.id)
        db.add(existing)
        db.flush()
        db.add(TaskPosition(task_id=existing.id, context_type="project", context_key=work.id, position=0))
        db.commit()
        work_id = work.id

    # on the user's own connection, as the API does it
    with spaces.space_session(alice, personal) as db:
        move_task(db.connection(), personal.db_name, org.db_name, task_id, work_id)
        db.commit()

    with spaces.space_session(alice, org) as db:
        moved = db.get(Task, task_id)
        assert (moved.title, moved.project_id, moved.section_id, moved.priority) == ("moving", work_id, None, 2)
        # "urgent" is the organization's own label; "fresh" came along
        assert sorted((l.name, l.color) for l in moved.labels) == [("fresh", "#00ff00"), ("urgent", "#0000ff")]
        positions = {(p.context_type, p.context_key): p.position for p in db.query(TaskPosition).filter(TaskPosition.task_id == task_id)}
        assert positions == {("project", work_id): 1, ("ongoing", "ongoing"): 4}
    with spaces.space_session(alice, personal) as db:
        assert [t.title for t in db.query(Task)] == ["stays"]
        assert db.query(TaskPosition).count() == 1
        assert sorted(l.name for l in db.query(Label)) == ["fresh", "urgent"]

    # into the Inbox of the other space, and a task that is not there
    with spaces.space_session(alice, org) as db:
        move_task(db.connection(), org.db_name, personal.db_name, task_id, None)
        with pytest.raises(LookupError):
            move_task(db.connection(), org.db_name, personal.db_name, "nonexistent", None)
        db.commit()
    with spaces.space_session(alice, personal) as db:
        back = db.get(Task, task_id)
        assert back.project_id is None
        assert db.query(TaskPosition).filter(TaskPosition.task_id == task_id, TaskPosition.context_key == "inbox").count() == 1


def test_move_task_needs_rights_on_both_spaces(mysql):
    """The move runs as the user: someone who is not a member of the destination cannot push a task into it."""
    from theself.move_project import move_task

    alice, bob = mysql.user(), mysql.user()
    alices, bobs = mysql.space(alice), mysql.space(bob)
    with spaces.space_session(alice, alices) as db:
        task = Task(title="mine")
        db.add(task)
        db.commit()
        task_id = task.id

    with spaces.space_session(alice, alices) as db:
        with pytest.raises(DBAPIError):
            move_task(db.connection(), alices.db_name, bobs.db_name, task_id, None)
        db.rollback()
    with spaces.space_session(alice, alices) as db:
        assert db.get(Task, task_id) is not None
    with spaces.space_session(bob, bobs) as db:
        assert db.query(Task).count() == 0


def test_moved_label_can_be_moved_again_after_its_copy_was_renamed(mysql):
    """A label created in the destination gets its own id: the source label stays free to travel again."""
    from theself.move_project import move_task

    alice = mysql.user()
    a, b = mysql.space(alice), mysql.space(alice)
    with spaces.space_session(alice, a) as db:
        bug = Label(name="Bug", color="#ff0000")
        twin = Label(name="Twin", color="#111111")
        twin_again = Label(name="Twin", color="#222222")
        db.add_all([bug, twin, twin_again])
        db.flush()
        first = Task(title="first", labels=[bug])
        second = Task(title="second", labels=[bug, twin, twin_again])
        db.add_all([first, second])
        db.commit()
        first_id, second_id, bug_id = first.id, second.id, bug.id

    with spaces.space_session(alice, a) as db:
        move_task(db.connection(), a.db_name, b.db_name, first_id, None)
        db.commit()
    with spaces.space_session(alice, b) as db:
        copy = db.query(Label).filter(Label.name == "Bug").one()
        assert copy.id != bug_id
        copy.name = "Defect"
        db.commit()

    # "Bug" is not in B by name any more: it is created again, and two labels of one name become one
    with spaces.space_session(alice, a) as db:
        move_task(db.connection(), a.db_name, b.db_name, second_id, None)
        db.commit()
    with spaces.space_session(alice, b) as db:
        assert sorted(label.name for label in db.get(Task, second_id).labels) == ["Bug", "Twin"]
        assert sorted(label.name for label in db.get(Task, first_id).labels) == ["Defect"]
        assert db.query(Label).count() == 3


def test_start_adds_the_constraints_an_older_database_lacks(mysql):
    space = mysql.space()
    db = space.db_name
    with admin_engine.begin() as conn:
        # as the adopted legacy database is: plain columns, some dangling references
        for table, column in (("projects", "parent_id"), ("tasks", "section_id")):
            name = conn.execute(text(
                "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = :db "
                "AND TABLE_NAME = :table AND COLUMN_NAME = :column AND REFERENCED_TABLE_NAME IS NOT NULL"
            ), {"db": db, "table": table, "column": column}).scalar()
            conn.execute(text(f"ALTER TABLE {db}.{table} DROP FOREIGN KEY {name}"))
        now = "2026-01-01 00:00:00"
        conn.execute(text(
            f"INSERT INTO {db}.projects (id, name, position, parent_id, created_at, updated_at) VALUES "
            f"('p1', 'Kept', 0, NULL, '{now}', '{now}'), ('p2', 'Orphan', 1, 'gone', '{now}', '{now}')"
        ))
        conn.execute(text(
            f"INSERT INTO {db}.tasks (id, title, section_id, someday, created_at, updated_at) VALUES "
            f"('t1', 'dangling', 'gone', 0, '{now}', '{now}')"
        ))

    REAL_PROVISIONER.migrate_space(db)
    REAL_PROVISIONER.migrate_space(db)  # and again: nothing left to do

    with admin_engine.connect() as conn:
        assert spaces._foreign_key_exists(conn, db, "projects", "parent_id")
        assert spaces._foreign_key_exists(conn, db, "tasks", "section_id")
        assert conn.execute(text(f"SELECT parent_id FROM {db}.projects WHERE id = 'p2'")).scalar() is None
        assert conn.execute(text(f"SELECT section_id FROM {db}.tasks WHERE id = 't1'")).scalar() is None




# --- the schema steps themselves (the tests above use stand-ins) --------------

V2_COLUMNS = {"version", "created_by_type", "created_by_id", "created_by_name", "updated_by_type", "updated_by_id", "updated_by_name"}


def _as_version_1(db_name: str, keep: set[str] = frozenset(), version: int | None = 1) -> None:
    """Make a space database look as it did before schema version 2, with a task in it."""
    with admin_engine.begin() as conn:
        for column in V2_COLUMNS - set(keep):
            conn.execute(text(f"ALTER TABLE {db_name}.tasks DROP COLUMN {column}"))
        conn.execute(text(
            f"INSERT INTO {db_name}.tasks (id, title, someday, created_at, updated_at) "
            "VALUES ('old', 'from before', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        if version is None:
            conn.execute(text(f"DELETE FROM {db_name}.schema_version"))
        else:
            conn.execute(text(f"UPDATE {db_name}.schema_version SET version = {version}"))


def _schema_state(db_name: str) -> tuple:
    with admin_engine.connect() as conn:
        return (
            conn.execute(text(f"SELECT version FROM {db_name}.schema_version")).scalars().all(),
            spaces._column_names(conn, db_name, "tasks") & V2_COLUMNS,
            conn.execute(text(f"SELECT title, version, created_by_id, updated_by_name FROM {db_name}.tasks")).all(),
        )


# (the number is written out once, in the first test below: a step added without a look at these tests fails there)
MIGRATED = ([spaces.SCHEMA_VERSION], V2_COLUMNS, [("from before", 1, None, None)])
DEFAULT_STATUS_NAMES = ["In progress", "Waiting", "Review", "Blocked"]


def _statuses(db_name: str) -> list[str]:
    with admin_engine.connect() as conn:
        return conn.execute(text(f"SELECT name FROM {db_name}.statuses ORDER BY position")).scalars().all()


def test_new_space_starts_with_the_default_statuses_and_labels():
    from theself.models.label import DEFAULT_LABELS
    from theself.models.status import DEFAULT_STATUSES
    db = "testspace" + uuid.uuid4().hex
    REAL_PROVISIONER.create_database(db)
    try:
        REAL_PROVISIONER.migrate_space(db)
        REAL_PROVISIONER.migrate_space(db)  # a second start adds nothing
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT name, color FROM {db}.statuses ORDER BY position")).all() == list(DEFAULT_STATUSES)
            assert sorted(conn.execute(text(f"SELECT name, color, project_id FROM {db}.labels")).all()) == sorted(
                (name, color, None) for name, color in DEFAULT_LABELS
            )
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {db}"))


def test_existing_space_is_not_given_labels(mysql):
    space = mysql.space()  # its labels removed, as a space whose owner deleted them
    REAL_PROVISIONER.migrate_space(space.db_name)
    with admin_engine.connect() as conn:
        assert conn.execute(text(f"SELECT COUNT(*) FROM {space.db_name}.labels")).scalar() == 0


def test_new_space_is_created_at_the_current_schema(mysql):
    space = mysql.space()
    assert spaces.SCHEMA_VERSION == 8
    assert _schema_state(space.db_name) == ([8], V2_COLUMNS, [])
    # with the statuses a space starts with
    assert _statuses(space.db_name) == DEFAULT_STATUS_NAMES


def _as_version_2(db_name: str) -> None:
    """Make a space database look as it did before tasks had a status, with a task in it."""
    with admin_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {db_name}.tasks DROP FOREIGN KEY {_status_key(conn, db_name)}"))
        conn.execute(text(f"ALTER TABLE {db_name}.tasks DROP COLUMN status_id"))
        conn.execute(text(f"DELETE FROM {db_name}.statuses"))
        conn.execute(text(
            f"INSERT INTO {db_name}.tasks (id, title, someday, version, created_at, updated_at) "
            "VALUES ('old', 'from before', 0, 4, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(f"UPDATE {db_name}.schema_version SET version = 2"))


def _status_key(conn, db_name: str) -> str | None:
    return conn.execute(text(
        "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = :db "
        "AND TABLE_NAME = 'tasks' AND COLUMN_NAME = 'status_id' AND REFERENCED_TABLE_NAME = 'statuses'"
    ), {"db": db_name}).scalar()


def test_version_2_database_gets_statuses_and_tasks_a_status_column(mysql):
    space = mysql.space()
    _as_version_2(space.db_name)
    for _again in range(2):  # the second time there is nothing left to do
        REAL_PROVISIONER.migrate_space(space.db_name)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            assert _status_key(conn, space.db_name)
            # the task that was there is as it was, without a status
            assert conn.execute(text(f"SELECT title, version, status_id FROM {space.db_name}.tasks")).all() == [("from before", 4, None)]
        assert _statuses(space.db_name) == DEFAULT_STATUS_NAMES


def test_step_to_version_3_finishes_what_an_earlier_start_left(mysql):
    """The column was added, then the start died: no key, no statuses, the version still 2."""
    space = mysql.space()
    with admin_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {space.db_name}.tasks DROP FOREIGN KEY {_status_key(conn, space.db_name)}"))
        conn.execute(text(f"DELETE FROM {space.db_name}.statuses"))
        conn.execute(text(f"UPDATE {space.db_name}.schema_version SET version = 2"))
    REAL_PROVISIONER.migrate_space(space.db_name)
    with admin_engine.connect() as conn:
        assert _status_key(conn, space.db_name)
    assert _statuses(space.db_name) == DEFAULT_STATUS_NAMES


def _label_key(conn, db_name: str) -> str | None:
    return conn.execute(text(
        "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = :db "
        "AND TABLE_NAME = 'labels' AND COLUMN_NAME = 'project_id' AND REFERENCED_TABLE_NAME = 'projects'"
    ), {"db": db_name}).scalar()


def test_version_3_database_gets_labels_that_can_belong_to_a_project(mysql):
    space = mysql.space()
    with admin_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {space.db_name}.labels DROP FOREIGN KEY {_label_key(conn, space.db_name)}"))
        conn.execute(text(f"ALTER TABLE {space.db_name}.labels DROP COLUMN project_id"))
        conn.execute(text(
            f"INSERT INTO {space.db_name}.labels (id, name, color, created_at, updated_at) "
            "VALUES ('l1', 'urgent', '#dc2626', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(f"UPDATE {space.db_name}.schema_version SET version = 3"))
    for _again in range(2):  # the second time there is nothing left to do
        REAL_PROVISIONER.migrate_space(space.db_name)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            assert _label_key(conn, space.db_name)
            # the label that was there is a label of the space
            assert conn.execute(text(f"SELECT name, project_id FROM {space.db_name}.labels")).all() == [("urgent", None)]


def test_version_4_database_gets_project_descriptions(mysql):
    space = mysql.space()
    with admin_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {space.db_name}.projects DROP COLUMN description"))
        conn.execute(text(
            f"INSERT INTO {space.db_name}.projects (id, name, position, created_at, updated_at) "
            "VALUES ('p1', 'Lab', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(f"UPDATE {space.db_name}.schema_version SET version = 4"))
    for _again in range(2):  # the second time there is nothing left to do
        REAL_PROVISIONER.migrate_space(space.db_name)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            assert conn.execute(text(f"SELECT name, description FROM {space.db_name}.projects")).all() == [("Lab", None)]


def test_version_5_database_loses_the_tables_of_the_timer(mysql):
    space = mysql.space()
    db = space.db_name
    with admin_engine.begin() as conn:
        # as they were, with a row and the reference to a task that kept a task from being deleted
        conn.execute(text(
            f"INSERT INTO {db}.tasks (id, title, someday, created_at, updated_at) "
            "VALUES ('t1', 'timed', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            f"CREATE TABLE {db}.pomodoro_sessions (id VARCHAR(36) PRIMARY KEY, task_id VARCHAR(36) NOT NULL, "
            f"FOREIGN KEY (task_id) REFERENCES {db}.tasks (id))"
        ))
        conn.execute(text(f"INSERT INTO {db}.pomodoro_sessions VALUES ('s1', 't1')"))
        conn.execute(text(f"CREATE TABLE {db}.pomodoro_settings (id VARCHAR(36) PRIMARY KEY, user_id VARCHAR(36))"))
        conn.execute(text(f"UPDATE {db}.schema_version SET version = 5"))
    for _again in range(2):  # the second time there is nothing left to do
        REAL_PROVISIONER.migrate_space(db)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {db}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            tables = set(conn.execute(text(
                "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = :db"
            ), {"db": db}).scalars())
            assert not tables & {"pomodoro_sessions", "pomodoro_settings"}
            assert conn.execute(text(f"SELECT title FROM {db}.tasks")).scalars().all() == ["timed"]


def test_version_6_database_loses_what_nothing_reads_and_gets_the_index_of_orderings(mysql):
    space = mysql.space()
    db = space.db_name
    index = "ix_task_positions_context"

    def indexes(conn, table: str) -> set[str]:
        return set(conn.execute(text(
            "SELECT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table"
        ), {"db": db, "table": table}).scalars())

    with admin_engine.begin() as conn:
        # as it was: the columns (one of them indexed), the table, a place in the ordering by date and priority
        conn.execute(text(
            f"ALTER TABLE {db}.tasks ADD COLUMN triaged TINYINT(1) NULL, ADD COLUMN clickup_id VARCHAR(20) NULL, "
            "ADD COLUMN last_synced_at DATETIME NULL, ADD INDEX ix_tasks_clickup_id (clickup_id)"
        ))
        conn.execute(text(f"CREATE TABLE {db}.priority_configs (id VARCHAR(36) PRIMARY KEY, level INT NOT NULL)"))
        conn.execute(text(f"DROP INDEX {index} ON {db}.task_positions"))
        conn.execute(text(
            f"INSERT INTO {db}.tasks (id, title, someday, triaged, clickup_id, created_at, updated_at) "
            "VALUES ('t1', 'kept', 0, 1, 'abc', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        for position_id, context_type, context_key in (("p1", "project", "inbox"), ("p2", "date_priority", "2026-01-01_P4"), ("p3", "ongoing", "ongoing")):
            conn.execute(text(
                f"INSERT INTO {db}.task_positions (id, task_id, context_type, context_key, position, created_at, updated_at) "
                "VALUES (:id, 't1', :type, :key, 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            ), {"id": position_id, "type": context_type, "key": context_key})
        conn.execute(text(f"UPDATE {db}.schema_version SET version = 6"))

    for again in range(2):
        if again:
            # a start that died before the version was recorded: the step runs again, on what it left
            with admin_engine.begin() as conn:
                conn.execute(text(f"UPDATE {db}.schema_version SET version = 6"))
        REAL_PROVISIONER.migrate_space(db)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {db}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            assert not spaces._column_names(conn, db, "tasks") & {"triaged", "clickup_id", "last_synced_at"}
            assert "ix_tasks_clickup_id" not in indexes(conn, "tasks")
            assert not spaces._column_names(conn, db, "priority_configs")
            assert index in indexes(conn, "task_positions")
            assert conn.execute(text(f"SELECT title FROM {db}.tasks")).scalars().all() == ["kept"]
            kept = conn.execute(text(f"SELECT context_type FROM {db}.task_positions ORDER BY context_type")).scalars().all()
            assert kept == ["ongoing", "project"]


def test_statuses_a_space_removed_do_not_come_back(mysql):
    space = mysql.space()
    with admin_engine.begin() as conn:
        conn.execute(text(f"DELETE FROM {space.db_name}.statuses WHERE name <> 'Review'"))
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _statuses(space.db_name) == ["Review"]
    with admin_engine.begin() as conn:
        conn.execute(text(f"DELETE FROM {space.db_name}.statuses"))
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _statuses(space.db_name) == []


def test_deleting_a_status_in_the_database_leaves_its_tasks_without_one(mysql):
    """The key says so; the API also does it itself."""
    space = mysql.space()
    with admin_engine.begin() as conn:
        status_id = conn.execute(text(f"SELECT id FROM {space.db_name}.statuses WHERE name = 'Blocked'")).scalar()
        conn.execute(text(
            f"INSERT INTO {space.db_name}.tasks (id, title, someday, version, status_id, created_at, updated_at) "
            "VALUES ('t1', 'stuck', 0, 1, :status, '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ), {"status": status_id})
        conn.execute(text(f"DELETE FROM {space.db_name}.statuses WHERE id = :status"), {"status": status_id})
        assert conn.execute(text(f"SELECT status_id FROM {space.db_name}.tasks WHERE id = 't1'")).scalar() is None


def test_version_1_database_with_tasks_is_brought_to_the_current_version(mysql):
    space = mysql.space()
    _as_version_1(space.db_name)
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _schema_state(space.db_name) == MIGRATED
    REAL_PROVISIONER.migrate_space(space.db_name)  # and again: nothing left to do
    assert _schema_state(space.db_name) == MIGRATED


def test_start_that_died_after_the_columns_were_added_finishes_on_the_next(mysql):
    """DDL cannot be rolled back: the columns are there but the version still says 1."""
    space = mysql.space()
    _as_version_1(space.db_name, keep=V2_COLUMNS)
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _schema_state(space.db_name) == MIGRATED


def test_step_adds_only_the_columns_that_are_missing(mysql):
    space = mysql.space()
    _as_version_1(space.db_name, keep={"version", "created_by_id"})
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _schema_state(space.db_name) == MIGRATED


def test_database_without_a_version_but_with_old_tables_is_migrated(mysql):
    """It must not be taken for a database created just now, which would leave its tables old for ever."""
    space = mysql.space()
    _as_version_1(space.db_name, version=None)
    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _schema_state(space.db_name) == MIGRATED


def test_failed_step_keeps_the_old_version_and_is_tried_again(mysql, monkeypatch):
    space = mysql.space()
    _as_version_1(space.db_name)

    def fail(conn, db_name):
        raise RuntimeError("MySQL is away")
    with monkeypatch.context() as patch:
        patch.setitem(spaces.MIGRATIONS, 2, fail)
        with pytest.raises(RuntimeError):
            REAL_PROVISIONER.migrate_space(space.db_name)
    with admin_engine.connect() as conn:
        assert conn.execute(text(f"SELECT version FROM {space.db_name}.schema_version")).scalar() == 1

    REAL_PROVISIONER.migrate_space(space.db_name)
    assert _schema_state(space.db_name) == MIGRATED


def test_version_7_database_loses_the_deadline_of_tasks(mysql):
    space = mysql.space()
    db = space.db_name
    with admin_engine.begin() as conn:
        # as it was: the column, with a day in it
        conn.execute(text(f"ALTER TABLE {db}.tasks ADD COLUMN deadline DATE NULL"))
        conn.execute(text(
            f"INSERT INTO {db}.tasks (id, title, someday, due_date, deadline, created_at, updated_at) "
            "VALUES ('t1', 'kept', 0, '2026-12-10', '2026-12-20', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(f"UPDATE {db}.schema_version SET version = 7"))

    for again in range(2):
        if again:
            # a start that died before the version was recorded: the step runs again, on what it left
            with admin_engine.begin() as conn:
                conn.execute(text(f"UPDATE {db}.schema_version SET version = 7"))
        REAL_PROVISIONER.migrate_space(db)
        with admin_engine.connect() as conn:
            assert conn.execute(text(f"SELECT version FROM {db}.schema_version")).scalar() == spaces.SCHEMA_VERSION
            assert "deadline" not in spaces._column_names(conn, db, "tasks")
            # the task and the day to work on it stay
            assert conn.execute(text(f"SELECT title, due_date FROM {db}.tasks")).all() == [("kept", date(2026, 12, 10))]
