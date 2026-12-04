"""Statuses: the list a space keeps, and the status of a task."""
import pytest

from theself.models import Status, Task

API = "/api/v1"


@pytest.fixture
def statuses(client) -> dict[str, str]:
    """A space with three statuses (the tests' database is not seeded): name -> id."""
    made = {}
    for name, color in (("In progress", "#2563eb"), ("Waiting", "#d97706"), ("Blocked", "#dc2626")):
        response = client.post(f"{API}/statuses", json={"name": name, "color": color})
        assert response.status_code == 201, response.text
        made[name] = response.json()["id"]
    return made


def make(client, **fields) -> dict:
    response = client.post(f"{API}/tasks", json={"title": "T", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def names(client) -> list[str]:
    return [status["name"] for status in client.get(f"{API}/statuses").json()]


# --- the list of a space ------------------------------------------------------

def test_statuses_are_listed_in_their_order_and_reordered(client, statuses):
    assert names(client) == ["In progress", "Waiting", "Blocked"]
    listed = client.get(f"{API}/statuses").json()
    assert [status["position"] for status in listed] == [0, 1, 2] and listed[0]["color"] == "#2563eb"

    order = [statuses["Blocked"], statuses["In progress"], statuses["Waiting"]]
    assert [status["name"] for status in client.post(f"{API}/statuses/reorder", json={"status_ids": order}).json()] == [
        "Blocked", "In progress", "Waiting",
    ]
    assert names(client) == ["Blocked", "In progress", "Waiting"]
    # every status, once
    for wrong in (order[:2], order + ["nope"], [order[0]] * 3):
        assert client.post(f"{API}/statuses/reorder", json={"status_ids": wrong}).status_code == 422
    # a new one goes to the end
    client.post(f"{API}/statuses", json={"name": "Review", "color": "#0D9488"})
    assert names(client)[-1] == "Review" and client.get(f"{API}/statuses").json()[-1]["color"] == "#0d9488"


def test_a_space_has_one_status_of_a_name(client, statuses):
    assert client.post(f"{API}/statuses", json={"name": " waiting ", "color": "#000000"}).status_code == 409
    assert client.patch(f"{API}/statuses/{statuses['Blocked']}", json={"name": "WAITING"}).status_code == 409
    # its own name, in another case, is a rename
    renamed = client.patch(f"{API}/statuses/{statuses['Blocked']}", json={"name": "blocked", "color": "#111111"})
    assert (renamed.status_code, renamed.json()["name"], renamed.json()["color"]) == (200, "blocked", "#111111")


@pytest.mark.parametrize("body", [{"name": "", "color": "#000000"}, {"name": "x", "color": "red"}, {"name": "x"}, {"name": "x" * 101, "color": "#000000"}])
def test_status_needs_a_name_and_a_colour(client, body):
    assert client.post(f"{API}/statuses", json=body).status_code == 422


def test_number_of_statuses_is_limited(client):
    for number in range(20):
        assert client.post(f"{API}/statuses", json={"name": f"s{number}", "color": "#000000"}).status_code == 201
    assert client.post(f"{API}/statuses", json={"name": "one more", "color": "#000000"}).status_code == 422


def test_unknown_status_is_404(client):
    assert client.patch(f"{API}/statuses/nope", json={"name": "x"}).status_code == 404
    assert client.delete(f"{API}/statuses/nope").status_code == 404


# --- the status of a task -----------------------------------------------------

def test_task_gets_a_status_and_loses_it(client, statuses):
    task = make(client)
    assert task["status"] is None

    given = client.patch(f"{API}/tasks/{task['id']}", json={"status_id": statuses["Waiting"]}).json()
    assert given["status"] == {"id": statuses["Waiting"], "name": "Waiting", "color": "#d97706"}
    assert given["version"] == 2
    # in lists too
    [listed] = client.get(f"{API}/tasks/summary").json()
    assert listed["status"]["name"] == "Waiting"
    # another field leaves it alone; null takes it away
    assert client.patch(f"{API}/tasks/{task['id']}", json={"priority": 1}).json()["status"]["name"] == "Waiting"
    assert client.patch(f"{API}/tasks/{task['id']}", json={"status_id": None}).json()["status"] is None

    born = make(client, title="born with one", status_id=statuses["Blocked"])
    assert born["status"]["name"] == "Blocked"
    assert [status["task_count"] for status in client.get(f"{API}/statuses").json()] == [0, 0, 1]


def test_status_that_is_not_of_the_space_is_refused_with_the_ones_there_are(client, statuses):
    task = make(client)
    refused = client.patch(f"{API}/tasks/{task['id']}", json={"status_id": "nope"})
    assert refused.status_code == 422
    assert [status["name"] for status in refused.json()["detail"]["statuses"]] == ["In progress", "Waiting", "Blocked"]
    assert client.post(f"{API}/tasks", json={"title": "T", "status_id": "nope"}).status_code == 422
    assert client.get(f"{API}/tasks/{task['id']}").json()["version"] == 1


def test_completing_a_task_takes_its_status_away(client, statuses):
    task = make(client, status_id=statuses["In progress"])
    done = client.post(f"{API}/tasks/{task['id']}/complete").json()
    assert done["completed"] and done["status"] is None
    # a finished task has no state to be in, and reopening does not bring the old one back
    assert client.patch(f"{API}/tasks/{task['id']}", json={"status_id": statuses["Waiting"]}).json()["status"] is None
    assert client.post(f"{API}/tasks/{task['id']}/uncomplete").json()["status"] is None


def test_comment_can_set_the_status_in_the_same_step(client, statuses):
    task = make(client)
    created = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "ready for a look", "set_status_id": statuses["Waiting"]})
    assert created.status_code == 201, created.text
    assert created.json()["task"]["status"]["name"] == "Waiting" and created.json()["task"]["version"] == 2
    # the same status again is no change of the task
    again = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "still", "set_status_id": statuses["Waiting"]})
    assert again.json()["task"]["version"] == 2
    # moved and given a status by one comment: one change of the task, one version
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    section = client.post(f"{API}/sections", json={"name": "Doing", "project_id": project}).json()["id"]
    placed = make(client, project_id=project)
    both = client.post(f"{API}/tasks/{placed['id']}/comments", json={
        "body": "on it", "set_section_id": section, "set_status_id": statuses["In progress"],
    }).json()["task"]
    assert (both["section_name"], both["status"]["name"], both["version"]) == ("Doing", "In progress", 2)
    refused = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "x", "set_status_id": "nope"})
    assert refused.status_code == 422
    assert len(client.get(f"{API}/tasks/{task['id']}/comments").json()) == 2


def test_several_tasks_get_a_status_at_once(client, statuses):
    ids = [make(client, title=title)["id"] for title in "abc"]
    changed = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids, "status_id": statuses["Blocked"]}).json()
    assert {task["status"]["name"] for task in changed} == {"Blocked"}
    cleared = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[:2], "status_id": None}).json()
    assert [task["status"] for task in cleared] == [None, None]
    refused = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids, "status_id": "nope"})
    assert refused.status_code == 422 and refused.json()["detail"]["index"] == 0


def test_tasks_are_filtered_by_status(client, statuses):
    make(client, title="plain")
    make(client, title="working", status_id=statuses["In progress"])
    make(client, title="stuck", status_id=statuses["Blocked"])

    def titles(query: str) -> list[str]:
        return sorted(task["title"] for task in client.get(f"{API}/tasks/summary?{query}").json())

    assert titles(f"status_id={statuses['Blocked']}") == ["stuck"]
    assert titles("status_id=any") == ["stuck", "working"]
    assert titles("status_id=none") == ["plain"]
    assert sorted(task["title"] for task in client.get(f"{API}/tasks?status_id=any").json()) == ["stuck", "working"]


def test_deleting_a_status_leaves_its_tasks_as_they_were_but_without_it(client, db, statuses):
    task = make(client, status_id=statuses["Blocked"])
    before = client.get(f"{API}/tasks/{task['id']}").json()
    assert client.delete(f"{API}/statuses/{statuses['Blocked']}").status_code == 204
    after = client.get(f"{API}/tasks/{task['id']}").json()
    assert after["status"] is None
    # not an edit of the task: its version and its time of change stay
    assert (after["version"], after["updated_at"]) == (before["version"], before["updated_at"])
    assert names(client) == ["In progress", "Waiting"]
    assert db.query(Status).count() == 2 and db.query(Task).one().status_id is None
