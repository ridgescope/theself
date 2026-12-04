"""The MCP server, through HTTP as a client reaches it: authorization, the endpoint, and the tools.

The application runs with its lifespan here (the MCP session manager needs
it), with the start-up of the databases and the scheduler replaced by nothing.
A session manager runs once, so one client serves the whole module; the
database behind it is still new for every test.
"""
import datetime
import json

import pytest
from fastapi.testclient import TestClient

from theself import main
from theself.auth import create_jwt_token
from theself.models import User

from conftest import TEST_USER_EMAIL

API = "/api/v1"
ACCEPT = {"Accept": "application/json, text/event-stream"}

pytestmark = pytest.mark.usefixtures("real_auth")


@pytest.fixture(scope="module")
def served():
    patch = pytest.MonkeyPatch()
    for name in ("init_db", "start_scheduler", "stop_scheduler"):
        patch.setattr(main, name, lambda: None)
    # addressed as in development: the endpoint refuses a Host it was not told about
    with TestClient(main.app, base_url="http://localhost:20001") as client:
        yield client
    patch.undo()


class Refused(Exception):
    """A tool answered with an error: its text is what the agent reads."""


@pytest.fixture
def me(db) -> dict:
    user = db.query(User).filter(User.email == TEST_USER_EMAIL).one()
    return {"Authorization": f"Bearer {create_jwt_token(user.id, user.email, user.token_version)}"}


@pytest.fixture
def org(served, me) -> str:
    return served.post(f"{API}/spaces", json={"name": "Northwind"}, headers=me).json()["id"]


@pytest.fixture
def agent(served, me, org):
    """An agent with a grant: `agent(tool, **arguments)` calls a tool and returns its answer."""
    def connect(space_id=org, write=True, delete=False):
        token = served.post(f"{API}/auth/agents", headers=me, json={
            "name": "Claude Code", "space_id": space_id, "can_write": write, "can_delete": delete,
        }).json()["token"]

        def call(tool: str, **arguments):
            response = served.post("/mcp", headers={**ACCEPT, "Authorization": f"Bearer {token}"}, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments},
            })
            assert response.status_code == 200, response.text
            result = response.json()["result"]
            text = result["content"][0]["text"]
            if result.get("isError"):
                raise Refused(text)
            call.size = len(text)
            return json.loads(text)
        call.token = token
        return call

    default = connect()
    default.connect = connect
    return default


@pytest.fixture
def atlas(served, me, org) -> dict:
    """A project with stages, as an engineering project is kept."""
    headers = {**me, "X-Space-Id": org}
    project = served.post(f"{API}/projects", json={"name": "Atlas"}, headers=headers).json()["id"]
    sections = {
        name: served.post(f"{API}/sections", json={"name": name, "project_id": project}, headers=headers).json()["id"]
        for name in ("Backlog", "In progress", "Done")
    }
    served.post(f"{API}/labels", json={"name": "bug", "color": "#ff0000"}, headers=headers)
    return {"id": project, "sections": sections, "headers": headers}


# --- the endpoint ---------------------------------------------------------------

INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"},
}}


def test_endpoint_needs_an_agent_token(served, me, agent):
    refused = served.post("/mcp", json=INITIALIZE, headers=ACCEPT)
    assert refused.status_code == 401
    assert 'resource_metadata="http://localhost:20001/.well-known/oauth-protected-resource/mcp"' in refused.headers["www-authenticate"]
    assert served.post("/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": "Bearer ts_" + "x" * 51}).status_code == 401
    # a person's session is not an agent's access
    assert served.post("/mcp", json=INITIALIZE, headers={**ACCEPT, **me}).status_code == 401

    accepted = served.post("/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {agent.token}"})
    assert accepted.status_code == 200 and accepted.headers["content-type"].startswith("application/json")
    result = accepted.json()["result"]
    assert result["serverInfo"]["name"] == "theself" and "Search before you create" in result["instructions"]


def test_revoked_token_is_refused(served, me, agent):
    [grant] = served.get(f"{API}/auth/agents", headers=me).json()
    served.delete(f"{API}/auth/agents/{grant['id']}", headers=me)
    assert served.post("/mcp", json=INITIALIZE, headers={**ACCEPT, "Authorization": f"Bearer {agent.token}"}).status_code == 401


def test_metadata_and_host_check(served, agent):
    metadata = served.get("/.well-known/oauth-protected-resource/mcp").json()
    assert metadata["resource"] == "http://localhost:20001/mcp"
    # exactly the issuer of the authorization server: clients compare the strings
    assert metadata["authorization_servers"] == ["http://localhost:20001"]
    assert metadata["authorization_servers"] == [served.get("/.well-known/oauth-authorization-server").json()["issuer"]]
    assert served.get("/.well-known/oauth-protected-resource").json() == metadata

    headers = {**ACCEPT, "Authorization": f"Bearer {agent.token}"}
    for host in ("evil.example", "api.example.com"):
        assert served.post("/mcp", json=INITIALIZE, headers={**headers, "Host": host}).status_code == 421, host
    for host in ("localhost:20001", "127.0.0.1:8001"):
        assert served.post("/mcp", json=INITIALIZE, headers={**headers, "Host": host}).status_code == 200, host


def test_connected_app_works_with_its_access_token(served, db, me, org):
    """The way ChatGPT comes: tokens from the OAuth exchange, not from Settings."""
    from theself.models import OAuthClient
    from test_oauth import REDIRECT, connect, renew

    db.add(OAuthClient(client_id="c_app", name="ChatGPT", redirect_uris=REDIRECT))
    db.commit()
    tokens = connect(served, me, "c_app", space_id=org)

    def call(token: str, tool: str, **arguments):
        return served.post("/mcp", headers={**ACCEPT, "Authorization": f"Bearer {token}"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments},
        })

    overview = call(tokens["access_token"], "get_workspace_overview")
    assert overview.status_code == 200, overview.text
    assert json.loads(overview.json()["result"]["content"][0]["text"])["access"] == {"name": "ChatGPT", "rights": "read, write"}
    # the refresh token is not a key to the endpoint; the access token it buys is
    assert call(tokens["refresh_token"], "get_workspace_overview").status_code == 401
    renewed = renew(served, "c_app", tokens["refresh_token"]).json()
    assert call(renewed["access_token"], "get_workspace_overview").status_code == 200


def test_mount_at_the_root_hides_nothing(served):
    assert served.get(f"{API}/health").json() == {"status": "healthy"}
    assert served.get("/docs").status_code == 200 and served.get("/openapi.json").status_code == 200
    assert served.get("/nope").status_code == 404 and served.get(f"{API}/nope").status_code == 404
    assert served.get(f"{API}/tasks").status_code == 401
    # what the router did for an address that almost fits, it still does
    slash = served.get(f"{API}/health/", follow_redirects=False)
    assert slash.status_code == 307 and slash.headers["location"].endswith(f"{API}/health")
    assert served.get(f"{API}/tasks/", follow_redirects=False).status_code == 307
    assert served.delete(f"{API}/tasks").status_code == 405
    assert served.put(f"{API}/health").status_code == 405


def test_tools_are_few_and_described(served, agent):
    listed = served.post("/mcp", headers={**ACCEPT, "Authorization": f"Bearer {agent.token}"}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/list",
    }).json()["result"]["tools"]
    assert sorted(tool["name"] for tool in listed) == [
        "add_comment", "complete_task", "create_tasks", "delete_comment", "delete_task", "edit_comment", "edit_tasks",
        "get_project_board", "get_task",
        "get_workspace_overview", "list_tasks", "manage_labels", "manage_projects", "manage_sections", "move_task", "reopen_task", "reorder_tasks", "restore_task",
        "search_tasks", "update_task", "update_tasks",
    ]
    assert all(tool["description"] and "outputSchema" not in tool for tool in listed)
    # what the tool does to the data: clients decide by it whether to ask the person first
    kinds = {tool["name"]: (tool["annotations"]["readOnlyHint"], tool["annotations"]["destructiveHint"]) for tool in listed}
    assert all(tool["annotations"]["openWorldHint"] is False for tool in listed)
    assert {name for name, kind in kinds.items() if kind == (True, False)} == {
        "get_project_board", "get_task", "get_workspace_overview", "list_tasks", "search_tasks",
    }
    assert {name for name, kind in kinds.items() if kind == (False, True)} == {"delete_task", "delete_comment"}
    # what an agent pays for on every connection
    assert len(json.dumps(listed)) < 33_000


# --- the tools: a day of an agent's work -------------------------------------------

def test_a_piece_of_work_from_overview_to_done(served, agent, atlas, org):
    overview = agent("get_workspace_overview")
    assert overview["access"] == {"name": "Claude Code", "rights": "read, write"}
    [space] = overview["spaces"]
    assert space["name"] == "Northwind" and space["labels"] == ["bug"]
    assert space["projects"] == [{"id": atlas["id"], "name": "Atlas", "sections": ["Backlog", "In progress", "Done"]}]

    # nothing like it yet: search, then create
    assert agent("search_tasks", query="rate limit")["tasks"] == []
    created = agent("create_tasks", project="atlas", idempotency_key="plan-1", tasks=[
        {"title": "Rate limit the API", "description": "Context: abuse.\nDone when: 429 after 100 rps.", "section": "backlog", "priority": 2, "labels": ["bug"]},
        {"title": "Write the runbook", "section": "Backlog"},
        {"title": "Loose note"},
    ])["created"]
    assert [(task["title"], task.get("section")) for task in created] == [
        ("Rate limit the API", "Backlog"), ("Write the runbook", "Backlog"), ("Loose note", None),
    ]
    # the answer was lost and the call is repeated: nothing new
    again = agent("create_tasks", project="atlas", idempotency_key="plan-1", tasks=[
        {"title": "Rate limit the API", "description": "Context: abuse.\nDone when: 429 after 100 rps.", "section": "backlog", "priority": 2, "labels": ["bug"]},
        {"title": "Write the runbook", "section": "Backlog"},
        {"title": "Loose note"},
    ])["created"]
    assert [task["id"] for task in again] == [task["id"] for task in created]
    task_id = created[0]["id"]

    board = agent("get_project_board", project="Atlas")
    assert (board["total"], board["shown"]) == (3, 3)
    assert [(section["name"], [task["title"] for task in section["tasks"]]) for section in board["sections"]] == [
        ("Backlog", ["Rate limit the API", "Write the runbook"]), ("In progress", []), ("Done", []),
    ]
    assert [task["title"] for task in board["no_section"]] == ["Loose note"]
    on_board = board["sections"][0]["tasks"][0]
    assert on_board["priority"] == 2 and on_board["labels"] == ["bug"] and on_board["version"] == 1
    assert on_board["description_preview"].startswith("Context: abuse.") and "description" not in on_board
    assert "project" not in on_board and "section" not in on_board  # said once, by the board

    # start: report and move in one step
    started = agent("add_comment", task_id=task_id, body="Starting. Plan: middleware + tests.", set_section="in progress")
    assert (started["section"], started["version"], started["comments"]) == ("In progress", 2, 1)

    # a person edits the description meanwhile; the agent's edit from the old version is refused, with the task
    served.patch(f"{API}/tasks/{task_id}", json={"description": "Context: abuse.\nDone when: 429 after 50 rps."}, headers=atlas["headers"])
    with pytest.raises(Refused) as refused:
        agent("update_task", task_id=task_id, expected_version=2, description="Context: abuse. Limit: 100 rps. Burst: 20.")
    said = str(refused.value)
    assert "Test User" in said and "expected_version=3" in said and "429 after 50 rps" in said
    merged = agent("update_task", task_id=task_id, expected_version=3, description="Context: abuse.\nDone when: 429 after 50 rps. Burst: 20.")
    assert merged["version"] == 4 and merged["updated_by"] == "Claude Code (agent)"

    done = agent("complete_task", task_id=task_id, comment="Done in PR 12: 429 after 50 rps, burst 20.", idempotency_key="done-1")
    assert done["completed"] is True and done["comments"] == 2
    agent("complete_task", task_id=task_id, comment="Done in PR 12: 429 after 50 rps, burst 20.", idempotency_key="done-1")

    [full] = agent("get_task", task_ids=[task_id])["tasks"]
    assert full["description"].endswith("Burst: 20.") and full["completed"] is True
    assert [(comment["by"], comment["body"]) for comment in full["comments"]] == [
        ("Claude Code (agent)", "Starting. Plan: middleware + tests."),
        ("Claude Code (agent)", "Done in PR 12: 429 after 50 rps, burst 20."),
    ]
    assert full["created_by"] == "Claude Code (agent)" and full["updated_at"].endswith("Z") and full["created_at"].endswith("Z")
    assert full["web_url"] == f"http://localhost:20000/?space={org}&view=project-{atlas['id']}&task={full['id']}"

    # it is found by what was said about it, among completed tasks
    assert agent("search_tasks", query="PR 12") == {"shown": 0, "tasks": []}
    [found] = agent("search_tasks", query="PR 12", status="completed")["tasks"]
    assert found["id"] == task_id and "PR 12" in found["match"]
    # and the person sees it all in the web app's own API
    assert served.get(f"{API}/tasks/{task_id}", headers=atlas["headers"]).json()["comment_count"] == 2


def test_update_rules(agent, atlas):
    [task] = agent("create_tasks", project="Atlas", tasks=[{"title": "T", "due_date": "2030-01-01"}])["created"]
    with pytest.raises(Refused, match="needs expected_version"):
        agent("update_task", task_id=task["id"], title="New")
    with pytest.raises(Refused, match="Nothing to change"):
        agent("update_task", task_id=task["id"])

    # fields that are not text need no version
    changed = agent("update_task", task_id=task["id"], priority=1, labels_add=["bug"])
    assert (changed["priority"], changed["labels"], changed["due_date"]) == (1, ["bug"], "2030-01-01")
    assert "someday" not in agent("update_task", task_id=task["id"], due_date="2031-02-02")
    someday = agent("update_task", task_id=task["id"], someday=True)
    assert someday["someday"] is True and "due_date" not in someday
    cleared = agent("update_task", task_id=task["id"], due_date="none", priority=0, labels_remove=["bug"])
    assert not {"due_date", "someday", "priority", "labels"} & set(cleared)
    with pytest.raises(Refused, match="No label 'nope'. Available: 'bug'"):
        agent("update_task", task_id=task["id"], labels_add=["nope"])


def test_the_same_change_for_several_tasks_is_one_call(agent, atlas):
    created = agent("create_tasks", project="Atlas", tasks=[{"title": title, "due_date": "2026-12-01"} for title in "abc"])
    ids = [task["id"] for task in created["created"]]

    moved = agent("update_tasks", task_ids=ids, due_date="2026-12-15", priority=1, labels_add=["bug"])
    assert moved["updated"] == 3
    assert [(task["title"], task["due_date"], task["priority"], task["labels"]) for task in moved["tasks"]] == [
        (title, "2026-12-15", 1, ["bug"]) for title in "abc"
    ]
    cleared = agent("update_tasks", task_ids=ids[:2], due_date="none", priority=0, labels_remove=["bug"])
    assert all("due_date" not in task and "priority" not in task and "labels" not in task for task in cleared["tasks"])
    assert agent("get_task", task_ids=[ids[2]])["tasks"][0]["due_date"] == "2026-12-15"

    # one that is not there refuses all of them, and says which
    with pytest.raises(Refused, match=r"tasks\[1\]"):
        agent("update_tasks", task_ids=[ids[0], "no-such-task"], someday=True)
    assert "someday" not in agent("get_task", task_ids=[ids[0]])["tasks"][0]
    with pytest.raises(Refused, match="Nothing to change"):
        agent("update_tasks", task_ids=ids)
    with pytest.raises(Refused, match="read-only|Not allowed"):
        agent.connect(write=False)("update_tasks", task_ids=ids, priority=2)


def test_status_of_a_task(served, agent, atlas):
    for name, color in (("In progress", "#2563eb"), ("Waiting", "#d97706"), ("Blocked", "#dc2626")):
        served.post(f"{API}/statuses", json={"name": name, "color": color}, headers=atlas["headers"])
    assert agent("get_workspace_overview")["spaces"][0]["statuses"] == ["In progress", "Waiting", "Blocked"]

    created = agent("create_tasks", project="Atlas", tasks=[{"title": "a"}, {"title": "b", "status": "blocked"}, {"title": "c"}])
    a, b, c = (task["id"] for task in created["created"])
    # taking a task, by name in any case; then asking the person something
    assert agent("update_task", task_id=a, status="in progress")["status"] == "In progress"
    asked = agent("add_comment", task_id=a, body="Which of the two?", set_status="Waiting")
    assert asked["status"] == "Waiting"
    assert agent("get_task", task_ids=[a, b, c])["tasks"][1]["status"] == "Blocked"
    assert "status" not in agent("get_task", task_ids=[c])["tasks"][0]

    # in lists and on the board, and as a filter
    board = agent("get_project_board", project="Atlas")
    assert {task["title"]: task.get("status") for task in board["no_section"]} == {
        "a": "Waiting", "b": "Blocked", "c": None,
    }
    assert [task["title"] for task in agent("list_tasks", status="Waiting")["tasks"]] == ["a"]
    assert sorted(task["title"] for task in agent("list_tasks", status="any")["tasks"]) == ["a", "b"]

    # several at once; "none" takes it away
    assert {task["status"] for task in agent("update_tasks", task_ids=[a, b, c], status="Blocked")["tasks"]} == {"Blocked"}
    assert all("status" not in task for task in agent("update_tasks", task_ids=[b, c], status="none")["tasks"])
    # done: no status any more
    assert "status" not in agent("complete_task", task_id=a)

    with pytest.raises(Refused, match="No status 'Paused'. Available: .*In progress"):
        agent("update_task", task_id=b, status="Paused")
    with pytest.raises(Refused, match='status="none"'):
        agent("add_comment", task_id=b, body="x", set_status="none")


def test_labels_of_the_space_and_of_projects(served, agent, atlas):
    headers = atlas["headers"]
    research = served.post(f"{API}/projects", json={"name": "Research", "parent_id": atlas["id"]}, headers=headers).json()["id"]
    served.post(f"{API}/projects", json={"name": "Sales"}, headers=headers)

    # asked to set labels up: one for Atlas (and so for Research), one of the same name for Sales, which is beside it
    made = agent("manage_labels", action="create", project="Atlas", name="gpu", color="#7c3aed")
    assert [(item["color"], item["project"]) for item in made["labels"] if item["name"] == "gpu"] == [("#7c3aed", "Atlas")]
    agent("manage_labels", action="create", project="Sales", name="gpu")
    agent("manage_labels", action="create", project="Research", name="paper")
    with pytest.raises(Refused, match="already a label named 'gpu'"):
        agent("manage_labels", action="create", project="Research", name="GPU")

    overview = agent("get_workspace_overview")["spaces"][0]
    assert overview["labels"] == ["bug"]
    by_name = {project["name"]: project for project in overview["projects"]}
    assert by_name["Atlas"]["labels"] == ["gpu"] and by_name["Sales"]["labels"] == ["gpu"]
    assert by_name["Atlas"]["subprojects"][0]["labels"] == ["paper"]
    # what a task of a project can be labelled with
    assert agent("get_project_board", project="Research")["labels"] == ["bug", "gpu", "paper"]
    assert [item["name"] for item in agent("manage_labels", action="list", project="Sales")["labels"]] == ["bug", "gpu"]
    # the Inbox is offered the labels of the space alone; no project named means every label there is
    assert [item["name"] for item in agent("manage_labels", action="list", project="inbox")["labels"]] == ["bug"]
    assert sorted(item["name"] for item in agent("manage_labels", action="list")["labels"]) == ["bug", "gpu", "gpu", "paper"]

    # a name means the label the task's project is offered
    created = agent("create_tasks", project="Research", tasks=[{"title": "train", "labels": ["gpu", "paper", "bug"]}])
    task = created["created"][0]["id"]
    assert sorted(agent("get_task", task_ids=[task])["tasks"][0]["labels"]) == ["bug", "gpu", "paper"]
    sold = agent("create_tasks", project="Sales", tasks=[{"title": "sell", "labels": ["gpu"]}])["created"][0]["id"]
    assert agent("update_task", task_id=sold, labels_remove=["gpu"]).get("labels") is None
    assert agent("update_task", task_id=sold, labels_add=["gpu"])["labels"] == ["gpu"]
    with pytest.raises(Refused, match="No label 'paper'. Available: .*'gpu'"):
        agent("update_task", task_id=sold, labels_add=["paper"])
    with pytest.raises(Refused, match="No label 'gpu'"):
        agent("create_tasks", tasks=[{"title": "in the inbox", "labels": ["gpu"]}])
    # where no one project is meant, a name two projects use must be an id, and the error says whose each is
    with pytest.raises(Refused, match="Several labels are named 'gpu'") as ambiguous:
        agent("list_tasks", label="gpu")
    assert "of project 'Atlas'" in str(ambiguous.value) and "of project 'Sales'" in str(ambiguous.value)
    assert [item["title"] for item in agent("list_tasks", label="paper")["tasks"]] == ["train"]

    # moved to another branch: the labels of the old one stay behind
    assert agent("move_task", task_id=task, project="Sales")["labels"] == ["bug"]

    renamed = agent("manage_labels", action="rename", project="Research", label="paper", name="preprint")
    assert "preprint" in [item["name"] for item in renamed["labels"]]
    recolored = agent("manage_labels", action="recolor", label="bug", color="#e11d48")
    assert next(item for item in recolored["labels"] if item["name"] == "bug")["color"] == "#e11d48"
    with pytest.raises(Refused, match="recolor needs"):
        agent("manage_labels", action="recolor", label="bug")


def test_rebuilding_a_board_in_a_few_calls(served, agent, atlas):
    """Nine tasks to another stage, their order set, their texts rewritten: three calls, not thirty."""
    created = agent("create_tasks", project="Atlas", tasks=[{"title": title, "section": "Backlog", "description": "old"} for title in "abcde"])
    ids = {task["title"]: task["id"] for task in created["created"]}

    moved = agent("update_tasks", task_ids=[ids[title] for title in "abc"], section="In progress", status=None)
    assert {task["section"] for task in moved["tasks"]} == {"In progress"} and moved["updated"] == 3
    order = agent("reorder_tasks", task_ids=[ids["c"], ids["a"], ids["b"]])["order"]
    assert [task["title"] for task in order] == ["c", "a", "b"]
    board = agent("get_project_board", project="Atlas")
    assert [task["title"] for section in board["sections"] if section["name"] == "In progress" for task in section["tasks"]] == ["c", "a", "b"]
    # two of them swapped; the third stays where it is
    assert [task["title"] for task in agent("reorder_tasks", task_ids=[ids["b"], ids["c"]])["order"]] == ["b", "a", "c"]
    with pytest.raises(Refused, match=r"tasks\[1\].*one project and one section"):
        agent("reorder_tasks", task_ids=[ids["a"], ids["d"]])

    # up to 25 tasks are read in one call, and rewritten in one
    read = agent("get_task", task_ids=list(ids.values()))["tasks"]
    edited = agent("edit_tasks", edits=[
        {"task_id": task["id"], "expected_version": task["version"], "description": f"new text of {task['title']}"} for task in read
    ])
    assert edited["edited"] == 5
    assert {task["id"]: task["version"] for task in edited["tasks"]} == {task["id"]: task["version"] + 1 for task in read}
    assert agent("get_task", task_ids=[ids["e"]])["tasks"][0]["description"] == "new text of e"

    # one changed in between: nothing is saved, and the answer carries the task as it is now
    stale = {task["id"]: task["version"] for task in agent("get_task", task_ids=[ids["a"], ids["b"]])["tasks"]}
    agent("update_task", task_id=ids["b"], expected_version=stale[ids["b"]], title="b, by somebody else")
    with pytest.raises(Refused, match="Not saved: 1 of 2 tasks were changed.*b, by somebody else") as refused:
        agent("edit_tasks", edits=[
            {"task_id": ids["a"], "expected_version": stale[ids["a"]], "title": "A"},
            {"task_id": ids["b"], "expected_version": stale[ids["b"]], "title": "B"},
        ])
    assert f'"version":{stale[ids["b"]] + 1}' in str(refused.value)
    assert agent("get_task", task_ids=[ids["a"]])["tasks"][0]["title"] == "a"
    with pytest.raises(Refused, match="needs a title or a description"):
        agent("edit_tasks", edits=[{"task_id": ids["a"], "expected_version": 1}])

    # to another project, into a stage of it; out of sections; to the Inbox
    served.post(f"{API}/projects", json={"name": "Archive"}, headers=atlas["headers"])
    archive = next(p["id"] for p in served.get(f"{API}/projects", headers=atlas["headers"]).json() if p["name"] == "Archive")
    served.post(f"{API}/sections", json={"name": "Old", "project_id": archive}, headers=atlas["headers"])
    there = agent("update_tasks", task_ids=[ids["d"], ids["e"]], project="Archive", section="Old")
    assert {(task["project"], task["section"]) for task in there["tasks"]} == {("Archive", "Old")}
    assert all("section" not in task for task in agent("update_tasks", task_ids=[ids["d"]], section="none")["tasks"])
    assert agent("update_tasks", task_ids=[ids["e"]], project="inbox")["tasks"][0]["project"] == "Inbox"
    # a section named without a project is one of the project the tasks are in
    with pytest.raises(Refused, match="No section 'Old'"):
        agent("update_tasks", task_ids=[ids["a"]], section="Old")
    with pytest.raises(Refused, match=r"tasks\[1\].*another project"):
        agent("update_tasks", task_ids=[ids["a"], ids["d"]], section="Done")


def test_sections_are_renamed_together_collapsed_and_removed_without_their_tasks(served, agent, atlas):
    task = agent("create_tasks", project="Atlas", tasks=[{"title": "kept", "section": "Done"}])["created"][0]["id"]

    # two stages swap their names, which one rename after another could not do
    swapped = agent("manage_sections", action="rename", project="Atlas", renames={"Backlog": "In progress", "In progress": "Backlog"})
    assert [item["name"] for item in swapped["sections"]] == ["In progress", "Backlog", "Done"]
    with pytest.raises(Refused, match="Two sections of this project would be named"):
        agent("manage_sections", action="rename", project="Atlas", renames={"Done": "backlog"})
    with pytest.raises(Refused, match="No section 'Nope'"):
        agent("manage_sections", action="rename", project="Atlas", renames={"Done": "Shipped", "Nope": "x"})
    assert [item["name"] for item in agent("manage_sections", action="list", project="Atlas")["sections"]] == ["In progress", "Backlog", "Done"]
    assert "Shipped" in [item["name"] for item in agent("manage_sections", action="rename", project="Atlas", section="Done", name="Shipped")["sections"]]

    collapsed = agent("manage_sections", action="collapse", project="Atlas", section="Shipped")
    assert [item.get("collapsed") for item in collapsed["sections"]] == [None, None, True]
    assert all("collapsed" not in item for item in agent("manage_sections", action="expand", project="Atlas", section="Shipped")["sections"])

    # deleting takes the section, never its tasks; an access that cannot delete tasks can do it
    left = agent("manage_sections", action="delete", project="Atlas", section="Shipped")
    assert [item["name"] for item in left["sections"]] == ["In progress", "Backlog"]
    kept = agent("get_task", task_ids=[task])["tasks"][0]
    assert kept["project"] == "Atlas" and "section" not in kept and not kept.get("deleted")
    with pytest.raises(Refused, match="delete needs `section`"):
        agent("manage_sections", action="delete", project="Atlas")
    with pytest.raises(Refused, match="read-only|Not allowed"):
        agent.connect(write=False)("manage_sections", action="collapse", project="Atlas", section="Backlog")


def test_projects_are_made_renamed_and_moved(served, agent, atlas):
    made = agent("manage_projects", action="create", name="Research", parent="Atlas")
    assert made["project"]["name"] == "Research" and made["project"]["under"] == "Atlas"
    assert made["project"]["web_url"].endswith(f"&view=project-{made['project']['id']}")
    agent("manage_projects", action="create", name="Sales")
    assert agent("manage_projects", action="create", name="Lab")["projects"] == [
        {"name": "Atlas", "subprojects": ["Research"]}, {"name": "Sales"}, {"name": "Lab"},
    ]

    assert agent("manage_projects", action="rename", project="Sales", name="Sales & Networking")["project"]["name"] == "Sales & Networking"
    with pytest.raises(Refused, match="already"):
        agent("manage_projects", action="create", name="lab")

    # under another project; to another place in the list; back to the top level
    moved = agent("manage_projects", action="move", project="Research", parent="Lab")
    assert moved["project"]["under"] == "Lab"
    assert moved["projects"] == [{"name": "Atlas"}, {"name": "Sales & Networking"}, {"name": "Lab", "subprojects": ["Research"]}]
    assert [item["name"] for item in agent("manage_projects", action="move", project="Lab", position="top")["projects"]] == ["Lab", "Atlas", "Sales & Networking"]
    top = agent("manage_projects", action="move", project="Research", parent="top", position=1)
    assert "under" not in top["project"]
    assert [item["name"] for item in top["projects"]] == ["Lab", "Research", "Atlas", "Sales & Networking"]

    # subprojects go one level deep
    agent("manage_projects", action="move", project="Research", parent="Lab")
    with pytest.raises(Refused, match="cannot become a subproject"):
        agent("manage_projects", action="move", project="Lab", parent="Atlas")
    with pytest.raises(Refused, match="only one level deep"):
        agent("manage_projects", action="move", project="Atlas", parent="Research")
    with pytest.raises(Refused, match="create needs `name`"):
        agent("manage_projects", action="create")
    with pytest.raises(Refused, match="read-only|Not allowed"):
        agent.connect(write=False)("manage_projects", action="create", name="X")


def test_description_of_a_project(served, agent, atlas):
    assert "description" not in agent("get_project_board", project="Atlas")["project"]

    described = agent("manage_projects", action="describe", project="Atlas", description="Goal: the paper.\nRepo: github.com/x/atlas")
    assert described["project"]["description"] == "Goal: the paper.\nRepo: github.com/x/atlas"
    # an agent that starts on a project reads it with the board
    assert agent("get_project_board", project="Atlas")["project"]["description"].startswith("Goal: the paper.")
    made = agent("manage_projects", action="create", name="Lab", description="Experiments")
    assert made["project"]["description"] == "Experiments"
    # renaming leaves it; an empty text removes it
    assert agent("manage_projects", action="rename", project="Lab", name="Lab 2")["project"]["description"] == "Experiments"
    assert "description" not in agent("manage_projects", action="describe", project="Lab 2", description="")["project"]
    with pytest.raises(Refused, match="describe needs"):
        agent("manage_projects", action="describe", project="Atlas")


def test_agent_corrects_and_removes_its_own_comments(served, agent, atlas, me):
    task = agent("create_tasks", project="Atlas", tasks=[{"title": "t"}])["created"][0]["id"]
    comment = agent("add_comment", task_id=task, body="The run took 40 minutes")["comment_id"]
    theirs = served.post(f"{API}/tasks/{task}/comments", json={"body": "the person's own"}, headers=atlas["headers"]).json()["id"]

    assert agent("edit_comment", task_id=task, comment_id=comment, body="The run took 14 minutes")["edited"] is True
    assert [item["body"] for item in agent("get_task", task_ids=[task])["tasks"][0]["comments"]] == ["The run took 14 minutes", "the person's own"]
    # somebody else's comment is not the agent's to change or remove
    with pytest.raises(Refused, match="Only its author"):
        agent("edit_comment", task_id=task, comment_id=theirs, body="rewritten")
    with pytest.raises(Refused, match="Only its author"):
        agent("delete_comment", task_id=task, comment_id=theirs)

    assert agent("delete_comment", task_id=task, comment_id=comment)["deleted"] is True
    assert [item["body"] for item in agent("get_task", task_ids=[task])["tasks"][0]["comments"]] == ["the person's own"]
    with pytest.raises(Refused, match="Comment not found"):
        agent("delete_comment", task_id=task, comment_id=comment)
    # refused for the access, before anything is asked about the comment
    with pytest.raises(Refused, match="read-only"):
        agent.connect(write=False)("edit_comment", task_id=task, comment_id=theirs, body="x")


def test_duration(agent, atlas):
    created = agent("create_tasks", project="Atlas", tasks=[{"title": "paper", "duration": 90}, {"title": "plain"}])
    paper, plain = (task["id"] for task in created["created"])
    read = {task["title"]: task for task in agent("get_task", task_ids=[paper, plain])["tasks"]}
    assert read["paper"]["duration_minutes"] == 90 and read["plain"]["duration_minutes"] is None
    # a task has one date, the day to work on it: nothing else is offered or returned
    assert "deadline" not in read["paper"]

    agent("update_task", task_id=plain, duration=30)
    assert agent("get_task", task_ids=[plain])["tasks"][0]["duration_minutes"] == 30
    agent("update_task", task_id=plain, duration=0)
    assert agent("get_task", task_ids=[plain])["tasks"][0]["duration_minutes"] is None


def test_board_and_list_are_filtered_and_can_leave_previews_out(served, agent, atlas):
    headers = atlas["headers"]
    for name, color in (("In progress", "#2563eb"), ("Blocked", "#dc2626")):
        served.post(f"{API}/statuses", json={"name": name, "color": color}, headers=headers)
    sub = served.post(f"{API}/projects", json={"name": "Research", "parent_id": atlas["id"]}, headers=headers).json()["id"]
    served.post(f"{API}/projects", json={"name": "Sales"}, headers=headers)
    text = "Context: the run diverges after step 400. " * 4
    from theself.timeutil import today as today_in, zone
    in_two_days = (today_in(zone(None)) + datetime.timedelta(days=2)).isoformat()
    created = agent("create_tasks", project="Atlas", tasks=[
        {"title": "a", "section": "Backlog", "description": text, "labels": ["bug"], "status": "In progress", "due_date": in_two_days},
        {"title": "b", "section": "Backlog", "description": text, "status": "Blocked"},
        {"title": "c", "section": "Done", "description": text, "labels": ["bug"]},
        {"title": "d", "description": text},
    ])
    ids = {task["title"]: task["id"] for task in created["created"]}
    agent("create_tasks", project="Research", tasks=[{"title": "below", "status": "In progress"}])
    agent("create_tasks", project="Sales", tasks=[{"title": "elsewhere", "status": "In progress", "due_date": in_two_days}])

    def on_board(**filters) -> list[str]:
        board = agent("get_project_board", project="Atlas", **filters)
        return sorted(
            [task["title"] for section in board["sections"] for task in section["tasks"]]
            + [task["title"] for task in board.get("no_section", [])] + [task["title"] for task in board.get("subprojects", [])]
        )

    assert on_board() == ["a", "b", "c", "d"]
    assert on_board(status="in progress") == ["a"] and on_board(status="any") == ["a", "b"] and on_board(status="none") == ["c", "d"]
    assert on_board(label="bug") == ["a", "c"] and on_board(label="bug", status="none") == ["c"]
    # without a label: what can be done while the thing it stands for is not there
    assert on_board(exclude_label="bug") == ["b", "d"] and on_board(exclude_label="BUG", status="any") == ["b"]
    assert on_board(label="bug", exclude_label="bug") == []
    with pytest.raises(Refused, match="No label 'nope'"):
        on_board(exclude_label="nope")
    assert on_board(status="In progress", include_subprojects=True) == ["a", "below"]
    # the sections are all there with a filter too: a board shows its stages
    filtered = agent("get_project_board", project="Atlas", status="Blocked")
    assert [(section["name"], len(section["tasks"])) for section in filtered["sections"]] == [("Backlog", 1), ("In progress", 0), ("Done", 0)]
    assert filtered["total"] == 1
    with pytest.raises(Refused, match="No status 'Paused'"):
        on_board(status="Paused")
    with pytest.raises(Refused, match="No label 'nope'"):
        on_board(label="nope")

    # only what changed since a moment: nothing after the last change, everything since long ago
    moment = agent("get_task", task_ids=[ids["d"]])["tasks"][0]["updated_at"]
    later = moment[:-1].replace("T", " ")
    after = (datetime.datetime.fromisoformat(later) + datetime.timedelta(seconds=1)).isoformat() + "Z"
    assert on_board(updated_since=after) == []
    assert on_board(updated_since="2020-01-01T00:00:00Z") == ["a", "b", "c", "d"]

    # without previews the board is much smaller, and says nothing else less
    with_previews = agent("get_project_board", project="Atlas")
    size_with = agent.size
    without = agent("get_project_board", project="Atlas", include_preview=False)
    assert agent.size < size_with * 0.7
    tasks = [task for section in without["sections"] for task in section["tasks"]] + without["no_section"]
    assert all("description_preview" not in task for task in tasks)
    assert all("description_preview" in task for section in with_previews["sections"] for task in section["tasks"])
    assert [task["title"] for task in tasks] == ["a", "b", "c", "d"] and tasks[0]["status"] == "In progress"

    # a flat list of one project, by a view and by the same filters
    def listed(**filters) -> list[str]:
        return sorted(task["title"] for task in agent("list_tasks", **filters)["tasks"])

    assert listed(project="Atlas") == ["a", "b", "c", "d"]
    assert listed(project="Atlas", include_subprojects=True) == ["a", "b", "below", "c", "d"]
    assert listed(project="Atlas", status="In progress") == ["a"] and listed(status="In progress") == ["a", "below", "elsewhere"]
    assert listed(project="Atlas", status="none", label="bug") == ["c"]
    assert listed(project="Atlas", exclude_label="bug") == ["b", "d"]
    assert listed(exclude_label="bug") == ["b", "below", "d", "elsewhere"]
    assert listed(project="Sales", status="any") == ["elsewhere"]
    assert listed(view="upcoming", project="Atlas") == ["a"] and listed(view="upcoming") == ["a", "elsewhere"]
    assert listed(project="inbox") == []
    with pytest.raises(Refused, match="No project 'Nope'"):
        listed(project="Nope")
    with pytest.raises(Refused, match="inbox view is the tasks without a project"):
        listed(view="inbox", project="Atlas")


def test_creating_and_commenting_give_the_address_of_the_task(agent, atlas, org):
    """The agent is told not to make a call just for a link: the answers it already gets must carry the right one."""
    def address(task_id: str, project: str | None = atlas["id"]) -> str:
        view = f"&view=project-{project}" if project else ""
        return f"http://localhost:20000/?space={org}{view}&task={task_id}"

    one = agent("create_tasks", project="Atlas", tasks=[{"title": "only"}])
    assert one["created"][0]["web_url"] == address(one["created"][0]["id"])
    # one task: no address of the project beside it, to be passed on by mistake
    assert "project_url" not in one and "web_url" not in one

    several = agent("create_tasks", project="Atlas", tasks=[{"title": "a"}, {"title": "b"}])
    assert [task["web_url"] for task in several["created"]] == [address(task["id"]) for task in several["created"]]
    assert several["project_url"] == f"http://localhost:20000/?space={org}&view=project-{atlas['id']}"
    in_inbox = agent("create_tasks", tasks=[{"title": "loose"}])["created"][0]
    assert in_inbox["web_url"] == address(in_inbox["id"], None)

    commented = agent("add_comment", task_id=one["created"][0]["id"], body="started")
    assert commented["web_url"] == address(one["created"][0]["id"])
    moved = agent("add_comment", task_id=in_inbox["id"], body="note")
    assert moved["web_url"] == address(in_inbox["id"], None)


def test_moving_and_sections(agent, atlas, served):
    served.post(f"{API}/projects", json={"name": "Other"}, headers=atlas["headers"])
    created = agent("create_tasks", project="Atlas", tasks=[{"title": name, "section": "Backlog"} for name in "abc"])["created"]

    def backlog() -> list[str]:
        return [task["title"] for task in agent("get_project_board", project="Atlas", section="Backlog")["sections"][0]["tasks"]]

    agent("move_task", task_id=created[2]["id"], position="top")
    assert backlog() == ["c", "a", "b"]
    agent("move_task", task_id=created[2]["id"], position=1)
    assert backlog() == ["a", "c", "b"]
    moved = agent("move_task", task_id=created[0]["id"], section="Done")
    assert moved["section"] == "Done" and backlog() == ["c", "b"]
    out = agent("move_task", task_id=created[0]["id"], section="none")
    assert "section" not in out and out["project"] == "Atlas"
    elsewhere = agent("move_task", task_id=created[1]["id"], project="Other")
    assert elsewhere["project"] == "Other" and "section" not in elsewhere
    assert agent("move_task", task_id=created[1]["id"], project="inbox")["project"] == "Inbox"
    with pytest.raises(Refused, match="No section 'Nope'. Available: 'Backlog'"):
        agent("move_task", task_id=created[2]["id"], section="Nope")

    names = lambda answer: [section["name"] for section in answer["sections"]]
    assert names(agent("manage_sections", action="list", project="Atlas")) == ["Backlog", "In progress", "Done"]
    assert names(agent("manage_sections", action="create", project="Atlas", name="Review")) == ["Backlog", "In progress", "Done", "Review"]
    assert names(agent("manage_sections", action="rename", project="Atlas", section="in progress", name="Doing"))[1] == "Doing"
    assert names(agent("manage_sections", action="reorder", project="Atlas", order=["Backlog", "Doing", "Review", "Done"])) == ["Backlog", "Doing", "Review", "Done"]
    with pytest.raises(Refused, match="must be the sections of the project"):
        agent("manage_sections", action="reorder", project="Atlas", order=["Backlog"])
    with pytest.raises(Refused, match="has no section named 'Later'"):
        agent("create_tasks", project="Atlas", tasks=[{"title": "x", "section": "Later"}])
    assert agent("create_tasks", project="Atlas", create_missing_sections=True, tasks=[{"title": "x", "section": "Later"}])["created"][0]["section"] == "Later"


def test_views(agent, atlas):
    from theself.timeutil import today as today_in, zone
    from datetime import timedelta
    today = today_in(zone(None))  # the user has no time zone: the default
    agent("create_tasks", tasks=[
        {"title": "in inbox"},
        {"title": "today", "due_date": today.isoformat(), "priority": 1},
        {"title": "late", "due_date": (today - timedelta(days=2)).isoformat()},
        {"title": "next week", "due_date": (today + timedelta(days=7)).isoformat(), "labels": ["bug"]},
    ])
    agent("create_tasks", project="Atlas", tasks=[{"title": "in project"}])

    def titles(**arguments) -> list[str]:
        answer = agent("list_tasks", **arguments)
        assert answer["total"] == answer["shown"] == len(answer["tasks"])
        return sorted(task["title"] for task in answer["tasks"])

    assert titles(view="inbox") == ["in inbox", "late", "next week", "today"]
    assert titles(view="today") == ["today"]
    assert titles(view="overdue") == ["late"]
    assert titles(view="upcoming") == ["next week"]
    assert titles(view="no_date") == ["in inbox", "in project"]
    assert titles(priority=1) == ["today"] and titles(label="bug") == ["next week"]
    assert len(titles()) == 5
    assert titles(updated_since="2999-01-01T00:00:00Z") == []
    paged = agent("list_tasks", limit=2, offset=4)
    assert (paged["total"], paged["shown"], paged["offset"]) == (5, 1, 4)
    assert agent("list_tasks", view="inbox")["tasks"][0]["project"] == "Inbox"


def test_names_that_fit_several_things_are_not_guessed(served, db, agent, atlas):
    from theself.models import Project
    parent = served.post(f"{API}/projects", json={"name": "Web"}, headers=atlas["headers"]).json()["id"]
    other = served.post(f"{API}/projects", json={"name": "docs"}, headers=atlas["headers"]).json()["id"]
    # The API no longer lets a space have two projects of one name; rows from before that, or
    # written past the API, must still not be guessed between
    db.add(Project(name="Docs", parent_id=parent, position=0))
    db.commit()

    with pytest.raises(Refused) as refused:
        agent("get_project_board", project="Docs")
    assert "Several projects are named 'Docs'" in str(refused.value) and "in 'Web'" in str(refused.value) and other in str(refused.value)
    assert agent("get_project_board", project=other)["project"]["name"] == "docs"
    with pytest.raises(Refused, match="No project 'Nope'. Available: .*'Atlas'"):
        agent("get_project_board", project="Nope")


def test_board_with_subprojects(served, agent, atlas):
    child = served.post(f"{API}/projects", json={"name": "Atlas docs", "parent_id": atlas["id"]}, headers=atlas["headers"]).json()["id"]
    agent("create_tasks", project="Atlas", tasks=[{"title": "own"}])
    agent("create_tasks", project=child, tasks=[{"title": "of the child"}])
    agent("create_tasks", tasks=[{"title": "elsewhere"}])

    alone = agent("get_project_board", project="Atlas")
    assert alone["total"] == 1 and "subprojects" not in alone
    both = agent("get_project_board", project="Atlas", include_subprojects=True)
    assert both["total"] == 2 and [task["title"] for task in both["no_section"]] == ["own"]
    assert [(task["title"], task["project"]) for task in both["subprojects"]] == [("of the child", "Atlas docs")]


def test_read_only_access_reads_and_is_told_why_it_cannot_write(agent, atlas):
    [task] = agent("create_tasks", project="Atlas", tasks=[{"title": "T"}])["created"]
    reader = agent.connect(write=False)

    assert reader("get_workspace_overview")["access"]["rights"] == "read"
    assert reader("get_project_board", project="Atlas")["total"] == 1
    assert reader("get_task", task_ids=[task["id"]])["tasks"][0]["title"] == "T"
    for tool, arguments in (
        ("create_tasks", {"tasks": [{"title": "x"}]}),
        ("update_task", {"task_id": task["id"], "priority": 1}),
        ("add_comment", {"task_id": task["id"], "body": "x"}),
        ("complete_task", {"task_id": task["id"]}),
        ("move_task", {"task_id": task["id"], "section": "Done"}),
        ("manage_sections", {"action": "create", "project": "Atlas", "name": "x"}),
        ("delete_task", {"task_id": task["id"]}),
    ):
        with pytest.raises(Refused, match="Not allowed: This access is read-only"):
            reader(tool, **arguments)


def test_delete_needs_the_right_and_restore_brings_back(agent, atlas):
    [task] = agent("create_tasks", project="Atlas", tasks=[{"title": "T"}])["created"]
    with pytest.raises(Refused, match="Not allowed: This access cannot delete"):
        agent("delete_task", task_id=task["id"])
    deleter = agent.connect(delete=True)
    assert deleter("delete_task", task_id=task["id"]) == {"id": task["id"], "deleted": True}
    assert agent("get_task", task_ids=[task["id"]])["tasks"][0]["deleted"] is True
    with pytest.raises(Refused, match="Task not found"):
        agent("add_comment", task_id=task["id"], body="x")
    restored = agent("restore_task", task_id=task["id"])
    assert "deleted" not in restored and restored["project"] == "Atlas"
    assert agent("reopen_task", task_id=agent("complete_task", task_id=task["id"])["id"])["completed"] is False


def test_access_to_several_spaces_must_name_the_space(served, agent, atlas, me):
    everywhere = agent.connect(space_id=None)
    with pytest.raises(Refused) as refused:
        everywhere("get_project_board", project="Atlas")
    assert "pass `space`" in str(refused.value) and "'Northwind'" in str(refused.value) and "'Personal'" in str(refused.value)
    assert everywhere("get_project_board", project="Atlas", space="northwind")["project"]["name"] == "Atlas"
    assert [space["name"] for space in everywhere("get_workspace_overview")["spaces"]] == ["Personal", "Northwind"]
    everywhere("create_tasks", space="Personal", tasks=[{"title": "mine"}])
    assert everywhere("list_tasks", space="Personal", view="inbox")["tasks"][0]["title"] == "mine"
    with pytest.raises(Refused, match="No space 'Nope'"):
        everywhere("list_tasks", space="Nope")


def test_reading_needs_no_choice_of_a_space(served, agent, atlas, me):
    """"What do I have today?" is asked of every space at once: one call, each task saying where it is."""
    from theself.timeutil import today as today_in, zone
    today = today_in(zone(None)).isoformat()
    everywhere = agent.connect(space_id=None)
    everywhere("create_tasks", space="Personal", tasks=[{"title": "call the dentist", "due_date": today}])
    everywhere("create_tasks", space="Northwind", project="Atlas", tasks=[{"title": "ship the release", "due_date": today, "description": "dentist is not here"}])

    # (In these tests every space is one SQLite database, so each space lists both tasks: what is
    # checked here is that all spaces are read in one call and each task names its space.)
    listed = everywhere("list_tasks", view="today")
    assert listed["total"] == listed["shown"] == len(listed["tasks"])
    assert {task["title"] for task in listed["tasks"]} == {"call the dentist", "ship the release"}
    assert {task["space"] for task in listed["tasks"]} == {"Personal", "Northwind"}
    assert everywhere("list_tasks", view="today", limit=1)["shown"] == 1
    found = everywhere("search_tasks", query="dentist")
    assert {task["space"] for task in found["tasks"]} == {"Personal", "Northwind"}

    # what works in one space says so, with the spaces to choose from
    for arguments in ({"offset": 1}, {"label": "bug"}, {"exclude_label": "bug"}):
        with pytest.raises(Refused, match="pass `space`. Spaces: 'Personal', 'Northwind'"):
            everywhere("list_tasks", **arguments)
    with pytest.raises(Refused, match="pass `space` with `project`"):
        everywhere("search_tasks", query="x", project="Atlas")
    assert everywhere("list_tasks", space="Northwind", offset=0)["tasks"][0].get("space") is None
    # changing something still needs the space; and an access for one space never sees the field
    with pytest.raises(Refused, match="pass `space`"):
        everywhere("create_tasks", tasks=[{"title": "x"}])
    # an access for one space does not need it, and cannot name another
    assert all("space" not in task for task in agent("list_tasks")["tasks"])
    with pytest.raises(Refused, match="No space 'Personal'. Available: 'Northwind'"):
        agent("list_tasks", space="Personal")


def test_wrong_arguments_are_explained(agent, atlas):
    with pytest.raises(Refused, match="at least 1 item"):
        agent("get_task", task_ids=[])
    with pytest.raises(Refused, match="at most 25 items"):
        agent("create_tasks", tasks=[{"title": "x"}] * 26)
    with pytest.raises(Refused, match="due_date"):
        agent("create_tasks", tasks=[{"title": "x", "due_date": "tomorrow"}])
    # the limits are the ones of the API: what a tool takes is not refused a step later
    task = agent("create_tasks", tasks=[{"title": "long", "duration": 60_000}])["created"][0]["id"]
    with pytest.raises(Refused, match="less than or equal to 60000"):
        agent("update_task", task_id=task, duration=60_001)
    with pytest.raises(Refused, match="less than or equal to 60000"):
        agent("create_tasks", tasks=[{"title": "x", "duration": 60_001}])
    with pytest.raises(Refused, match="Task not found"):
        agent("update_task", task_id="nope", priority=1)


def test_board_of_fifty_tasks_stays_small(served, agent, atlas):
    for start in (0, 25):
        agent("create_tasks", project="Atlas", tasks=[{
            "title": f"Task number {start + index} with a title of ordinary length",
            "description": "A description that goes on for a while. " * 20, "section": "Backlog", "priority": 3, "labels": ["bug"],
        } for index in range(25)])
    board = agent("get_project_board", project="Atlas")
    assert board["shown"] == 50
    # under 400 characters a task; the same fifty from GET /tasks are four times that
    assert agent.size < 19_000, agent.size
    full = len(served.get(f"{API}/tasks?project_id={atlas['id']}", headers=atlas["headers"]).text)
    assert full > 4 * agent.size, (full, agent.size)


# --- found in review ---------------------------------------------------------------

def test_an_id_that_is_a_path_reaches_nothing(served, agent, atlas):
    """A task id is put into the address of a REST request. "../projects/<id>" there would delete a project."""
    deleter = agent.connect(delete=True)
    for tool, arguments in (
        ("delete_task", {"task_id": f"../projects/{atlas['id']}"}),
        ("delete_task", {"task_id": f"x/../../projects/{atlas['id']}"}),
        ("restore_task", {"task_id": "a?deleted=1"}),
        ("get_task", {"task_ids": ["../../spaces"]}),
        ("add_comment", {"task_id": "..", "body": "x"}),
    ):
        with pytest.raises(Refused):
            deleter(tool, **arguments)
    assert served.get(f"{API}/projects/{atlas['id']}", headers=atlas["headers"]).status_code == 200


def test_create_takes_a_section_by_its_id(served, db, agent, atlas):
    from theself.models import Section
    db.add(Section(name="backlog", project_id=atlas["id"], position=9))  # past the API, which refuses a second one
    db.commit()
    with pytest.raises(Refused, match="Several sections are named"):
        agent("create_tasks", project="Atlas", tasks=[{"title": "x", "section": "Backlog"}])
    # the advice of that error, "use an id", works
    [created] = agent("create_tasks", project="Atlas", create_missing_sections=True, tasks=[
        {"title": "x", "section": atlas["sections"]["Backlog"]},
    ])["created"]
    assert created["section"] == "Backlog"
    assert len(served.get(f"{API}/sections?project_id={atlas['id']}", headers=atlas["headers"]).json()) == 4


def test_empty_key_is_refused_not_dropped(agent, atlas):
    for tool, arguments in (
        ("create_tasks", {"tasks": [{"title": "x"}]}),
        ("add_comment", {"task_id": "00000000-0000-0000-0000-000000000000", "body": "x"}),
        ("complete_task", {"task_id": "00000000-0000-0000-0000-000000000000"}),
    ):
        with pytest.raises(Refused, match="Idempotency-Key must be"):
            agent(tool, idempotency_key="", **arguments)
    assert agent("list_tasks")["total"] == 0


def test_repeat_after_a_rename_says_what_to_check(served, agent, atlas):
    """The first call went through, its answer was lost, and the label it named was renamed before the repeat."""
    arguments = dict(project="Atlas", idempotency_key="k", tasks=[{"title": "x", "labels": ["bug"]}])
    agent("create_tasks", **arguments)
    [label] = served.get(f"{API}/labels", headers=atlas["headers"]).json()
    served.patch(f"{API}/labels/{label['id']}", json={"name": "defect"}, headers=atlas["headers"])

    with pytest.raises(Refused) as refused:
        agent("create_tasks", **arguments)
    assert "No label 'bug'" in str(refused.value) and "may already have gone through" in str(refused.value)
    assert agent("list_tasks")["total"] == 1
    # without a key it is an ordinary mistake
    with pytest.raises(Refused) as plain:
        agent("create_tasks", project="Atlas", tasks=[{"title": "y", "labels": ["bug"]}])
    assert "gone through" not in str(plain.value)


def test_move_by_position_does_not_undo_a_move_made_meanwhile(served, agent, atlas, monkeypatch):
    """The tool reads where the task is and then moves it there, to a new place. Someone moves it in between."""
    from theself.mcp_server import api as mcp_api
    other = served.post(f"{API}/projects", json={"name": "Other"}, headers=atlas["headers"]).json()["id"]
    [task] = agent("create_tasks", project="Atlas", tasks=[{"title": "T", "section": "Backlog"}])["created"]
    real, interfered = mcp_api.Api.call, []

    async def call(self, method, path, **kwargs):
        if method == "POST" and path.endswith("/move") and not interfered:
            interfered.append(True)
            # another request gets in between the tool's reading and its move
            await real(self, "PATCH", f"/tasks/{task['id']}", json={"project_id": other})
        return await real(self, method, path, **kwargs)
    monkeypatch.setattr(mcp_api.Api, "call", call)

    moved = agent("move_task", task_id=task["id"], position="top")
    assert interfered and moved["project"] == "Other" and "section" not in moved


def test_rest_move_can_be_conditional(served, agent, atlas):
    [task] = agent("create_tasks", project="Atlas", tasks=[{"title": "T"}])["created"]
    body = {"project_id": atlas["id"], "section_id": None, "index": 0}
    stale = served.post(f"{API}/tasks/{task['id']}/move", json={**body, "expected_version": 7}, headers=atlas["headers"])
    assert stale.status_code == 409 and stale.json()["detail"]["task"]["version"] == 1
    assert served.post(f"{API}/tasks/{task['id']}/move", json={**body, "expected_version": 1}, headers=atlas["headers"]).json()["version"] == 2
    assert served.post(f"{API}/tasks/{task['id']}/move", json=body, headers=atlas["headers"]).json()["version"] == 3


def test_reorder_reads_the_sections_once(served, agent, atlas, monkeypatch):
    from theself.mcp_server import api as mcp_api
    real, reads = mcp_api.Api.call, []

    async def call(self, method, path, **kwargs):
        if method == "GET" and path == "/sections":
            reads.append(path)
        return await real(self, method, path, **kwargs)
    monkeypatch.setattr(mcp_api.Api, "call", call)
    agent("manage_sections", action="reorder", project="Atlas", order=["Done", "Backlog", "In progress"])
    assert len(reads) == 2  # the order is resolved from one reading; the second is the answer


MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
          "io.modelcontextprotocol/clientCapabilities": {}}


def test_no_request_is_kept_open_for_events(served, agent):
    """`subscriptions/listen` is answered and over, not held: a held request keeps a restart waiting for it.

    (If the server served it, this test would not fail but hang: the answer would be a stream without an end.)
    """
    headers = {**ACCEPT, "Authorization": f"Bearer {agent.token}", "MCP-Protocol-Version": "2026-07-28"}
    refused = served.post("/mcp", headers={**headers, "Mcp-Method": "subscriptions/listen"}, json={
        "jsonrpc": "2.0", "id": 7, "method": "subscriptions/listen",
        "params": {"_meta": MODERN, "notifications": {"toolsListChanged": True}},
    })
    assert "text/event-stream" not in refused.headers.get("content-type", "")
    assert refused.json()["error"]["code"] == -32601  # method not found
    # and the server does not say it would tell of changes
    discovered = served.post("/mcp", headers={**headers, "Mcp-Method": "server/discover"}, json={
        "jsonrpc": "2.0", "id": 8, "method": "server/discover", "params": {"_meta": MODERN},
    }).json()["result"]
    assert not (discovered["capabilities"].get("tools") or {}).get("listChanged")
    # a tool is still called as before, by a client of this revision too
    called = served.post("/mcp", headers={**headers, "Mcp-Method": "tools/call", "Mcp-Name": "get_workspace_overview"}, json={
        "jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"_meta": MODERN, "name": "get_workspace_overview", "arguments": {}},
    })
    assert called.status_code == 200 and not called.json()["result"].get("isError")


def test_no_event_stream_is_offered(served, agent):
    """`GET /mcp` would be held open for messages this stateless server never sends, and a request
    that never ends keeps a restart waiting. It is refused, with or without a token."""
    for headers in ({}, {"Authorization": f"Bearer {agent.token}", "Accept": "text/event-stream"}):
        response = served.get("/mcp", headers=headers)
        assert response.status_code == 405 and response.headers["allow"] == "POST"
    assert agent("list_tasks")["total"] == 0


def test_today_is_the_day_of_the_owner_of_the_access(served, agent, me):
    """An agent's "today" is its owner's: the time zone of the person, not of the server."""
    from datetime import timedelta
    from theself.timeutil import today as today_in, zone
    for zone_name in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):  # UTC+14 and UTC-11: never the same day
        assert served.patch(f"{API}/auth/me", json={"timezone": zone_name}, headers=me).status_code == 200
        day = today_in(zone(zone_name))
        title = f"due in {zone_name}"
        agent("create_tasks", tasks=[{"title": title, "due_date": day.isoformat()}])
        listed = [task["title"] for task in agent("list_tasks", view="today")["tasks"]]
        assert title in listed
        upcoming = [task["title"] for task in agent("list_tasks", view="upcoming")["tasks"]]
        assert title not in upcoming
        agent("create_tasks", tasks=[{"title": f"tomorrow in {zone_name}", "due_date": (day + timedelta(days=1)).isoformat()}])
        assert f"tomorrow in {zone_name}" in [task["title"] for task in agent("list_tasks", view="upcoming")["tasks"]]
