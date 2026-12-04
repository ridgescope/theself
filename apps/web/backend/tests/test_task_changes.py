"""Changes of a task: its version, who made them, edits that must not overwrite each other, deleted tasks."""
import pytest

from theself.auth import create_jwt_token
from theself.models import User

from conftest import TEST_USER_EMAIL

API = "/api/v1"


def make(client, **fields) -> dict:
    response = client.post(f"{API}/tasks", json={"title": "T", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def get(client, task_id: str) -> dict:
    return client.get(f"{API}/tasks/{task_id}").json()


@pytest.fixture
def board(client) -> dict:
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    return {
        "project": project,
        "other": client.post(f"{API}/projects", json={"name": "Other"}).json()["id"],
        "section": client.post(f"{API}/sections", json={"name": "Doing", "project_id": project}).json()["id"],
        "red": client.post(f"{API}/labels", json={"name": "red", "color": "#ff0000"}).json()["id"],
        "blue": client.post(f"{API}/labels", json={"name": "blue", "color": "#0000ff"}).json()["id"],
    }


# --- version and attribution ---------------------------------------------------

def test_new_task_is_version_1_made_by_its_creator(client, user):
    task = make(client)
    me = {"type": "user", "id": user.id, "name": "Test User"}
    assert task["version"] == 1 and task["created_by"] == me and task["updated_by"] == me


def test_what_raises_the_version(client, board):
    task = make(client, project_id=board["project"])
    version = 1

    def after(response) -> int:
        nonlocal version
        assert response.status_code in (200, 204), response.text
        now = get(client, task["id"])["version"]
        raised, version = now - version, now
        return raised

    url = f"{API}/tasks/{task['id']}"
    assert after(client.patch(url, json={"title": "renamed"})) == 1
    assert after(client.patch(url, json={"label_ids": [board["red"]]})) == 1
    assert after(client.patch(url, json={"section_id": board["section"]})) == 1
    assert after(client.post(f"{url}/move", json={"project_id": board["other"], "section_id": None, "index": 0})) == 1
    assert after(client.post(f"{url}/complete")) == 1
    assert after(client.post(f"{url}/uncomplete")) == 1
    assert after(client.delete(url)) == 1
    assert after(client.post(f"{url}/restore")) == 1

    # nothing changes: nothing is raised
    assert after(client.patch(url, json={})) == 0
    assert after(client.patch(url, json={"expected_version": version})) == 0
    assert after(client.post(f"{url}/uncomplete")) == 0
    assert after(client.post(f"{url}/restore")) == 0
    # a place in a list is not a change of the task
    assert after(client.patch(f"{url}/position", json={"context_type": "project", "context_key": board["other"], "new_position": 0})) == 0
    assert after(client.post(f"{API}/tasks/reorder?context_type=project&context_key={board['other']}", json=[task["id"]])) == 0
    # nor is the removal of a label it carried
    assert after(client.delete(f"{API}/labels/{board['red']}")) == 0
    assert get(client, task["id"])["labels"] == []


def test_completing_twice_keeps_the_first_moment(client):
    task = make(client)
    assert (task["completed"], task["completed_at"]) == (False, None)
    first = client.post(f"{API}/tasks/{task['id']}/complete").json()
    assert first["completed"] is True and first["completed_at"] is not None
    again = client.post(f"{API}/tasks/{task['id']}/complete").json()
    assert again["completed_at"] == first["completed_at"] and again["version"] == first["version"] == 2

    reopened = client.post(f"{API}/tasks/{task['id']}/uncomplete").json()
    assert (reopened["completed"], reopened["completed_at"], reopened["version"]) == (False, None, 3)


def test_cascades_raise_the_version_and_say_who(client, board, user):
    in_section = make(client, section_id=board["section"])
    detached = make(client, section_id=board["section"])
    in_project = make(client, project_id=board["other"])

    other_section = client.post(f"{API}/sections", json={"name": "Later", "project_id": board["project"]}).json()["id"]
    client.patch(f"{API}/tasks/{detached['id']}", json={"section_id": other_section})
    assert client.delete(f"{API}/sections/{other_section}?tasks=detach").status_code == 204
    assert client.delete(f"{API}/sections/{board['section']}").status_code == 204
    assert client.delete(f"{API}/projects/{board['other']}").status_code == 204

    kept = get(client, detached["id"])
    assert (kept["deleted"], kept["section_id"], kept["project_id"], kept["version"]) == (False, None, board["project"], 3)
    for task in (in_section, in_project):
        gone = get(client, task["id"])
        assert gone["deleted"] and gone["version"] == 2 and gone["updated_by"]["id"] == user.id


def test_agent_changes_are_attributed_to_the_agent(client, db, real_auth):
    user = db.query(User).filter(User.email == TEST_USER_EMAIL).one()
    me = {"Authorization": f"Bearer {create_jwt_token(user.id, user.email, user.token_version)}"}
    org = client.post(f"{API}/spaces", json={"name": "Org"}, headers=me).json()["id"]
    grant = client.post(f"{API}/auth/agents", json={"name": "Claude Code", "space_id": org}, headers=me).json()
    agent = {"Authorization": f"Bearer {grant['token']}"}

    task = client.post(f"{API}/tasks", json={"title": "by agent"}, headers=agent).json()
    by_agent = {"type": "agent", "id": grant["id"], "name": "Claude Code"}
    assert task["created_by"] == by_agent and task["updated_by"] == by_agent

    in_org = {**me, "X-Space-Id": org}
    edited = client.patch(f"{API}/tasks/{task['id']}", json={"title": "by person"}, headers=in_org).json()
    assert edited["created_by"] == by_agent
    assert edited["updated_by"] == {"type": "user", "id": user.id, "name": "Test User"}

    # The card in the browser holds a draft made from version 2 while the agent rewrites the description
    url = f"{API}/tasks/{task['id']}"
    assert client.patch(url, json={"description": "by the agent", "expected_version": 2}, headers=agent).json()["updated_by"] == by_agent
    stale = client.patch(url, json={"title": "mine", "description": "draft", "expected_version": 2}, headers=in_org)
    assert stale.status_code == 409 and "by Claude Code" in stale.json()["detail"]["message"]
    assert stale.json()["detail"]["task"]["description"] == "by the agent"
    # sending only what changed, from the version it now knows: both edits live
    merged = client.patch(url, json={"title": "mine", "expected_version": 3}, headers=in_org).json()
    assert (merged["title"], merged["description"], merged["version"]) == ("mine", "by the agent", 4)


# --- expected_version ----------------------------------------------------------

def test_edit_from_a_stale_version_is_refused_with_the_task_as_it_is(client, user):
    task = make(client, description="first")
    client.patch(f"{API}/tasks/{task['id']}", json={"description": "second"})

    response = client.patch(f"{API}/tasks/{task['id']}", json={"title": "mine", "expected_version": 1})
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Test User" in detail["message"]
    assert (detail["task"]["version"], detail["task"]["description"], detail["task"]["title"]) == (2, "second", "T")
    assert get(client, task["id"])["title"] == "T"

    retried = client.patch(f"{API}/tasks/{task['id']}", json={"title": "mine", "expected_version": 2})
    assert retried.status_code == 200 and retried.json()["version"] == 3 and retried.json()["description"] == "second"


# --- labels --------------------------------------------------------------------

def test_labels_as_a_change_of_the_set(client, board):
    task = make(client, label_ids=[board["red"]])
    url = f"{API}/tasks/{task['id']}"

    names = lambda response: sorted(label["name"] for label in response.json()["labels"])
    assert names(client.patch(url, json={"labels_add": [board["blue"]]})) == ["blue", "red"]
    assert names(client.patch(url, json={"labels_add": [board["blue"]]})) == ["blue", "red"]  # already there
    assert names(client.patch(url, json={"labels_remove": [board["red"], "not-a-label"]})) == ["blue"]
    assert names(client.patch(url, json={"labels_add": [board["red"]], "labels_remove": [board["blue"]]})) == ["red"]
    # the whole set at once
    assert names(client.patch(url, json={"label_ids": [board["blue"], board["red"]]})) == ["blue", "red"]
    assert names(client.patch(url, json={"label_ids": [board["blue"]]})) == ["blue"]
    assert names(client.patch(url, json={"label_ids": []})) == []

    both = client.patch(url, json={"label_ids": [board["red"]], "labels_add": [board["blue"]]})
    assert both.status_code == 422


@pytest.mark.parametrize("body", [{"label_ids": ["red", "nope"]}, {"labels_add": ["nope"]}])
def test_unknown_labels_are_refused_and_named(client, board, body):
    task = make(client, label_ids=[board["red"]])
    body = {key: [board.get(value, value) for value in values] for key, values in body.items()}
    response = client.patch(f"{API}/tasks/{task['id']}", json=body)
    assert response.status_code == 422 and response.json()["detail"]["label_ids"] == ["nope"]
    assert [label["name"] for label in get(client, task["id"])["labels"]] == ["red"]

    created = client.post(f"{API}/tasks", json={"title": "x", "label_ids": ["nope"]})
    assert created.status_code == 422 and created.json()["detail"]["label_ids"] == ["nope"]


def test_unknown_project_and_section_are_refused(client, board):
    task = make(client)
    assert client.post(f"{API}/tasks", json={"title": "x", "project_id": "nope"}).status_code == 404
    assert client.post(f"{API}/tasks", json={"title": "x", "section_id": "nope"}).status_code == 404
    assert client.patch(f"{API}/tasks/{task['id']}", json={"project_id": "nope"}).status_code == 404
    assert client.patch(f"{API}/tasks/{task['id']}", json={"section_id": "nope"}).status_code == 404
    assert client.post(f"{API}/tasks/{task['id']}/move", json={"project_id": "nope", "index": 0}).status_code == 404
    assert get(client, task["id"])["version"] == 1


# --- deleted tasks -------------------------------------------------------------

def test_deleted_task_can_be_seen_and_restored_and_nothing_else(client, board):
    task = make(client, project_id=board["project"])
    url = f"{API}/tasks/{task['id']}"
    organization = client.post(f"{API}/spaces", json={"name": "Org"}).json()["id"]
    assert client.delete(url).status_code == 204

    assert get(client, task["id"])["deleted"] is True
    for method, path, body in (
        ("PATCH", "", {"title": "x"}),
        ("POST", "/complete", None),
        ("POST", "/uncomplete", None),
        ("POST", "/move", {"project_id": board["other"], "index": 0}),
        ("POST", "/transfer", {"space_id": organization}),
        ("PATCH", "/position", {"context_type": "project", "context_key": board["project"], "new_position": 0}),
    ):
        response = client.request(method, url + path, json=body)
        # refused for the task, not for anything else in the request (the space of the transfer exists)
        assert response.status_code == 404 and response.json()["detail"] == "Task not found", path
    assert client.delete(url).status_code == 204  # deleting again: no error, no change
    assert get(client, task["id"])["version"] == 2

    restored = client.post(f"{url}/restore")
    assert restored.status_code == 200
    assert (restored.json()["deleted"], restored.json()["project_id"]) == (False, board["project"])
    listed = client.get(f"{API}/tasks?project_id={board['project']}").json()
    assert [item["id"] for item in listed] == [task["id"]]
    assert client.post(f"{API}/tasks/nope/restore").status_code == 404


def test_task_deleted_with_its_project_comes_back_in_the_inbox(client, board):
    task = make(client, project_id=board["other"], due_date="2030-01-01")
    client.delete(f"{API}/projects/{board['other']}")
    restored = client.post(f"{API}/tasks/{task['id']}/restore").json()
    assert (restored["deleted"], restored["project_id"], restored["section_id"]) == (False, None, None)
    assert [item["id"] for item in client.get(f"{API}/tasks?project_id=inbox").json()] == [task["id"]]
    positions = client.get(f"{API}/tasks/positions?context_type=project&context_key=inbox").json()
    assert [row["task_id"] for row in positions] == [task["id"]]


def test_task_deleted_with_its_section_comes_back_in_the_project(client, board):
    task = make(client, section_id=board["section"])
    client.delete(f"{API}/sections/{board['section']}")
    restored = client.post(f"{API}/tasks/{task['id']}/restore").json()
    assert (restored["project_id"], restored["section_id"]) == (board["project"], None)


# --- small things --------------------------------------------------------------

@pytest.mark.parametrize("text, fits", [
    ("a" * 60_000, True),
    ("a" * 60_001, False),
    ("я" * 30_000, True),      # two bytes each
    ("я" * 30_001, False),
    ("😀" * 15_000, True),     # four bytes each: 15,000 characters are the limit, not 60,000
    ("😀" * 15_001, False),
])
def test_description_is_limited_in_bytes(client, text, fits):
    created = client.post(f"{API}/tasks", json={"title": "x", "description": text})
    assert created.status_code == (201 if fits else 422)
    task = make(client)
    updated = client.patch(f"{API}/tasks/{task['id']}", json={"description": text})
    assert updated.status_code == (200 if fits else 422)
    if fits:
        assert get(client, task["id"])["description"] == text


def test_pages_of_the_web_apps_may_read_the_count_and_the_replay_mark(client):
    response = client.get(f"{API}/tasks/summary", headers={"Origin": "http://localhost:20000"})
    exposed = response.headers["access-control-expose-headers"]
    assert "X-Total-Count" in exposed and "Idempotent-Replayed" in exposed
