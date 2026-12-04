"""Labels of a space and labels of a project: where each can be used, and what happens when a task or a project moves."""
import pytest

API = "/api/v1"


@pytest.fixture
def tree(client) -> dict[str, str]:
    """Lab with the subprojects Bhaga and Daksha, and Sales beside it: name -> id."""
    def project(name: str, parent: str | None = None) -> str:
        response = client.post(f"{API}/projects", json={"name": name, **({"parent_id": parent} if parent else {})})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    lab = project("Lab")
    return {"Lab": lab, "Bhaga": project("Bhaga", lab), "Daksha": project("Daksha", lab), "Sales": project("Sales")}


def label(client, name: str, project: str | None = None, color: str = "#112233") -> dict:
    response = client.post(f"{API}/labels", json={"name": name, "color": color, "project_id": project})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def labels(client, tree) -> dict[str, str]:
    """bug for the space, gpu for Lab (and so for Bhaga and Daksha), head for Bhaga, lead for Sales: name -> id."""
    return {
        "bug": label(client, "bug")["id"], "gpu": label(client, "gpu", tree["Lab"])["id"],
        "head": label(client, "head", tree["Bhaga"])["id"], "lead": label(client, "lead", tree["Sales"])["id"],
    }


def offered(client, project: str | None = None) -> list[str]:
    response = client.get(f"{API}/labels", params={"project_id": project} if project else None)
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()]


def make(client, **fields) -> dict:
    response = client.post(f"{API}/tasks", json={"title": "T", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def names(task: dict) -> list[str]:
    return sorted(item["name"] for item in task["labels"])


# --- where a label is offered --------------------------------------------------

def test_label_says_whose_it_is(client, tree, labels):
    listed = {item["name"]: (item["project_id"], item["project_name"]) for item in client.get(f"{API}/labels").json()}
    assert listed == {
        "bug": (None, None), "gpu": (tree["Lab"], "Lab"), "head": (tree["Bhaga"], "Bhaga"), "lead": (tree["Sales"], "Sales"),
    }


def test_project_is_offered_its_own_labels_and_those_above_it(client, tree, labels):
    assert offered(client) == ["bug", "gpu", "head", "lead"]  # the whole space, for its settings
    assert offered(client, "inbox") == ["bug"]
    assert offered(client, tree["Lab"]) == ["bug", "gpu"]
    assert offered(client, tree["Bhaga"]) == ["bug", "gpu", "head"]
    assert offered(client, tree["Daksha"]) == ["bug", "gpu"]
    assert offered(client, tree["Sales"]) == ["bug", "lead"]
    assert client.get(f"{API}/labels", params={"project_id": "nope"}).status_code == 404
    assert client.post(f"{API}/labels", json={"name": "x", "color": "#000000", "project_id": "nope"}).status_code == 404


def test_name_is_used_once_among_labels_offered_side_by_side(client, tree, labels):
    def refused(name: str, project: str | None) -> bool:
        return client.post(f"{API}/labels", json={"name": name, "color": "#000000", "project_id": project}).status_code == 409

    assert refused(" BUG ", tree["Sales"])       # the space has it
    assert refused("gpu", tree["Daksha"])        # the project above has it
    assert refused("head", tree["Lab"])          # a project below has it
    assert refused("lead", None)                 # a label of the space would stand beside every other
    assert refused("gpu", tree["Lab"])
    # projects that are not above or below each other do not share their labels, so they may share a name
    assert label(client, "gpu", tree["Sales"])["project_name"] == "Sales"
    assert label(client, "head", tree["Daksha"])["project_name"] == "Daksha"

    assert client.patch(f"{API}/labels/{labels['head']}", json={"name": "Bug"}).status_code == 409
    renamed = client.patch(f"{API}/labels/{labels['head']}", json={"name": "HEAD", "color": "#abcdef"}).json()
    assert (renamed["name"], renamed["color"], renamed["project_id"]) == ("HEAD", "#abcdef", tree["Bhaga"])


def test_unknown_label_is_not_found(client):
    assert client.patch(f"{API}/labels/nope", json={"name": "x"}).status_code == 404
    assert client.delete(f"{API}/labels/nope").status_code == 404


# --- on a task -----------------------------------------------------------------

def test_task_carries_labels_of_the_space_its_project_and_the_projects_above(client, tree, labels):
    task = make(client, project_id=tree["Bhaga"], label_ids=[labels["bug"], labels["gpu"], labels["head"]])
    assert names(task) == ["bug", "gpu", "head"]

    for project, wrong in ((tree["Daksha"], "head"), (tree["Lab"], "head"), (tree["Sales"], "gpu"), (None, "gpu")):
        refused = client.post(f"{API}/tasks", json={"title": "T", "project_id": project, "label_ids": [labels[wrong]]})
        assert refused.status_code == 422 and wrong in refused.json()["detail"]["message"], (project, wrong)

    plain = make(client, project_id=tree["Daksha"])
    assert client.patch(f"{API}/tasks/{plain['id']}", json={"labels_add": [labels["head"]]}).status_code == 422
    assert client.patch(f"{API}/tasks/{plain['id']}", json={"label_ids": [labels["lead"]]}).status_code == 422
    assert names(client.patch(f"{API}/tasks/{plain['id']}", json={"labels_add": [labels["gpu"], labels["bug"]]}).json()) == ["bug", "gpu"]
    refused = client.post(f"{API}/tasks/batch-update", json={"task_ids": [task["id"], plain["id"]], "labels_add": [labels["head"]]})
    assert refused.status_code == 422 and refused.json()["detail"]["index"] == 1
    batch = client.post(f"{API}/tasks/batch", json={"project_id": tree["Sales"], "tasks": [{"title": "a", "label_ids": [labels["gpu"]]}]})
    assert batch.status_code == 422


def test_label_of_a_project_does_not_follow_a_task_out_of_it(client, tree, labels):
    everything = [labels["bug"], labels["gpu"], labels["head"]]
    patched = make(client, project_id=tree["Bhaga"], label_ids=everything)
    # to the project next to it: what Lab offers stays, what was Bhaga's own goes
    assert names(client.patch(f"{API}/tasks/{patched['id']}", json={"project_id": tree["Daksha"]}).json()) == ["bug", "gpu"]
    # to another branch, in the same request as a label of that branch
    moved = client.patch(f"{API}/tasks/{patched['id']}", json={"project_id": tree["Sales"], "labels_add": [labels["lead"]]}).json()
    assert names(moved) == ["bug", "lead"]

    dragged = make(client, project_id=tree["Bhaga"], label_ids=everything)
    to_inbox = client.post(f"{API}/tasks/{dragged['id']}/move", json={"project_id": None, "section_id": None, "index": 0})
    assert to_inbox.status_code == 200 and names(to_inbox.json()) == ["bug"]


def test_project_moved_from_under_another_leaves_that_ones_labels_behind(client, tree, labels):
    task = make(client, project_id=tree["Bhaga"], label_ids=[labels["bug"], labels["gpu"], labels["head"]])
    moved = client.post(f"{API}/projects/{tree['Bhaga']}/move", json={"parent_id": None, "index": 0})
    assert moved.status_code == 200, moved.text
    assert names(client.get(f"{API}/tasks/{task['id']}").json()) == ["bug", "head"]
    assert offered(client, tree["Bhaga"]) == ["bug", "head"]


def test_deleting_a_project_takes_its_labels(client, tree, labels):
    below = make(client, project_id=tree["Daksha"], label_ids=[labels["bug"], labels["gpu"]])
    assert client.delete(f"{API}/projects/{tree['Lab']}").status_code == 204
    # Daksha stays, as a top-level project, without what Lab offered
    assert names(client.get(f"{API}/tasks/{below['id']}").json()) == ["bug"]
    assert offered(client) == ["bug", "head", "lead"]
    assert offered(client, tree["Bhaga"]) == ["bug", "head"]


def test_deleting_a_label_takes_it_from_its_tasks(client, tree, labels):
    task = make(client, project_id=tree["Bhaga"], label_ids=[labels["bug"], labels["head"]])
    assert client.delete(f"{API}/labels/{labels['head']}").status_code == 204
    assert names(client.get(f"{API}/tasks/{task['id']}").json()) == ["bug"]
    assert offered(client, tree["Bhaga"]) == ["bug", "gpu"]


def test_filter_by_a_label_of_a_project_above(client, tree, labels):
    make(client, title="in Bhaga", project_id=tree["Bhaga"], label_ids=[labels["gpu"]])
    make(client, title="in Daksha", project_id=tree["Daksha"], label_ids=[labels["gpu"]])
    make(client, title="plain", project_id=tree["Daksha"])
    found = client.get(f"{API}/tasks/summary", params={"label_id": labels["gpu"]}).json()
    assert sorted(task["title"] for task in found) == ["in Bhaga", "in Daksha"]
    counts = {item["name"]: item["task_count"] for item in client.get(f"{API}/labels").json()}
    assert counts["gpu"] == 2 and counts["head"] == 0
