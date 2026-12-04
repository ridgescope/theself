import pytest
from datetime import date, timedelta


def test_create_task(client):
    """Test basic task creation with just a title."""
    response = client.post("/api/v1/tasks", json={"title": "Test Task"})
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Test Task"
    assert data["completed"] == False
    assert data["deleted"] == False
    assert "id" in data
    assert data["labels"] == []
    assert data["project_name"] is None


def test_create_task_with_details(client):
    """Test task creation with all optional fields including project and labels."""
    # Create a project first
    project_response = client.post("/api/v1/projects", json={"name": "Test Project"})
    project_id = project_response.json()["id"]

    # Create labels
    label1_response = client.post("/api/v1/labels", json={"name": "urgent", "color": "#ff0000"})
    label1_id = label1_response.json()["id"]
    label2_response = client.post("/api/v1/labels", json={"name": "review", "color": "#00ff00"})
    label2_id = label2_response.json()["id"]

    # Create task with all details
    due_date = date.today().isoformat()

    response = client.post("/api/v1/tasks", json={
        "title": "Detailed Task",
        "description": "This is a detailed description",
        "due_date": due_date,
        "priority": 1,
        "project_id": project_id,
        "label_ids": [label1_id, label2_id]
    })

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Detailed Task"
    assert data["description"] == "This is a detailed description"
    assert data["due_date"] == due_date
    assert data["priority"] == 1
    assert data["project_id"] == project_id
    assert data["project_name"] == "Test Project"
    assert len(data["labels"]) == 2
    label_ids = [label["id"] for label in data["labels"]]
    assert label1_id in label_ids
    assert label2_id in label_ids


def test_get_task_not_found(client):
    """Test 404 response for non-existent task."""
    response = client.get("/api/v1/tasks/nonexistent-id")
    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found"


def test_list_tasks_filter_by_label(client):
    """Test filtering tasks by label ID."""
    # Create labels
    label_response = client.post("/api/v1/labels", json={"name": "urgent", "color": "#ff0000"})
    label_id = label_response.json()["id"]

    # Create tasks with and without the label
    client.post("/api/v1/tasks", json={"title": "Task with label", "label_ids": [label_id]})
    client.post("/api/v1/tasks", json={"title": "Task without label"})

    # Filter by label
    response = client.get(f"/api/v1/tasks?label_id={label_id}")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "Task with label"


def test_list_tasks_filter_by_completed(client):
    """Test filtering tasks by completed status."""
    # Create tasks
    client.post("/api/v1/tasks", json={"title": "Incomplete Task"})
    task2_response = client.post("/api/v1/tasks", json={"title": "Complete Task"})
    task2_id = task2_response.json()["id"]

    # Complete one task
    client.post(f"/api/v1/tasks/{task2_id}/complete")

    # Filter for incomplete tasks
    response = client.get("/api/v1/tasks?completed=false")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "Incomplete Task"

    # Filter for completed tasks
    response = client.get("/api/v1/tasks?completed=true")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "Complete Task"


def test_list_tasks_filter_by_due_date(client):
    """Test filtering tasks by due date."""
    today = date.today()
    tomorrow = today + timedelta(days=1)

    # Create tasks with different due dates
    client.post("/api/v1/tasks", json={"title": "Today Task", "due_date": today.isoformat()})
    client.post("/api/v1/tasks", json={"title": "Tomorrow Task", "due_date": tomorrow.isoformat()})
    client.post("/api/v1/tasks", json={"title": "No Date Task"})

    # Filter by exact due date
    response = client.get(f"/api/v1/tasks?due_date={today.isoformat()}")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "Today Task"

    # Filter by has_due_date
    response = client.get("/api/v1/tasks?has_due_date=true")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2

    response = client.get("/api/v1/tasks?has_due_date=false")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "No Date Task"


@pytest.mark.parametrize("zone_name", ["Asia/Yerevan", "America/New_York"])
def test_days_are_the_calendar_days_of_the_users_time_zone(client, db, zone_name):
    """completed_at is UTC; a task completed at 00:30 of the user's day belongs to that day, whatever UTC says."""
    from datetime import datetime, time, timezone
    from zoneinfo import ZoneInfo
    from theself.models import Task
    from theself.timeutil import today as today_in

    assert client.patch("/api/v1/auth/me", json={"timezone": zone_name}).json()["timezone"] == zone_name
    tz = ZoneInfo(zone_name)

    def complete_at_local(title, local_dt):
        task_id = client.post("/api/v1/tasks", json={"title": title}).json()["id"]
        task = db.get(Task, task_id)
        task.completed = True
        task.completed_at = local_dt.astimezone(timezone.utc).replace(tzinfo=None)
        db.commit()
        return task_id

    today = today_in(tz)
    just_after_midnight = complete_at_local("early", datetime.combine(today, time(0, 30), tzinfo=tz))
    late_yesterday = complete_at_local("late", datetime.combine(today - timedelta(days=1), time(23, 30), tzinfo=tz))

    today_ids = {t["id"] for t in client.get("/api/v1/tasks", params={"completed_today": "true"}).json()}
    assert today_ids == {just_after_midnight}

    one_day = {t["id"] for t in client.get("/api/v1/tasks", params={"completed_within_days": 1}).json()}
    assert one_day == {just_after_midnight}
    two_days = {t["id"] for t in client.get("/api/v1/tasks", params={"completed_within_days": 2}).json()}
    assert two_days == {just_after_midnight, late_yesterday}

    # due "today" in that zone is not overdue; due yesterday there is
    due_today = client.post("/api/v1/tasks", json={"title": "due", "due_date": today.isoformat()}).json()["id"]
    due_yesterday = client.post("/api/v1/tasks", json={"title": "late", "due_date": (today - timedelta(days=1)).isoformat()}).json()["id"]
    overdue = {t["id"] for t in client.get("/api/v1/tasks", params={"overdue": "true"}).json()}
    assert due_yesterday in overdue and due_today not in overdue


def test_time_zone_is_chosen_by_the_person_and_must_exist(client, db, user):
    assert client.get("/api/v1/auth/me").json()["timezone"] is None
    assert client.patch("/api/v1/auth/me", json={"timezone": "Mars/Olympus"}).status_code == 422
    assert client.patch("/api/v1/auth/me", json={"timezone": "  Europe/Berlin "}).json()["timezone"] == "Europe/Berlin"
    assert client.get("/api/v1/auth/me").json()["timezone"] == "Europe/Berlin"


def test_without_a_time_zone_the_default_counts(monkeypatch):
    from theself.config import settings
    from theself.timeutil import zone
    monkeypatch.setattr(settings, "default_timezone", "Asia/Tokyo")
    assert str(zone(None)) == "Asia/Tokyo" and str(zone("Europe/Paris")) == "Europe/Paris"
    assert str(zone("Not/AZone")) == "Asia/Tokyo"
    monkeypatch.setattr(settings, "default_timezone", "nonsense")
    assert str(zone(None)) == "UTC"


def test_reorder_sets_dense_positions(client):
    ids = [client.post("/api/v1/tasks", json={"title": f"T{i}"}).json()["id"] for i in range(3)]
    order = [ids[2], ids[0], ids[1]]
    response = client.post("/api/v1/tasks/reorder", params={"context_type": "project", "context_key": "inbox"}, json=order)
    assert response.status_code == 200
    positions = client.get("/api/v1/tasks/positions", params={"context_type": "project", "context_key": "inbox"}).json()
    assert [(p["task_id"], p["position"]) for p in positions] == [(order[0], 0), (order[1], 1), (order[2], 2)]
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": "inbox"}).json()] == order


def test_reorder_rejects_unknown_task(client):
    task_id = client.post("/api/v1/tasks", json={"title": "T"}).json()["id"]
    response = client.post(
        "/api/v1/tasks/reorder",
        params={"context_type": "ongoing", "context_key": "ongoing"},
        json=[task_id, "does-not-exist"],
    )
    assert response.status_code == 404
    assert client.get("/api/v1/tasks/positions", params={"context_type": "ongoing", "context_key": "ongoing"}).json() == []


def test_title_length_is_validated(client):
    assert client.post("/api/v1/tasks", json={"title": "x" * 500}).status_code == 201
    assert client.post("/api/v1/tasks", json={"title": "x" * 501}).status_code == 422
    assert client.post("/api/v1/tasks", json={"title": ""}).status_code == 422
    assert client.post("/api/v1/tasks", json={"title": "ok", "priority": 9}).status_code == 422


def _inbox_order(client):
    return [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": "inbox"}).json()]


def _move(client, task_id, new_position, key="inbox"):
    return client.patch(f"/api/v1/tasks/{task_id}/position", json={
        "context_type": "project", "context_key": key, "new_position": new_position,
    })


def test_move_task_shifts_neighbours(client):
    a, b, c, d = [client.post("/api/v1/tasks", json={"title": t}).json()["id"] for t in "abcd"]
    assert _inbox_order(client) == [a, b, c, d]

    assert _move(client, a, 2).status_code == 200
    assert _inbox_order(client) == [b, c, a, d]
    assert _move(client, d, 0).status_code == 200
    assert _inbox_order(client) == [d, b, c, a]
    assert _move(client, b, 99).status_code == 200  # past the end: clamp
    assert _inbox_order(client) == [d, c, a, b]

    positions = client.get("/api/v1/tasks/positions", params={"context_type": "project", "context_key": "inbox"}).json()
    assert [p["position"] for p in positions] == [0, 1, 2, 3]


def test_move_task_index_ignores_hidden_tasks(client):
    """new_position indexes the list the user sees; completed tasks do not occupy slots."""
    a, done, b, c = [client.post("/api/v1/tasks", json={"title": t}).json()["id"] for t in ("a", "done", "b", "c")]
    client.post(f"/api/v1/tasks/{done}/complete")

    assert _move(client, c, 1).status_code == 200
    visible = [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": "inbox", "completed": "false"}).json()]
    assert visible == [a, c, b]


def test_move_task_into_context_without_position_row(client):
    a, b = [client.post("/api/v1/tasks", json={"title": t}).json()["id"] for t in "ab"]
    for task_id, pos in ((a, 0), (b, 0)):
        assert client.patch(f"/api/v1/tasks/{task_id}/position", json={
            "context_type": "ongoing", "context_key": "ongoing", "new_position": pos,
        }).status_code == 200
    positions = client.get("/api/v1/tasks/positions", params={"context_type": "ongoing", "context_key": "ongoing"}).json()
    assert [(p["task_id"], p["position"]) for p in positions] == [(b, 0), (a, 1)]


def test_a_task_has_one_position_per_context(client, db):
    """Moving a task between projects and back, or changing its date back and forth, never duplicates rows."""
    from sqlalchemy import func
    from theself.models import TaskPosition

    project = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    task = client.post("/api/v1/tasks", json={"title": "t", "due_date": "2026-03-01"}).json()["id"]
    for patch in ({"project_id": project}, {"project_id": ""}, {"project_id": project},
                  {"due_date": "2026-03-02"}, {"due_date": "2026-03-01"}, {"priority": 1}, {"priority": None}):
        assert client.patch(f"/api/v1/tasks/{task}", json=patch).status_code == 200

    duplicates = db.query(TaskPosition.context_type, TaskPosition.context_key).filter(
        TaskPosition.task_id == task
    ).group_by(TaskPosition.context_type, TaskPosition.context_key).having(func.count() > 1).all()
    assert duplicates == []
    assert db.query(TaskPosition).filter(TaskPosition.task_id == task).count() == 1


# --- someday ----------------------------------------------------------------

def _ids(client, **params):
    return {t["id"] for t in client.get("/api/v1/tasks", params=params).json()}


def test_someday_is_scheduled_but_never_overdue_or_dated(client):
    someday = client.post("/api/v1/tasks", json={"title": "learn piano", "someday": True}).json()
    unscheduled = client.post("/api/v1/tasks", json={"title": "no date"}).json()["id"]
    past = client.post("/api/v1/tasks", json={"title": "late", "due_date": (date.today() - timedelta(days=30)).isoformat()}).json()["id"]
    assert someday["someday"] is True and someday["due_date"] is None

    assert _ids(client, someday="true") == {someday["id"]}
    assert _ids(client, has_due_date="false") == {unscheduled}       # "No date" excludes someday
    assert _ids(client, has_due_date="true") == {past}
    assert _ids(client, overdue="true") == {past}                     # someday is never overdue
    assert client.get(f"/api/v1/tasks/{unscheduled}").json()["someday"] is False


def test_someday_and_due_date_exclude_each_other(client):
    assert client.post("/api/v1/tasks", json={"title": "x", "someday": True, "due_date": "2026-03-01"}).status_code == 422

    task = client.post("/api/v1/tasks", json={"title": "x", "due_date": "2026-03-01"}).json()["id"]
    assert client.patch(f"/api/v1/tasks/{task}", json={"someday": True, "due_date": "2026-03-02"}).status_code == 422

    moved = client.patch(f"/api/v1/tasks/{task}", json={"someday": True}).json()
    assert (moved["someday"], moved["due_date"]) == (True, None)

    dated = client.patch(f"/api/v1/tasks/{task}", json={"due_date": "2026-04-01"}).json()
    assert (dated["someday"], dated["due_date"]) == (False, "2026-04-01")

    # clients that send both fields when scheduling for someday
    both = client.patch(f"/api/v1/tasks/{task}", json={"someday": True, "due_date": None}).json()
    assert (both["someday"], both["due_date"]) == (True, None)

    cleared = client.patch(f"/api/v1/tasks/{task}", json={"someday": False, "due_date": None}).json()
    assert (cleared["someday"], cleared["due_date"]) == (False, None)
    assert _ids(client, has_due_date="false") == {task}

    # unrelated updates leave the schedule alone
    client.patch(f"/api/v1/tasks/{task}", json={"someday": True})
    assert client.patch(f"/api/v1/tasks/{task}", json={"title": "renamed"}).json()["someday"] is True

    # a client that only knows due_date clears someday by clearing the date
    assert client.patch(f"/api/v1/tasks/{task}", json={"due_date": None}).json()["someday"] is False


def test_someday_column_is_added_to_an_old_database():
    from sqlalchemy import create_engine, inspect, text
    from theself.migrate_task_someday import migrate

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE tasks (id VARCHAR(36) PRIMARY KEY, title VARCHAR(500))"))
        conn.execute(text("INSERT INTO tasks (id, title) VALUES ('1', 'old task')"))

    assert migrate(engine) is True
    assert migrate(engine) is False
    with engine.connect() as conn:
        assert "someday" in {c["name"] for c in inspect(conn).get_columns("tasks")}
        assert conn.execute(text("SELECT someday FROM tasks")).scalar() in (0, False)
