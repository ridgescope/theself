"""Input limits, the search pattern and a project tree that is already broken."""

from conftest import TestingSessionLocal

from theself.models import Project


def _project(client, name, parent_id=None):
    response = client.post("/api/v1/projects", json={"name": name, "parent_id": parent_id})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_projects_in_a_cycle_are_still_listed(client):
    """Two concurrent moves could once make A a child of B and B a child of A; such rows must not vanish."""
    a, b, c = _project(client, "A"), _project(client, "B"), _project(client, "C")
    db = TestingSessionLocal()
    db.get(Project, a).parent_id = b
    db.get(Project, b).parent_id = a
    db.commit()
    db.close()

    assert sorted(p["name"] for p in client.get("/api/v1/projects").json()) == ["A", "B", "C"]
    # and the tree can be repaired from the UI
    assert client.post(f"/api/v1/projects/{a}/move", json={"parent_id": None, "index": 0}).status_code == 200
    listed = client.get("/api/v1/projects").json()
    assert [(p["name"], p["parent_id"]) for p in listed] == [("A", None), ("B", a), ("C", None)]
    assert c in {p["id"] for p in listed}


def test_names_are_trimmed_and_bounded(client):
    assert client.post("/api/v1/projects", json={"name": "   "}).status_code == 422
    assert client.post("/api/v1/projects", json={"name": "x" * 256}).status_code == 422
    project = _project(client, "  Home  ")
    assert client.get(f"/api/v1/projects/{project}").json()["name"] == "Home"
    assert client.patch(f"/api/v1/projects/{project}", json={"name": ""}).status_code == 422

    assert client.post("/api/v1/labels", json={"name": "", "color": "#ffffff"}).status_code == 422
    assert client.post("/api/v1/labels", json={"name": "x" * 101, "color": "#ffffff"}).status_code == 422
    assert client.post("/api/v1/labels", json={"name": "ok", "color": "red"}).status_code == 422
    assert client.post("/api/v1/labels", json={"name": "ok", "color": "#a1B2c3"}).status_code == 201

    assert client.post("/api/v1/sections", json={"name": "  ", "project_id": project}).status_code == 422


def test_numbers_are_bounded(client):
    assert client.get("/api/v1/tasks", params={"completed_within_days": 1000000}).status_code == 422
    assert client.get("/api/v1/tasks", params={"completed_within_days": 30}).status_code == 200

    assert client.post("/api/v1/tasks", json={"title": "t", "duration": 10**9}).status_code == 422


def test_empty_project_id_on_create_means_the_inbox(client):
    response = client.post("/api/v1/tasks", json={"title": "t", "project_id": ""})
    assert (response.status_code, response.json()["project_id"]) == (201, None)


def test_search_returns_at_most_fifty(client):
    for index in range(55):
        client.post("/api/v1/tasks", json={"title": f"item {index}"})
    assert len(client.get("/api/v1/search", params={"q": "item"}).json()) == 50
    # over several spaces as well: what each of them found is cut to fifty together
    assert client.post("/api/v1/spaces", json={"name": "Org"}).status_code == 201
    everywhere = client.get("/api/v1/search", params={"q": "item"}, headers={"X-Space-Id": "all"}).json()
    assert len(everywhere) == 50 and len({task["space_id"] for task in everywhere}) == 2
