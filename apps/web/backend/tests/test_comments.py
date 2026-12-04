"""Comments on tasks: who may write and change them, what they do to the task, where they show up."""
from datetime import timedelta

import pytest

from theself.auth import create_jwt_token
from theself.models import Task, TaskComment, User
from theself.timeutil import utcnow

from conftest import TEST_USER_EMAIL, add_user

API = "/api/v1"


@pytest.fixture
def task(client) -> dict:
    return client.post(f"{API}/tasks", json={"title": "T"}).json()


def comment(client, task_id: str, body: str = "note", **extra) -> dict:
    response = client.post(f"{API}/tasks/{task_id}/comments", json={"body": body, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_comment_is_listed_with_its_author(client, task, user):
    first = comment(client, task["id"], "  first  ")
    second = comment(client, task["id"], "second\nline")

    assert first["body"] == "first" and first["author"] == {"type": "user", "id": user.id, "name": "Test User"}
    assert (first["edited"], first["task_id"], first["task"]["comment_count"]) == (False, task["id"], 1)
    listed = client.get(f"{API}/tasks/{task['id']}/comments").json()
    assert [item["body"] for item in listed] == ["first", "second\nline"]
    assert "task" not in listed[0] and listed[1]["id"] == second["id"]


def test_comment_is_news_about_the_task_but_not_a_change_of_it(client, db, task):
    db.query(Task).update({"updated_at": utcnow() - timedelta(days=3)})
    db.commit()
    since = (utcnow() - timedelta(days=1)).isoformat()
    assert client.get(f"{API}/tasks", params={"updated_since": since}).json() == []

    created = comment(client, task["id"])
    assert created["task"]["version"] == 1
    after = client.get(f"{API}/tasks/{task['id']}").json()
    assert (after["version"], after["comment_count"], after["updated_by"]) == (1, 1, task["updated_by"])
    assert [item["id"] for item in client.get(f"{API}/tasks", params={"updated_since": since}).json()] == [task["id"]]
    # an edit made from the version before the comment is not a conflict
    assert client.patch(f"{API}/tasks/{task['id']}", json={"title": "x", "expected_version": 1}).status_code == 200


def test_comment_count_everywhere_a_task_is_listed(client, task):
    other = client.post(f"{API}/tasks", json={"title": "T other"}).json()
    comment(client, task["id"]), comment(client, task["id"])

    def counts(path: str) -> dict:
        return {item["id"]: item["comment_count"] for item in client.get(f"{API}{path}").json()}

    expected = {task["id"]: 2, other["id"]: 0}
    assert counts("/tasks") == counts("/tasks/summary") == counts("/search?q=T") == counts("/search/summary?q=T") == expected
    assert client.get(f"{API}/tasks/{task['id']}").json()["comment_count"] == 2


@pytest.mark.parametrize("body", ["", "   \n ", "😀" * 15_001])
def test_comment_needs_text_that_fits(client, task, body):
    assert client.post(f"{API}/tasks/{task['id']}/comments", json={"body": body}).status_code == 422
    assert client.post(f"{API}/tasks/{task['id']}/complete", json={"comment": body}).status_code == 422
    assert client.get(f"{API}/tasks/{task['id']}").json()["completed"] is False


def test_only_the_author_changes_and_deletes_a_comment(client, db, task, real_auth):
    """Two people of one space, and two agents of one person that share a name: each owns only what it wrote."""
    add_user("other@example.com", name="Other")

    def session(email: str) -> dict:
        user = db.query(User).filter(User.email == email).one()
        return {"Authorization": f"Bearer {create_jwt_token(user.id, user.email, user.token_version)}"}

    me = session(TEST_USER_EMAIL)
    org = client.post(f"{API}/spaces", json={"name": "Org"}, headers=me).json()["id"]
    client.post(f"{API}/spaces/{org}/members", json={"email": "other@example.com"}, headers=me)
    in_org = lambda headers: {**headers, "X-Space-Id": org}
    agents = [
        {"Authorization": "Bearer " + client.post(f"{API}/auth/agents", json={"name": "Claude", "space_id": org}, headers=me).json()["token"]}
        for _ in range(2)
    ]
    task_id = client.post(f"{API}/tasks", json={"title": "shared"}, headers=in_org(me)).json()["id"]
    url = f"{API}/tasks/{task_id}/comments"

    by = {
        "me": client.post(url, json={"body": "mine"}, headers=in_org(me)).json(),
        "agent": client.post(url, json={"body": "agent's"}, headers=agents[0]).json(),
    }
    assert by["agent"]["author"]["type"] == "agent" and by["agent"]["author"]["name"] == "Claude"

    other = in_org(session("other@example.com"))
    for stranger, target in ((other, "me"), (agents[0], "me"), (in_org(me), "agent"), (agents[1], "agent")):
        own = f"{url}/{by[target]['id']}"
        assert client.patch(own, json={"body": "hijacked"}, headers=stranger).status_code == 403
        assert client.delete(own, headers=stranger).status_code == 403

    edited = client.patch(f"{url}/{by['agent']['id']}", json={"body": "corrected"}, headers=agents[0])
    assert edited.status_code == 200 and edited.json()["body"] == "corrected"
    assert client.delete(f"{url}/{by['me']['id']}", headers=in_org(me)).status_code == 204
    assert [item["body"] for item in client.get(url, headers=other).json()] == ["corrected"]


@pytest.mark.parametrize("change", ["edit", "delete"])
def test_change_of_a_comment_is_news_about_the_task_too(client, db, task, change):
    """Whoever follows the task with `updated_since` must learn that a comment was corrected or removed."""
    created = comment(client, task["id"])
    db.query(Task).update({"updated_at": utcnow() - timedelta(days=3)})
    db.commit()
    since = {"updated_since": (utcnow() - timedelta(days=1)).isoformat()}
    assert client.get(f"{API}/tasks", params=since).json() == []

    own = f"{API}/tasks/{task['id']}/comments/{created['id']}"
    response = client.patch(own, json={"body": "better"}) if change == "edit" else client.delete(own)
    assert response.status_code in (200, 204)
    [listed] = client.get(f"{API}/tasks", params=since).json()
    assert (listed["version"], listed["comment_count"]) == (1, 1 if change == "edit" else 0)


def test_edited_comment_says_so(client, db, task):
    created = comment(client, task["id"])
    db.query(TaskComment).update({"created_at": utcnow() - timedelta(hours=1), "updated_at": utcnow() - timedelta(hours=1)})
    db.commit()
    edited = client.patch(f"{API}/tasks/{task['id']}/comments/{created['id']}", json={"body": "better"}).json()
    assert edited["edited"] is True and edited["body"] == "better"
    assert client.patch(f"{API}/tasks/{task['id']}/comments/nope", json={"body": "x"}).status_code == 404
    other = client.post(f"{API}/tasks", json={"title": "other"}).json()
    assert client.delete(f"{API}/tasks/{other['id']}/comments/{created['id']}").status_code == 404


def test_comment_that_moves_the_task_to_a_section(client):
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    other = client.post(f"{API}/projects", json={"name": "Other"}).json()["id"]
    doing, done, foreign = (
        client.post(f"{API}/sections", json={"name": name, "project_id": where}).json()["id"]
        for name, where in (("Doing", project), ("Done", project), ("Elsewhere", other))
    )
    task = client.post(f"{API}/tasks", json={"title": "T", "section_id": doing}).json()

    moved = comment(client, task["id"], "finished, moving on", set_section_id=done)
    assert (moved["task"]["section_id"], moved["task"]["section_name"], moved["task"]["version"]) == (done, "Done", 2)
    same = comment(client, task["id"], "still here", set_section_id=done)
    assert same["task"]["version"] == 2  # no move: no change of the task

    for wrong in (foreign, "nope"):
        refused = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "x", "set_section_id": wrong})
        assert refused.status_code == 422
        assert {section["name"] for section in refused.json()["detail"]["sections"]} == {"Doing", "Done"}
    # refused as a whole: no comment without its move
    assert len(client.get(f"{API}/tasks/{task['id']}/comments").json()) == 2


def test_completing_with_a_closing_comment(client, task):
    done = client.post(f"{API}/tasks/{task['id']}/complete", json={"comment": "Shipped in v2."}).json()
    assert (done["completed"], done["comment_count"], done["version"]) == (True, 1, 2)
    # once more, with another note: nothing but the comment is added
    again = client.post(f"{API}/tasks/{task['id']}/complete", json={"comment": "And announced."}).json()
    assert (again["completed_at"], again["comment_count"], again["version"]) == (done["completed_at"], 2, 2)
    # as before: no body at all, an empty one, or the header of one without it
    for kwargs in ({}, {"json": {}}, {"headers": {"Content-Type": "application/json"}}):
        assert client.post(f"{API}/tasks/{task['id']}/complete", **kwargs).json()["comment_count"] == 2


def test_repeated_completion_with_a_key_adds_its_note_once(client, task):
    """The answer was lost and the client asks again: the task must not get the closing note twice."""
    other = client.post(f"{API}/tasks", json={"title": "other"}).json()
    url, headers = f"{API}/tasks/{task['id']}/complete", {"Idempotency-Key": "done-1"}
    first = client.post(url, json={"comment": "Shipped."}, headers=headers)
    again = client.post(url, json={"comment": "Shipped."}, headers=headers)
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert again.headers["Idempotent-Replayed"] == "true"
    assert [item["body"] for item in client.get(f"{API}/tasks/{task['id']}/comments").json()] == ["Shipped."]
    # another note for the finished task is another request, with a key of its own
    assert client.post(url, json={"comment": "Announced."}, headers={"Idempotency-Key": "done-2"}).json()["comment_count"] == 2
    # the key stands for that note on that task
    assert client.post(url, json={"comment": "Else."}, headers=headers).status_code == 422
    assert client.post(f"{API}/tasks/{other['id']}/complete", json={"comment": "Shipped."}, headers=headers).status_code == 422
    assert client.get(f"{API}/tasks/{other['id']}").json()["completed"] is False
    # without a comment a key is taken as well, and the bare repeat stays harmless
    plain = client.post(f"{API}/tasks/{other['id']}/complete", headers={"Idempotency-Key": "plain"})
    assert plain.status_code == 200 and plain.json()["completed"] is True


def test_repeated_comment_with_a_key_is_added_once(client, task):
    other = client.post(f"{API}/tasks", json={"title": "other"}).json()
    headers = {"Idempotency-Key": "c1"}
    first = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "once"}, headers=headers)
    again = client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "once"}, headers=headers)
    assert first.json() == again.json() and again.headers["Idempotent-Replayed"] == "true"
    assert len(client.get(f"{API}/tasks/{task['id']}/comments").json()) == 1
    # the key stands for that comment on that task
    assert client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "else"}, headers=headers).status_code == 422
    assert client.post(f"{API}/tasks/{other['id']}/comments", json={"body": "once"}, headers=headers).status_code == 422


def test_deleted_task_keeps_its_comments_and_takes_no_new_ones(client, task):
    before = comment(client, task["id"], "before")
    client.delete(f"{API}/tasks/{task['id']}")
    assert client.post(f"{API}/tasks/{task['id']}/comments", json={"body": "after"}).status_code == 404
    own = f"{API}/tasks/{task['id']}/comments/{before['id']}"
    assert client.patch(own, json={"body": "rewritten"}).status_code == 404
    assert client.delete(own).status_code == 404
    assert [item["body"] for item in client.get(f"{API}/tasks/{task['id']}/comments").json()] == ["before"]
    assert client.get(f"{API}/tasks/nope/comments").status_code == 404
    client.post(f"{API}/tasks/{task['id']}/restore")
    assert client.get(f"{API}/tasks/{task['id']}").json()["comment_count"] == 1


@pytest.mark.parametrize("container", ["projects", "sections"])
def test_comments_survive_the_deletion_of_the_project_or_section(client, container):
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    section = client.post(f"{API}/sections", json={"name": "S", "project_id": project}).json()["id"]
    task = client.post(f"{API}/tasks", json={"title": "T", "section_id": section}).json()
    comment(client, task["id"], "kept")

    assert client.delete(f"{API}/{container}/{project if container == 'projects' else section}").status_code == 204
    assert client.get(f"{API}/tasks/{task['id']}").json()["deleted"] is True
    assert [item["body"] for item in client.get(f"{API}/tasks/{task['id']}/comments").json()] == ["kept"]


def test_search_reads_comments(client, task):
    other = client.post(f"{API}/tasks", json={"title": "other", "description": "the needle is here too"}).json()
    comment(client, task["id"], "nothing to see")
    comment(client, task["id"], "x " * 50 + "found the NEEDLE in the logs " + "y " * 50)
    comment(client, task["id"], "needle again")

    found = client.get(f"{API}/search?q=needle").json()
    assert sorted(item["id"] for item in found) == sorted([task["id"], other["id"]])  # once each
    by_id = {item["id"]: item for item in client.get(f"{API}/search/summary?q=needle").json()}
    # of several matching comments: the earliest
    assert "found the NEEDLE in the logs" in by_id[task["id"]]["snippet"]
    assert by_id[other["id"]]["snippet"] == "the needle is here too"
    assert client.get(f"{API}/search?q=see").json()[0]["id"] == task["id"]
