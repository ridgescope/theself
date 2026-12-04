"""What only MySQL can show about changing tasks: row locks, unique keys that make a request wait, real rollbacks.

The handlers are called as functions, each with a session of its own on a
real space database, from several threads where two requests must meet.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DataError

from theself import spaces
from theself.attribution import actor_of, touch
from theself.models import IdempotencyKey, Section, Task
from theself.move_project import move_task
from theself.routers import task_comments, task_common, tasks as api
from theself.schemas import TaskBatchCreate, TaskCreate, TaskUpdate

from test_mysql_spaces import mysql, pytestmark  # noqa: F401
from test_mysql_agents import world  # noqa: F401


@pytest.fixture
def space(world, db):
    alice = world.user()
    org = world.space(alice)
    # Loaded and detached: several threads read these rows, and the session they came from is not for sharing
    for row in (alice, org):
        db.refresh(row)
        db.expunge(row)

    class Space:
        user, row = alice, org

        def session(self, who=None):
            return spaces.space_session(who or alice, org)

        def create(self, **fields) -> str:
            with self.session() as db:
                return api.create_task(TaskCreate(title="T", **fields), idempotency_key=None, db=db, current_user=alice).id

        def task(self, task_id: str) -> dict:
            with self.session() as db:
                task = db.get(Task, task_id)
                return {column.name: getattr(task, column.name) for column in Task.__table__.columns}

    return Space()


def _patch(space, task_id: str, who=None, **fields):
    """A PATCH as a request makes it: its own session, closed (and so rolled back) whatever happens."""
    with space.session(who) as db:
        try:
            return api.update_task(task_id, TaskUpdate(**fields), db=db)
        except HTTPException as error:
            return error


def test_of_many_edits_from_one_version_exactly_one_is_made(space):
    task_id = space.create()
    start = threading.Barrier(6)

    def edit(index: int):
        start.wait()
        return _patch(space, task_id, title=f"edit {index}", expected_version=1)

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(edit, range(6)))

    made = [result for result in results if not isinstance(result, HTTPException)]
    refused = [result for result in results if isinstance(result, HTTPException)]
    assert len(made) == 1 and len(refused) == 5
    assert {error.status_code for error in refused} == {409}
    assert all(error.detail["task"]["version"] == 2 and error.detail["task"]["title"] == made[0].title for error in refused)
    assert (space.task(task_id)["version"], space.task(task_id)["title"]) == (2, made[0].title)


def test_edit_waits_for_the_one_in_progress_and_then_sees_it(space):
    task_id = space.create(description="original")
    first = space.session()
    locked = task_common._lock_task(first, task_id)

    outcome = {}
    waiting = threading.Thread(target=lambda: outcome.update(result=_patch(space, task_id, title="second", expected_version=1)))
    waiting.start()
    waiting.join(timeout=1)
    assert waiting.is_alive(), "the second edit did not wait for the lock on the task"

    locked.description = "changed by the first"
    touch(first, locked)
    first.commit()
    first.close()
    waiting.join(timeout=10)

    assert outcome["result"].status_code == 409
    assert outcome["result"].detail["task"]["description"] == "changed by the first"
    assert space.task(task_id)["title"] == "T"


def test_labels_added_at_once_are_all_kept(space):
    task_id = space.create()
    with space.session() as db:
        from theself.models import Label
        labels = [Label(name=f"l{index}", color="#ff0000") for index in range(5)]
        db.add_all(labels)
        db.commit()
        label_ids = [label.id for label in labels]
    start = threading.Barrier(5)

    def add(label_id: str):
        start.wait()
        return _patch(space, task_id, labels_add=[label_id])

    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(add, label_ids))
    assert not [result for result in results if isinstance(result, HTTPException)]
    with space.session() as db:
        assert sorted(label.id for label in db.get(Task, task_id).labels) == sorted(label_ids)
    assert space.task(task_id)["version"] == 6


def test_identical_requests_at_once_create_one_task(space):
    start = threading.Barrier(5)

    def create(_):
        start.wait()
        with space.session() as db:
            return api.create_task(TaskCreate(title="once"), idempotency_key="same", db=db, current_user=space.user)

    with ThreadPoolExecutor(5) as pool:
        responses = list(pool.map(create, range(5)))

    import json
    bodies = [json.loads(response.body) for response in responses]
    assert len({body["id"] for body in bodies}) == 1 and all(body == bodies[0] for body in bodies)
    assert sorted(response.headers.get("Idempotent-Replayed", "first") for response in responses) == ["first"] + ["true"] * 4
    with space.session() as db:
        assert db.query(Task).count() == 1 and db.query(IdempotencyKey).count() == 1


def test_request_waits_for_the_first_with_its_key_and_gets_its_answer(space):
    first = space.session()
    reserved = IdempotencyKey(actor_id=space.user.id, key="k", operation="tasks.create", request_hash="another body")
    first.add(reserved)
    first.flush()  # the first request holds the key and has not committed

    outcome = {}

    def repeat():
        with space.session() as db:
            try:
                outcome["result"] = api.create_task(TaskCreate(title="x"), idempotency_key="k", db=db, current_user=space.user)
            except HTTPException as error:
                outcome["result"] = error

    waiting = threading.Thread(target=repeat)
    waiting.start()
    waiting.join(timeout=1)
    assert waiting.is_alive(), "the repeat did not wait for the request that holds the key"
    first.rollback()  # the first request fails: its key is free again
    first.close()
    waiting.join(timeout=10)
    assert not isinstance(outcome["result"], HTTPException) and outcome["result"].status_code == 201


def test_batch_that_fails_half_way_leaves_nothing(space):
    with space.session() as db:
        from theself.models import Project
        project = Project(name="P", position=0)
        db.add(project)
        db.commit()
        project_id = project.id

    batch = TaskBatchCreate(project_id=project_id, create_missing_sections=True, tasks=[
        {"title": "a", "section": "New"}, {"title": "b"}, {"title": "c", "label_ids": ["nope"]},
    ])
    with space.session() as db:
        with pytest.raises(HTTPException) as refused:
            api.create_tasks(batch, idempotency_key="batch", db=db, current_user=space.user)
    assert refused.value.status_code == 422 and refused.value.detail["index"] == 2
    with space.session() as db:
        assert (db.query(Task).count(), db.query(Section).count(), db.query(IdempotencyKey).count()) == (0, 0, 0)
        assert db.execute(text("SELECT COUNT(*) FROM task_positions".replace("task_positions", f"{space.row.db_name}.task_positions"))).scalar() == 0


def test_answer_of_a_large_batch_is_kept_whole(space):
    """50 tasks with long descriptions: more than the 64 KB a TEXT column holds."""
    batch = TaskBatchCreate(tasks=[{"title": f"t{index}", "description": "я" * 2000} for index in range(50)])
    with space.session() as db:
        first = api.create_tasks(batch, idempotency_key="big", db=db, current_user=space.user)
    with space.session() as db:
        again = api.create_tasks(batch, idempotency_key="big", db=db, current_user=space.user)
        assert len(db.query(IdempotencyKey).one().response_json.encode()) > 65_535
    assert first.body == again.body and again.headers["Idempotent-Replayed"] == "true"
    with space.session() as db:
        assert db.query(Task).count() == 50


def test_four_byte_characters_at_the_limit_of_a_description(space):
    """The longest description the API takes (test_task_changes.py) is one the column holds."""
    text_ = "😀" * 15_000
    task_id = space.create(description=text_)
    assert space.task(task_id)["description"] == text_
    # and the column would not have taken more than it was given room for
    with space.session() as db, pytest.raises(DataError) as too_long:
        db.execute(text(f"UPDATE {space.row.db_name}.tasks SET description = :d WHERE id = :id"), {"d": "😀" * 16_384, "id": task_id})
    assert too_long.value.orig.args[0] == 1406  # data too long for the column


def test_delete_that_gets_there_first_stops_a_transfer(space, world):
    other = world.space(space.user)
    task_id = space.create()
    deleting = space.session()
    locked = task_common._lock_task(deleting, task_id)

    outcome = {}

    def transfer():
        with space.session() as db:
            try:
                move_task(db.connection(), space.row.db_name, other.db_name, task_id, None, actor=actor_of(db))
                db.commit()
                outcome["result"] = "moved"
            except LookupError:
                outcome["result"] = "not found"

    waiting = threading.Thread(target=transfer)
    waiting.start()
    waiting.join(timeout=1)
    assert waiting.is_alive(), "the transfer did not wait for the delete"
    locked.deleted = True
    touch(deleting, locked)
    deleting.commit()
    deleting.close()
    waiting.join(timeout=10)

    assert outcome == {"result": "not found"}
    assert space.task(task_id)["deleted"] is True
    with spaces.space_session(space.user, other) as db:
        assert db.query(Task).count() == 0


def test_transfer_takes_the_comments_along_raises_the_version_and_says_who(space, world):
    from datetime import timedelta
    from theself.models import TaskComment
    from theself.schemas.comment import CommentCreate
    from theself.timeutil import utcnow
    other = world.space(space.user)
    task_id, stays_id = space.create(), space.create()
    for target, body in ((task_id, "first"), (task_id, "second"), (stays_id, "stays")):
        with space.session() as db:
            task_comments.add_comment(target, CommentCreate(body=body), idempotency_key=None, db=db)

    with space.session() as db:
        # last edited long ago: `updated_since` in the destination must find it all the same
        db.execute(text(f"UPDATE {space.row.db_name}.tasks SET updated_at = :then"), {"then": utcnow() - timedelta(days=30)})
        db.commit()
        move_task(db.connection(), space.row.db_name, other.db_name, task_id, None, actor=actor_of(db))
        db.commit()

    with spaces.space_session(space.user, other) as db:
        moved = db.get(Task, task_id)
        assert (moved.version, moved.updated_by_type, moved.updated_by_id, moved.created_by_id) == (2, "user", space.user.id, space.user.id)
        assert moved.updated_at > utcnow() - timedelta(minutes=1)
        recent = api.TaskFilters(updated_since=utcnow() - timedelta(days=1), **_NO_FILTERS).query(db, space.user).all()
        assert [task.id for task in recent] == [task_id]
        assert [(c.body, c.actor_id) for c in db.query(TaskComment).order_by(TaskComment.created_at)] == [("first", space.user.id), ("second", space.user.id)]
    with space.session() as db:
        assert [c.body for c in db.query(TaskComment)] == ["stays"]


def test_transferred_task_takes_the_status_of_the_same_name_there(space, world):
    """Statuses are a space's own: the id of one means nothing in another space."""
    other = world.space(space.user)
    waiting, blocked = space.create(), space.create()
    with space.session() as db:
        here = dict(db.execute(text(f"SELECT name, id FROM {space.row.db_name}.statuses")).all())
        there = dict(db.execute(text(f"SELECT name, id FROM {other.db_name}.statuses")).all())
        assert here["Waiting"] != there["Waiting"]
        db.execute(text(f"UPDATE {space.row.db_name}.tasks SET status_id = :status WHERE id = :task"), {"status": here["Waiting"], "task": waiting})
        db.execute(text(f"UPDATE {space.row.db_name}.tasks SET status_id = :status WHERE id = :task"), {"status": here["Blocked"], "task": blocked})
        # the destination has no status called Blocked
        db.execute(text(f"DELETE FROM {other.db_name}.statuses WHERE name = 'Blocked'"))
        db.commit()
        move_task(db.connection(), space.row.db_name, other.db_name, waiting, None, actor=actor_of(db))
        move_task(db.connection(), space.row.db_name, other.db_name, blocked, None, actor=actor_of(db))
        db.commit()
    with spaces.space_session(space.user, other) as db:
        assert db.get(Task, waiting).status_id == there["Waiting"] and db.get(Task, waiting).status.name == "Waiting"
        assert db.get(Task, blocked).status_id is None


def test_labels_of_a_project_between_spaces(space, world):
    """A task leaves its project's labels' project behind; a project takes its own labels along."""
    from theself.database import admin_engine
    from theself.models import Label, Project
    from theself.move_project import move_project

    other = world.space(space.user)
    with space.session() as db:
        lab, sales = Project(name="Lab", position=0), Project(name="Sales", position=1)
        db.add_all([lab, sales])
        db.flush()
        bug, gpu, spare = Label(name="bug", color="#111111"), Label(name="gpu", color="#222222", project_id=lab.id), Label(name="spare", color="#333333", project_id=lab.id)
        lead = Label(name="lead", color="#444444", project_id=sales.id)
        db.add_all([bug, gpu, spare, lead])
        db.commit()
        lab_id, sales_id, label_ids = lab.id, sales.id, {"bug": bug.id, "gpu": gpu.id, "lead": lead.id}
    in_lab = space.create(project_id=lab_id, label_ids=[label_ids["bug"], label_ids["gpu"]])
    in_sales = space.create(project_id=sales_id, label_ids=[label_ids["bug"], label_ids["lead"]])
    with spaces.space_session(space.user, other) as db:
        # the destination has a label called bug already
        db.add(Label(name="bug", color="#999999"))
        db.commit()

    # one task, into the Inbox there: the project's label arrives as a label of that space
    with space.session() as db:
        move_task(db.connection(), space.row.db_name, other.db_name, in_sales, None, actor=actor_of(db))
        db.commit()
    # a whole project: its labels stay its own, the one no task carries too
    with admin_engine.begin() as conn:
        move_project(conn, space.row.db_name, other.db_name, lab_id)

    with spaces.space_session(space.user, other) as db:
        there = {label.name: label for label in db.query(Label)}
        assert {name: label.project_id for name, label in there.items()} == {
            "bug": None, "lead": None, "gpu": lab_id, "spare": lab_id,
        }
        assert there["bug"].color == "#999999"
        assert sorted(label.name for label in db.get(Task, in_sales).labels) == ["bug", "lead"]
        assert sorted(label.name for label in db.get(Task, in_lab).labels) == ["bug", "gpu"]
    with space.session() as db:
        # what moved as the project's own is gone here; the rest stays
        assert sorted(label.name for label in db.query(Label)) == ["bug", "lead"]


_NO_FILTERS = dict(
    project_id=None, include_subprojects=False, section_id=None, label_id=None, exclude_label_id=None, status_id=None, priority=None, due_date=None,
    due_date_from=None, due_date_to=None, has_due_date=None, someday=None, overdue=None, completed=None,
    completed_today=None, completed_within_days=None, deleted=False,
)


def test_transfer_takes_the_task_as_it_is_under_the_lock(space, world):
    """An edit that lands just before the transfer is not lost: the task arrives as the edit left it."""
    from datetime import date
    other = world.space(space.user)
    task_id = space.create(due_date=date(2030, 1, 1), priority=2)
    editing = space.session()
    locked = task_common._lock_task(editing, task_id)

    done = {}

    def transfer():
        with space.session() as db:
            move_task(db.connection(), space.row.db_name, other.db_name, task_id, None, actor=actor_of(db))
            db.commit()
            done["moved"] = True

    waiting = threading.Thread(target=transfer)
    waiting.start()
    waiting.join(timeout=1)
    try:
        assert waiting.is_alive(), "the transfer did not wait for the edit"
        locked.due_date, locked.priority = date(2031, 5, 5), 1
        editing.commit()
    finally:
        editing.close()
    waiting.join(timeout=10)

    assert done == {"moved": True}
    with spaces.space_session(space.user, other) as db:
        moved = db.get(Task, task_id)
        assert (moved.due_date, moved.priority) == (date(2031, 5, 5), 1)


def test_edit_that_leaves_a_project_and_the_deletion_of_that_project_do_not_deadlock(space):
    from theself.models import Project
    from theself.routers import projects as projects_api
    for _ in range(8):
        with space.session() as db:
            project = Project(name="P", position=0)
            db.add(project)
            db.commit()
            project_id = project.id
        task_ids = [space.create(project_id=project_id) for _ in range(4)]
        start = threading.Barrier(5)

        with space.session() as db:
            other = Project(name="Other", position=1)
            db.add(other)
            db.commit()
            other_id = other.id

        def to_inbox(task_id: str):
            start.wait()
            # out of the project: half of them to the Inbox, half to another project
            return _patch(space, task_id, project_id="" if task_ids.index(task_id) % 2 else other_id)

        def delete_project():
            start.wait()
            with space.session() as db:
                projects_api.delete_project(project_id, db=db)

        with ThreadPoolExecutor(5) as pool:
            edits = [pool.submit(to_inbox, task_id) for task_id in task_ids]
            deletion = pool.submit(delete_project)
            deletion.result()   # raises on a deadlock (1213)
            results = [edit.result() for edit in edits]
        # each edit either got there first, or found its project (and so the task) gone the usual way
        assert all(not isinstance(result, HTTPException) or result.status_code == 404 for result in results), results


def _comment(space, task_id: str, body: str, key: str | None = None):
    from theself.schemas.comment import CommentCreate
    with space.session() as db:
        try:
            return task_comments.add_comment(task_id, CommentCreate(body=body), idempotency_key=key, db=db)
        except HTTPException as error:
            return error


def test_comment_waits_for_a_transfer_in_progress_and_then_finds_the_task_gone(space, world):
    from theself.models import TaskComment
    other = world.space(space.user)
    task_id = space.create()
    moving = space.session()
    move_task(moving.connection(), space.row.db_name, other.db_name, task_id, None, actor=actor_of(moving))

    outcome = {}
    waiting = threading.Thread(target=lambda: outcome.update(result=_comment(space, task_id, "too late")))
    waiting.start()
    waiting.join(timeout=1)
    assert waiting.is_alive(), "the comment did not wait for the transfer"
    moving.commit()
    moving.close()
    waiting.join(timeout=10)

    assert outcome["result"].status_code == 404
    for where in (space.row, other):
        with spaces.space_session(space.user, where) as db:
            assert db.query(TaskComment).count() == 0


def test_transfer_waits_for_a_comment_in_progress_and_takes_it_along(space, world):
    from theself.models import TaskComment
    other = world.space(space.user)
    task_id = space.create()
    commenting = space.session()
    task_common._add_comment(commenting, task_common._lock_task(commenting, task_id), "just in time")

    done = {}

    def transfer():
        with space.session() as db:
            move_task(db.connection(), space.row.db_name, other.db_name, task_id, None, actor=actor_of(db))
            db.commit()
            done["moved"] = True

    waiting = threading.Thread(target=transfer)
    waiting.start()
    waiting.join(timeout=1)
    assert waiting.is_alive(), "the transfer did not wait for the comment"
    commenting.commit()
    commenting.close()
    waiting.join(timeout=10)

    assert done == {"moved": True}
    with spaces.space_session(space.user, other) as db:
        assert [c.body for c in db.query(TaskComment)] == ["just in time"]
    with space.session() as db:
        assert db.query(TaskComment).count() == 0 and db.query(Task).count() == 0


def test_identical_comments_at_once_are_added_once(space):
    from theself.models import TaskComment
    task_id = space.create()
    start = threading.Barrier(5)

    def add(_):
        start.wait()
        return _comment(space, task_id, "once", key="same")

    with ThreadPoolExecutor(5) as pool:
        responses = list(pool.map(add, range(5)))
    assert {response.status_code for response in responses} == {201}
    with space.session() as db:
        assert db.query(TaskComment).count() == 1


def test_two_requests_cannot_both_take_a_project_name(space):
    from theself.models import Project
    from theself.routers import projects as projects_api
    from theself.schemas import ProjectCreate
    start = threading.Barrier(6)

    def create(_):
        start.wait()
        with space.session() as db:
            try:
                return projects_api.create_project(ProjectCreate(name="Web"), db=db, current_user=space.user)
            except HTTPException as error:
                return error

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(create, range(6)))
    refused = [result for result in results if isinstance(result, HTTPException)]
    assert len(refused) == 5 and {error.status_code for error in refused} == {409}
    with space.session() as db:
        assert db.query(Project).count() == 1


def test_the_same_name_is_fine_in_another_space_and_move_project_refuses_to_bring_a_second(space, world):
    from theself.database import admin_engine
    from theself.models import Project
    from theself.move_project import move_project
    from theself.routers import projects as projects_api
    from theself.schemas import ProjectCreate
    other = world.space(space.user)
    with space.session() as db:
        here = projects_api.create_project(ProjectCreate(name="Web"), db=db, current_user=space.user).id
    with spaces.space_session(space.user, other) as db:
        projects_api.create_project(ProjectCreate(name="web"), db=db, current_user=space.user)

    with admin_engine.connect() as conn, pytest.raises(ValueError, match="already has a project named"):
        move_project(conn, space.row.db_name, other.db_name, here)
    with space.session() as db:
        assert db.query(Project).count() == 1


def test_two_requests_cannot_both_take_a_section_name(space):
    from theself.models import Project, Section
    from theself.routers import sections as sections_api
    from theself.schemas import SectionCreate
    with space.session() as db:
        project = Project(name="P", position=0)
        db.add(project)
        db.commit()
        project_id = project.id
    start = threading.Barrier(6)

    def create(_):
        start.wait()
        with space.session() as db:
            try:
                return sections_api.create_section(SectionCreate(name="Done", project_id=project_id), db=db, current_user=space.user)
            except HTTPException as error:
                return error

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(create, range(6)))
    refused = [result for result in results if isinstance(result, HTTPException)]
    assert len(refused) == 5 and {error.status_code for error in refused} == {409}
    with space.session() as db:
        assert db.query(Section).count() == 1
