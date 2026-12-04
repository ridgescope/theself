import pytest


def test_get_project_not_found(client):
    response = client.get("/api/v1/projects/nonexistent")
    assert response.status_code == 404


def test_new_projects_get_increasing_positions(client):
    positions = [client.post("/api/v1/projects", json={"name": f"P{i}"}).json()["position"] for i in range(3)]
    assert positions == [0, 1, 2]


def test_project_task_count_ignores_closed_tasks(client):
    project_id = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    client.post("/api/v1/tasks", json={"title": "open", "project_id": project_id})
    done_id = client.post("/api/v1/tasks", json={"title": "done", "project_id": project_id}).json()["id"]
    gone_id = client.post("/api/v1/tasks", json={"title": "gone", "project_id": project_id}).json()["id"]
    client.post(f"/api/v1/tasks/{done_id}/complete")
    client.delete(f"/api/v1/tasks/{gone_id}")

    assert client.get(f"/api/v1/projects/{project_id}").json()["task_count"] == 1
    assert client.get("/api/v1/projects").json()[0]["task_count"] == 1


def test_delete_project_deletes_its_tasks(client):
    inbox_task = client.post("/api/v1/tasks", json={"title": "already in inbox"}).json()["id"]
    project_id = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    other_id = client.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    first = client.post("/api/v1/tasks", json={"title": "first", "project_id": project_id}).json()["id"]
    done = client.post("/api/v1/tasks", json={"title": "done", "project_id": project_id}).json()["id"]
    client.post(f"/api/v1/tasks/{done}/complete")
    kept = client.post("/api/v1/tasks", json={"title": "kept", "project_id": other_id}).json()["id"]

    assert client.delete(f"/api/v1/projects/{project_id}").status_code == 204
    assert client.get(f"/api/v1/projects/{project_id}").status_code == 404

    # Nothing lands in the inbox, and other projects are untouched
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": "inbox"}).json()] == [inbox_task]
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": other_id}).json()] == [kept]
    assert {t["id"] for t in client.get("/api/v1/tasks").json()} == {inbox_task, kept}
    assert client.get("/api/v1/search", params={"q": "first"}).json() == []
    # The tasks are soft-deleted, open and completed alike
    assert {t["id"] for t in client.get("/api/v1/tasks", params={"deleted": "true"}).json()} == {first, done}
    old_context = client.get("/api/v1/tasks/positions", params={"context_type": "project", "context_key": project_id}).json()
    assert old_context == []


def _create(client, name, parent_id=None):
    body = {"name": name} if parent_id is None else {"name": name, "parent_id": parent_id}
    response = client.post("/api/v1/projects", json=body)
    assert response.status_code == 201
    return response.json()["id"]


def _tree(client):
    """[(name, parent name or None)] in the order the API lists projects."""
    projects = client.get("/api/v1/projects").json()
    names = {p["id"]: p["name"] for p in projects}
    return [(p["name"], names.get(p["parent_id"])) for p in projects]


def test_create_subproject(client):
    parent = _create(client, "Parent")
    response = client.post("/api/v1/projects", json={"name": "Child", "parent_id": parent})
    assert response.status_code == 201
    assert response.json()["parent_id"] == parent
    assert response.json()["position"] == 0
    assert client.get(f"/api/v1/projects/{parent}").json()["parent_id"] is None


def test_subproject_of_subproject_is_rejected(client):
    parent = _create(client, "Parent")
    child = _create(client, "Child", parent)
    response = client.post("/api/v1/projects", json={"name": "Grandchild", "parent_id": child})
    assert response.status_code == 422


def test_create_subproject_of_unknown_parent(client):
    assert client.post("/api/v1/projects", json={"name": "Child", "parent_id": "nonexistent"}).status_code == 404


def test_list_puts_subprojects_after_their_parent(client):
    a = _create(client, "A")
    _create(client, "B")
    _create(client, "A1", a)
    _create(client, "A2", a)
    assert _tree(client) == [("A", None), ("A1", "A"), ("A2", "A"), ("B", None)]


def test_parent_and_subproject_hold_their_own_tasks(client):
    parent = _create(client, "Parent")
    child = _create(client, "Child", parent)
    client.post("/api/v1/tasks", json={"title": "in parent", "project_id": parent})
    client.post("/api/v1/tasks", json={"title": "in child", "project_id": child})

    assert [t["title"] for t in client.get("/api/v1/tasks", params={"project_id": parent}).json()] == ["in parent"]
    assert [t["title"] for t in client.get("/api/v1/tasks", params={"project_id": child}).json()] == ["in child"]
    counts = {p["name"]: p["task_count"] for p in client.get("/api/v1/projects").json()}
    assert counts == {"Parent": 1, "Child": 1}


def test_move_reorders_top_level_projects(client):
    _create(client, "A")
    _create(client, "B")
    c = _create(client, "C")
    assert client.post(f"/api/v1/projects/{c}/move", json={"parent_id": None, "index": 0}).status_code == 200
    assert _tree(client) == [("C", None), ("A", None), ("B", None)]


def test_move_into_a_parent_and_back_out(client):
    a = _create(client, "A")
    b = _create(client, "B")
    _create(client, "A1", a)
    assert client.post(f"/api/v1/projects/{b}/move", json={"parent_id": a, "index": 0}).json()["parent_id"] == a
    assert _tree(client) == [("A", None), ("B", "A"), ("A1", "A")]

    assert client.post(f"/api/v1/projects/{b}/move", json={"parent_id": None, "index": 0}).json()["parent_id"] is None
    assert _tree(client) == [("B", None), ("A", None), ("A1", "A")]


def test_move_between_parents_and_within_one(client):
    a = _create(client, "A")
    b = _create(client, "B")
    a1 = _create(client, "A1", a)
    a2 = _create(client, "A2", a)
    client.post(f"/api/v1/projects/{a2}/move", json={"parent_id": a, "index": 0})
    assert _tree(client) == [("A", None), ("A2", "A"), ("A1", "A"), ("B", None)]

    client.post(f"/api/v1/projects/{a1}/move", json={"parent_id": b, "index": 5})
    assert _tree(client) == [("A", None), ("A2", "A"), ("B", None), ("A1", "B")]


def test_move_rejects_a_second_level(client):
    a = _create(client, "A")
    b = _create(client, "B")
    a1 = _create(client, "A1", a)
    # A has a subproject, so it cannot become one
    assert client.post(f"/api/v1/projects/{a}/move", json={"parent_id": b, "index": 0}).status_code == 422
    # a subproject cannot be a parent
    assert client.post(f"/api/v1/projects/{b}/move", json={"parent_id": a1, "index": 0}).status_code == 422
    assert client.post(f"/api/v1/projects/{b}/move", json={"parent_id": b, "index": 0}).status_code == 422
    assert client.post(f"/api/v1/projects/{b}/move", json={"parent_id": "nonexistent", "index": 0}).status_code == 404
    assert _tree(client) == [("A", None), ("A1", "A"), ("B", None)]


def test_delete_parent_promotes_subprojects_in_its_place(client):
    _create(client, "A")
    b = _create(client, "B")
    _create(client, "C")
    b1 = _create(client, "B1", b)
    _create(client, "B2", b)
    task = client.post("/api/v1/tasks", json={"title": "t", "project_id": b1}).json()["id"]

    assert client.delete(f"/api/v1/projects/{b}").status_code == 204

    assert _tree(client) == [("A", None), ("B1", None), ("B2", None), ("C", None)]
    # Only the deleted project's own tasks go; a subproject keeps its tasks
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": b1}).json()] == [task]


# --- one project of a name in a space -------------------------------------------

def test_space_has_one_project_of_a_name(client):
    web = client.post("/api/v1/projects", json={"name": "Web"}).json()["id"]
    client.post("/api/v1/projects", json={"name": "Docs", "parent_id": web})

    for name, parent in (("Web", None), ("web", None), ("  WEB ", None), ("Docs", None), ("docs", web), ("Web", web)):
        body = {"name": name, **({"parent_id": parent} if parent else {})}
        response = client.post("/api/v1/projects", json=body)
        assert response.status_code == 409, body
        assert "already has a project named" in response.json()["detail"]
    assert len(client.get("/api/v1/projects").json()) == 2
    assert client.post("/api/v1/projects", json={"name": "Web 2"}).status_code == 201


def test_project_cannot_be_renamed_to_a_taken_name(client):
    web = client.post("/api/v1/projects", json={"name": "Web"}).json()["id"]
    docs = client.post("/api/v1/projects", json={"name": "Docs", "parent_id": web}).json()["id"]

    assert client.patch(f"/api/v1/projects/{docs}", json={"name": "web"}).status_code == 409
    assert client.patch(f"/api/v1/projects/{web}", json={"name": "DOCS"}).status_code == 409
    assert client.get(f"/api/v1/projects/{docs}").json()["name"] == "Docs"
    # its own name in another spelling, and anything free
    assert client.patch(f"/api/v1/projects/{docs}", json={"name": "docs"}).json()["name"] == "docs"
    assert client.patch(f"/api/v1/projects/{docs}", json={"name": "Handbook"}).json()["name"] == "Handbook"
    # a change that is not of the name does not ask about names
    assert client.patch(f"/api/v1/projects/{web}", json={"position": 3}).status_code == 200


def test_name_is_free_again_after_the_project_is_deleted(client):
    first = client.post("/api/v1/projects", json={"name": "Web"}).json()["id"]
    client.delete(f"/api/v1/projects/{first}")
    assert client.post("/api/v1/projects", json={"name": "Web"}).status_code == 201


@pytest.mark.parametrize("name", ["Inbox", "inbox", "  INBOX "])
def test_inbox_is_not_a_name_for_a_project(client, name):
    """Tasks without a project are "the Inbox" to people and to agents: a project of that name could not be told from it."""
    refused = client.post("/api/v1/projects", json={"name": name})
    assert refused.status_code == 422 and "Inbox" in refused.json()["detail"]
    project = client.post("/api/v1/projects", json={"name": "Web"}).json()["id"]
    assert client.patch(f"/api/v1/projects/{project}", json={"name": name}).status_code == 422
    assert client.post("/api/v1/projects", json={"name": "Inbox zero"}).status_code == 201


def test_project_has_a_description(client):
    made = client.post("/api/v1/projects", json={"name": "Lab", "description": "  Goal: a paper by March.\nRepo: github.com/x/lab  "})
    assert made.status_code == 201, made.text
    project = made.json()
    assert project["description"] == "Goal: a paper by March.\nRepo: github.com/x/lab"
    plain = client.post("/api/v1/projects", json={"name": "Plain"}).json()
    assert plain["description"] is None
    # in the list too: the page of a project is drawn from it
    assert {item["name"]: item["description"] for item in client.get("/api/v1/projects").json()} == {
        "Lab": project["description"], "Plain": None,
    }

    url = f"/api/v1/projects/{project['id']}"
    # another field leaves it alone
    assert client.patch(url, json={"name": "Lab 2"}).json()["description"] == project["description"]
    assert client.patch(url, json={"description": "Focus: the ablations"}).json()["description"] == "Focus: the ablations"
    assert client.get(url).json()["name"] == "Lab 2"
    # null and an empty text both remove it
    assert client.patch(url, json={"description": "   "}).json()["description"] is None
    client.patch(url, json={"description": "back"})
    assert client.patch(url, json={"description": None}).json()["description"] is None

    assert client.patch(url, json={"description": "x" * 20_001}).status_code == 422
    assert client.post("/api/v1/projects", json={"name": "Long", "description": "я" * 10_001}).status_code == 422
