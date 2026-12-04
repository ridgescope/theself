"""Reading and creating tasks in bulk: compact lists with pages, filters, search, batches, repeated requests."""
from datetime import timedelta

import pytest

from theself import idempotency
from theself.models import IdempotencyKey, Section, Task
from theself.timeutil import utcnow

API = "/api/v1"


def make(client, **fields) -> dict:
    response = client.post(f"{API}/tasks", json={"title": "T", **fields})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def project(client) -> str:
    return client.post(f"{API}/projects", json={"name": "P"}).json()["id"]


def titles(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [task["title"] for task in response.json()]


def test_tasks_without_a_label(client, project):
    gpu = client.post(f"{API}/labels", json={"name": "gpu", "color": "#7c3aed"}).json()["id"]
    bug = client.post(f"{API}/labels", json={"name": "bug", "color": "#e11d48"}).json()["id"]
    make(client, title="plain", project_id=project)
    make(client, title="needs gpu", project_id=project, label_ids=[gpu])
    make(client, title="bug on gpu", project_id=project, label_ids=[gpu, bug])
    make(client, title="bug", project_id=project, label_ids=[bug])
    make(client, title="elsewhere", label_ids=[bug])

    def found(**params) -> list[str]:
        return sorted(titles(client.get(f"{API}/tasks/summary", params=params)))

    # a task with no labels at all is one without this label
    assert found(exclude_label_id=gpu) == ["bug", "elsewhere", "plain"]
    assert found(exclude_label_id=gpu, project_id=project) == ["bug", "plain"]
    # with one and without the other
    assert found(label_id=bug, exclude_label_id=gpu) == ["bug", "elsewhere"]
    assert found(label_id=gpu, exclude_label_id=bug) == ["needs gpu"]
    assert found(label_id=gpu, exclude_label_id=gpu) == []
    # an id that is no label excludes nothing; the count of the page is the count of the filtered list
    assert len(found(exclude_label_id="nope")) == 5
    page = client.get(f"{API}/tasks/summary", params={"exclude_label_id": gpu, "limit": 1})
    assert page.headers["X-Total-Count"] == "3" and len(page.json()) == 1
    # the full listing takes it too
    assert sorted(titles(client.get(f"{API}/tasks", params={"exclude_label_id": gpu, "project_id": project}))) == ["bug", "plain"]


# --- the same change for several tasks ----------------------------------------------

def test_batch_update_reschedules_several_tasks_at_once(client, db, project):
    label = client.post(f"{API}/labels", json={"name": "later", "color": "#000000"}).json()["id"]
    ids = [make(client, title=title, project_id=project, due_date="2026-12-01", priority=2)["id"] for title in "abc"]
    client.post(f"{API}/tasks/{ids[0]}/comments", json={"body": "a note"})
    other = make(client, title="untouched", due_date="2026-12-01")

    changed = client.post(f"{API}/tasks/batch-update", json={
        "task_ids": [ids[2], ids[0]], "due_date": "2026-12-15", "labels_add": [label],
    })
    assert changed.status_code == 200, changed.text
    # in the order given; only what was sent changed; each is a new version
    assert [(task["title"], task["due_date"], task["priority"], task["version"]) for task in changed.json()] == [
        ("c", "2026-12-15", 2, 2), ("a", "2026-12-15", 2, 2),
    ]
    # the answer is the tasks as any other answer gives them, comments counted
    assert [task["comment_count"] for task in changed.json()] == [0, 1]
    assert [[label["name"] for label in task["labels"]] for task in changed.json()] == [["later"], ["later"]]
    assert client.get(f"{API}/tasks/{ids[1]}").json()["due_date"] == "2026-12-01"
    assert client.get(f"{API}/tasks/{other['id']}").json()["version"] == 1
    # they are listed where their new date puts them
    assert sorted(titles(client.get(f"{API}/tasks?due_date=2026-12-15"))) == ["a", "c"]

    # the date removed, the priority removed, someday
    cleared = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids, "due_date": None, "priority": None}).json()
    assert {(task["due_date"], task["priority"], task["someday"]) for task in cleared} == {(None, None, False)}
    someday = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[:1], "someday": True}).json()
    assert (someday[0]["due_date"], someday[0]["someday"]) == (None, True)
    undone = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[:1], "labels_remove": [label]}).json()
    assert undone[0]["labels"] == []


def test_batch_update_is_all_or_nothing_and_names_the_task(client, db, project):
    ids = [make(client, title=title, due_date="2026-12-01")["id"] for title in "ab"]
    deleted = make(client, title="deleted")["id"]
    client.delete(f"{API}/tasks/{deleted}")

    for missing in ("no-such-task", deleted):
        refused = client.post(f"{API}/tasks/batch-update", json={"task_ids": [ids[0], missing, ids[1]], "due_date": "2026-12-15"})
        assert refused.status_code == 404
        assert (refused.json()["detail"]["index"], refused.json()["detail"]["task_id"]) == (1, missing)
    refused = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids, "labels_add": ["no-such-label"]})
    assert refused.status_code == 422 and refused.json()["detail"]["index"] == 0
    assert {client.get(f"{API}/tasks/{task_id}").json()["due_date"] for task_id in ids} == {"2026-12-01"}
    assert {client.get(f"{API}/tasks/{task_id}").json()["version"] for task_id in ids} == {1}


@pytest.mark.parametrize("body", [
    {"task_ids": []},
    {"task_ids": ["a"]},                                              # nothing to change
    {"task_ids": ["a", "a"], "priority": 1},                          # named twice
    {"task_ids": ["a"], "due_date": "2026-12-15", "someday": True},
    {"task_ids": ["a"], "title": "same for all"},                     # not a field of a batch... ignored, so nothing to change
    {"task_ids": [str(n) for n in range(51)], "priority": 1},
])
def test_batch_update_refuses_what_makes_no_sense(client, body):
    assert client.post(f"{API}/tasks/batch-update", json=body).status_code == 422


# --- several tasks moved, edited, put in order ----------------------------------------

def _sections(client, project: str, *names: str) -> list[str]:
    return [client.post(f"{API}/sections", json={"name": name, "project_id": project}).json()["id"] for name in names]


def _order(client, project: str) -> list[str]:
    """Titles of the open tasks of a project, in the order its page lists them."""
    positions = {row["task_id"]: row["position"] for row in client.get(
        f"{API}/tasks/positions", params={"context_type": "project", "context_key": project},
    ).json()}
    tasks = client.get(f"{API}/tasks/summary", params={"project_id": project, "completed": "false"}).json()
    return [task["title"] for task in sorted(tasks, key=lambda task: positions[task["id"]])]


def test_batch_update_moves_tasks_to_a_section_or_a_project(client, db, project):
    backlog, doing = _sections(client, project, "Backlog", "Doing")
    other = client.post(f"{API}/projects", json={"name": "Other"}).json()["id"]
    [review] = _sections(client, other, "Review")
    ids = [make(client, title=title, section_id=backlog)["id"] for title in "abc"]

    # to another section of their project: nothing else about them changes
    moved = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[:2], "section_id": doing}).json()
    assert [(task["title"], task["section_name"], task["project_id"]) for task in moved] == [("a", "Doing", project), ("b", "Doing", project)]
    # out of sections
    out = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[:1], "section_id": None}).json()
    assert (out[0]["section_id"], out[0]["project_id"]) == (None, project)
    # to another project, into a section of it, in the order given, after what is there
    make(client, title="already there", project_id=other)
    there = client.post(f"{API}/tasks/batch-update", json={"task_ids": [ids[2], ids[0]], "project_id": other, "section_id": review}).json()
    assert {(task["project_id"], task["section_name"]) for task in there} == {(other, "Review")}
    assert _order(client, other) == ["already there", "c", "a"]
    # to the Inbox
    inbox = client.post(f"{API}/tasks/batch-update", json={"task_ids": ids[1:2], "project_id": None}).json()
    assert (inbox[0]["project_id"], inbox[0]["section_id"]) == (None, None)


def test_section_alone_does_not_carry_tasks_of_another_project_along(client, project):
    [doing] = _sections(client, project, "Doing")
    other = client.post(f"{API}/projects", json={"name": "Other"}).json()["id"]
    here, elsewhere = make(client, project_id=project)["id"], make(client, project_id=other)["id"]
    refused = client.post(f"{API}/tasks/batch-update", json={"task_ids": [here, elsewhere], "section_id": doing})
    assert refused.status_code == 422
    assert (refused.json()["detail"]["index"], refused.json()["detail"]["task_id"]) == (1, elsewhere)
    assert client.get(f"{API}/tasks/{here}").json()["section_id"] is None
    # said outright, it is a move
    assert client.post(f"{API}/tasks/batch-update", json={"task_ids": [here, elsewhere], "project_id": project, "section_id": doing}).status_code == 200
    assert client.get(f"{API}/tasks/{elsewhere}").json()["project_id"] == project


def test_batch_edit_writes_texts_from_the_versions_they_were_read_at(client, db):
    a, b, c = (make(client, title=title, description="old") for title in "abc")
    edited = client.post(f"{API}/tasks/batch-edit", json={"tasks": [
        {"id": a["id"], "expected_version": 1, "title": "A"},
        {"id": b["id"], "expected_version": 1, "description": "new"},
    ]})
    assert edited.status_code == 200, edited.text
    assert [(task["title"], task["description"], task["version"]) for task in edited.json()] == [("A", "old", 2), ("b", "new", 2)]

    # one of three changed meanwhile: nothing is saved, and the answer says which, with the task as it is
    client.patch(f"{API}/tasks/{c['id']}", json={"title": "c, by somebody else"})
    refused = client.post(f"{API}/tasks/batch-edit", json={"tasks": [
        {"id": a["id"], "expected_version": 2, "title": "A again"},
        {"id": c["id"], "expected_version": 1, "title": "C"},
        {"id": b["id"], "expected_version": 1, "title": "B"},
    ]})
    assert refused.status_code == 409
    conflicts = refused.json()["detail"]["conflicts"]
    assert [(conflict["index"], conflict["task"]["title"], conflict["task"]["version"]) for conflict in conflicts] == [
        (1, "c, by somebody else", 2), (2, "b", 2),
    ]
    assert client.get(f"{API}/tasks/{a['id']}").json()["title"] == "A"

    assert client.post(f"{API}/tasks/batch-edit", json={"tasks": [{"id": "nope", "expected_version": 1, "title": "x"}]}).status_code == 404
    for body in (
        {"tasks": []}, {"tasks": [{"id": a["id"], "expected_version": 2}]}, {"tasks": [{"id": a["id"], "title": "x"}]},
        {"tasks": [{"id": a["id"], "expected_version": 2, "title": ""}]},
        {"tasks": [{"id": a["id"], "expected_version": 2, "title": "x"}, {"id": a["id"], "expected_version": 2, "title": "y"}]},
    ):
        assert client.post(f"{API}/tasks/batch-edit", json=body).status_code == 422, body


def test_arrange_puts_tasks_of_a_section_in_the_order_given(client, project):
    backlog, doing = _sections(client, project, "Backlog", "Doing")
    ids = {title: make(client, title=title, section_id=backlog)["id"] for title in "abcd"}
    other = make(client, title="in doing", section_id=doing)["id"]
    before = _order(client, project)
    assert sorted(before) == ["a", "b", "c", "d", "in doing"]

    arranged = client.post(f"{API}/tasks/arrange", json={"task_ids": [ids[title] for title in "dcba"]})
    assert arranged.status_code == 200, arranged.text
    assert [task["title"] for task in arranged.json()] == ["d", "c", "b", "a"]
    after = _order(client, project)
    # the task of the other section stands where it stood; no task changed its version
    assert after.index("in doing") == before.index("in doing") and [title for title in after if title != "in doing"] == ["d", "c", "b", "a"]
    assert client.get(f"{API}/tasks/{ids['a']}").json()["version"] == 1

    # some of them: they take the places they held among themselves, the others stay
    swapped = client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"], ids["d"]]}).json()
    assert [task["title"] for task in swapped] == ["a", "c", "b", "d"]

    refused = client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"], other]})
    assert refused.status_code == 422 and refused.json()["detail"]["index"] == 1
    client.post(f"{API}/tasks/{ids['b']}/complete")
    assert client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"], ids["b"]]}).status_code == 422
    assert client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"], "nope"]}).status_code == 404
    assert client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"]]}).status_code == 422
    assert client.post(f"{API}/tasks/arrange", json={"task_ids": [ids["a"], ids["a"]]}).status_code == 422


# --- compact lists -------------------------------------------------------------

def test_summary_has_no_description_but_says_what_is_there(client, project):
    section = client.post(f"{API}/sections", json={"name": "Doing", "project_id": project}).json()["id"]
    long = "First line.\n\nSecond   line. " + "word " * 60
    make(client, title="with", description=long, section_id=section)
    make(client, title="without", project_id=project)
    make(client, title="blank", description="  \n ", project_id=project)

    by_title = {task["title"]: task for task in client.get(f"{API}/tasks/summary?project_id={project}").json()}
    full = by_title["with"]
    assert "description" not in full and "created_by" not in full
    assert full["has_description"] is True
    assert full["description_preview"].startswith("First line. Second line. word") and full["description_preview"].endswith("…")
    assert len(full["description_preview"]) <= 141
    assert (full["section_name"], full["project_name"], full["version"]) == ("Doing", "P", 1)
    assert full["updated_by"]["type"] == "user"
    assert (by_title["without"]["has_description"], by_title["without"]["description_preview"]) == (False, None)
    assert (by_title["blank"]["has_description"], by_title["blank"]["description_preview"]) == (False, None)


def test_summary_pages_are_stable_and_counted(client, db, project):
    for index in range(7):
        make(client, title=f"t{index}", project_id=project)
    # the same moment for all: only the id is left to order by
    db.query(Task).update({"created_at": utcnow()})
    db.commit()

    seen = []
    for offset in (0, 3, 6, 9):
        page = client.get(f"{API}/tasks/summary?limit=3&offset={offset}")
        assert page.headers["X-Total-Count"] == "7"
        seen += [task["id"] for task in page.json()]
    assert len(seen) == len(set(seen)) == 7
    everything = client.get(f"{API}/tasks/summary")
    assert [task["id"] for task in everything.json()] == seen and everything.headers["X-Total-Count"] == "7"

    in_project = client.get(f"{API}/tasks/summary?project_id={project}&limit=2&offset=5")
    assert in_project.headers["X-Total-Count"] == "7" and titles(in_project) == ["t5", "t6"]
    assert client.get(f"{API}/tasks/summary?limit=0").status_code == 422
    assert client.get(f"{API}/tasks/summary?limit=501").status_code == 422


def test_pages_work_on_one_space_only(client):
    make(client)
    assert client.get(f"{API}/tasks/summary?offset=1", headers={"X-Space-Id": "all"}).status_code == 400
    limited = client.get(f"{API}/tasks/summary?limit=1", headers={"X-Space-Id": "all"})
    assert limited.status_code == 200 and len(limited.json()) == 1


def test_list_is_unchanged_and_takes_no_pages(client):
    make(client, description="d")
    [task] = client.get(f"{API}/tasks").json()
    assert task["description"] == "d" and "created_by" in task
    assert client.get(f"{API}/tasks?limit=1").status_code == 422


# --- filters -------------------------------------------------------------------

def test_new_filters(client, db, project):
    section = client.post(f"{API}/sections", json={"name": "S", "project_id": project}).json()["id"]
    child = client.post(f"{API}/projects", json={"name": "Child", "parent_id": project}).json()["id"]
    make(client, title="in section", section_id=section, priority=1)
    make(client, title="outside", project_id=project, priority=2)
    make(client, title="in child", project_id=child)
    make(client, title="inbox", priority=1)

    for path in ("/tasks", "/tasks/summary"):
        url = f"{API}{path}"
        assert titles(client.get(f"{url}?section_id={section}")) == ["in section"]
        assert sorted(titles(client.get(f"{url}?project_id={project}&section_id=none"))) == ["outside"]
        assert sorted(titles(client.get(f"{url}?priority=1"))) == ["in section", "inbox"]
        assert sorted(titles(client.get(f"{url}?priority=none"))) == ["in child"]
        assert sorted(titles(client.get(f"{url}?project_id={project}"))) == ["in section", "outside"]
        with_children = titles(client.get(f"{url}?project_id={project}&include_subprojects=true"))
        assert sorted(with_children) == ["in child", "in section", "outside"] and with_children[-1] == "in child"
        assert client.get(f"{url}?priority=5").status_code == 422
        assert client.get(f"{url}?include_subprojects=true").status_code == 422
        assert client.get(f"{url}?project_id=inbox&include_subprojects=true").status_code == 422

    db.query(Task).filter(Task.title != "inbox").update({"updated_at": utcnow() - timedelta(days=2)})
    db.commit()
    since = (utcnow() - timedelta(days=1)).isoformat()
    assert titles(client.get(f"{API}/tasks", params={"updated_since": since})) == ["inbox"]
    assert titles(client.get(f"{API}/tasks", params={"updated_since": since + "Z"})) == ["inbox"]
    assert titles(client.get(f"{API}/tasks", params={"updated_since": (utcnow() + timedelta(hours=3)).isoformat() + "+04:00"})) == ["inbox"]
    assert client.get(f"{API}/tasks?updated_since=yesterday").status_code == 422


@pytest.mark.parametrize("path", ["/tasks?projectid=x", "/tasks/summary?completed=false&status=open", "/search?q=x&project=y", "/search/summary?q=x&offset=1"])
def test_unknown_query_parameters_are_refused(client, path):
    response = client.get(f"{API}{path}")
    assert response.status_code == 422
    [error] = response.json()["detail"]
    unknown = path.split("?")[1].split("&")[-1].split("=")[0]
    assert error["loc"] == ["query", unknown]
    # the answer names what the request does take
    assert "project_id" in error["msg"] and unknown not in error["msg"].split(": ")[1].split(", ")


def test_every_filter_the_clients_send_is_still_taken(client):
    """The names the web app passes to `GET /tasks` (views and sidebar) and to `GET /search`."""
    query = ("project_id=inbox&label_id=x&due_date=2030-01-01&due_date_from=2030-01-01&due_date_to=2030-01-02"
             "&has_due_date=true&someday=false&overdue=true&completed=false&completed_today=true"
             "&completed_within_days=7&deleted=false")
    assert client.get(f"{API}/tasks?{query}").status_code == 200
    assert client.get(f"{API}/search?q=x").status_code == 200


# --- search --------------------------------------------------------------------

def test_search_reads_titles_and_descriptions(client, project):
    make(client, title="Deploy the API", project_id=project)
    make(client, title="Other", description="Remember to DEPLOY on Friday\nand tell the team " + "x " * 80)
    done = make(client, title="deployed before")
    client.post(f"{API}/tasks/{done['id']}/complete")
    make(client, title="unrelated", description="nothing")

    assert sorted(titles(client.get(f"{API}/search?q=deploy"))) == ["Deploy the API", "Other", "deployed before"]
    assert titles(client.get(f"{API}/search?q=deploy&project_id={project}")) == ["Deploy the API"]
    assert sorted(titles(client.get(f"{API}/search?q=deploy&project_id=inbox"))) == ["Other", "deployed before"]
    assert titles(client.get(f"{API}/search?q=deploy&completed=true")) == ["deployed before"]
    assert len(client.get(f"{API}/search?q=deploy&limit=2").json()) == 2
    assert client.get(f"{API}/search?q=deploy&limit=201").status_code == 422
    assert client.get(f"{API}/search").status_code == 422
    assert titles(client.get(f"{API}/search?q=nothing-like-it")) == []
    # a deleted task is not found
    client.delete(f"{API}/tasks/{done['id']}")
    assert sorted(titles(client.get(f"{API}/search?q=deploy"))) == ["Deploy the API", "Other"]
    # % and _ are text, in descriptions too
    make(client, title="percent", description="100% done_now")
    assert titles(client.get(f"{API}/search", params={"q": "100%"})) == ["percent"]
    assert titles(client.get(f"{API}/search", params={"q": "done_"})) == ["percent"]
    assert titles(client.get(f"{API}/search", params={"q": "1_0"})) == []


def test_search_summary_shows_where_it_matched(client):
    make(client, title="In the title: deploy")
    make(client, title="Other", description="x " * 100 + "Remember to DEPLOY\non Friday " + "y " * 100)
    by_title = {task["title"]: task for task in client.get(f"{API}/search/summary?q=deploy").json()}

    assert by_title["In the title: deploy"]["snippet"] is None
    snippet = by_title["Other"]["snippet"]
    assert "Remember to DEPLOY on Friday" in snippet and snippet.startswith("…") and snippet.endswith("…")
    assert len(snippet) < 140 and "description" not in by_title["Other"]


# --- batches -------------------------------------------------------------------

def test_batch_creates_tasks_in_order_with_sections_by_name(client, db, project):
    doing = client.post(f"{API}/sections", json={"name": "Doing", "project_id": project}).json()["id"]
    label = client.post(f"{API}/labels", json={"name": "l", "color": "#ff0000"}).json()["id"]

    response = client.post(f"{API}/tasks/batch", json={"project_id": project, "create_missing_sections": True, "tasks": [
        {"title": "a", "section": " doing ", "priority": 1, "label_ids": [label]},
        {"title": "b", "section": "Backlog", "description": "d"},
        {"title": "c", "section": "backlog"},
        {"title": "d", "section_id": doing, "due_date": "2030-01-01"},
        {"title": "e"},
    ]})
    assert response.status_code == 201, response.text
    created = response.json()
    assert [task["title"] for task in created] == ["a", "b", "c", "d", "e"]
    assert [task["section_name"] for task in created] == ["Doing", "Backlog", "Backlog", "Doing", None]
    assert {task["project_id"] for task in created} == {project} and created[0]["labels"][0]["id"] == label
    assert [(section.name, section.position) for section in db.query(Section).order_by(Section.position)] == [("Doing", 0), ("Backlog", 1)]
    # they are at the end of the project, in the order given
    assert titles(client.get(f"{API}/tasks?project_id={project}")) == ["a", "b", "c", "d", "e"]
    positions = client.get(f"{API}/tasks/positions?context_type=project&context_key={project}").json()
    assert [row["position"] for row in positions] == [0, 1, 2, 3, 4]


def test_batch_into_the_inbox(client):
    response = client.post(f"{API}/tasks/batch", json={"tasks": [{"title": "a"}, {"title": "b"}]})
    assert response.status_code == 201 and [task["project_id"] for task in response.json()] == [None, None]
    refused = client.post(f"{API}/tasks/batch", json={"create_missing_sections": True, "tasks": [{"title": "a", "section": "S"}]})
    assert refused.status_code == 422 and "Inbox" in refused.json()["detail"]["message"]


@pytest.mark.parametrize("bad, status, says", [
    ({"title": "x", "section": "Nope"}, 422, "no section named"),
    ({"title": "x", "section": "Twice"}, 422, "Several sections"),
    ({"title": "x", "section_id": "not-of-this-project"}, 422, "not in this project"),
    ({"title": "x", "label_ids": ["nope"]}, 422, "Unknown labels"),
])
def test_batch_is_all_or_nothing_and_names_the_item(client, db, project, bad, status, says):
    # two of one name cannot be made through the API any more; such rows may exist from before
    db.add_all([Section(name="Twice", project_id=project, position=index) for index in range(2)])
    db.commit()
    response = client.post(f"{API}/tasks/batch", json={"project_id": project, "tasks": [{"title": "good"}, bad]})
    assert response.status_code == status
    detail = response.json()["detail"]
    assert detail["index"] == 1 and says in detail["message"] and detail["message"].startswith("tasks[1]: ")
    if "section" in bad:
        assert {section["name"] for section in detail["sections"]} == {"Twice"}
    assert db.query(Task).count() == 0


def test_batch_that_fails_creates_no_sections_either(client, db, project):
    response = client.post(f"{API}/tasks/batch", json={"project_id": project, "create_missing_sections": True, "tasks": [
        {"title": "a", "section": "New"}, {"title": "b", "label_ids": ["nope"]},
    ]})
    assert response.status_code == 422
    assert db.query(Task).count() == 0 and db.query(Section).count() == 0


def test_batch_limits(client, project):
    assert client.post(f"{API}/tasks/batch", json={"tasks": []}).status_code == 422
    assert client.post(f"{API}/tasks/batch", json={"tasks": [{"title": "x"}] * 51}).status_code == 422
    assert client.post(f"{API}/tasks/batch", json={"tasks": [{"title": "x"}] * 50}).status_code == 201
    assert client.post(f"{API}/tasks/batch", json={"project_id": "nope", "tasks": [{"title": "x"}]}).status_code == 404
    both = client.post(f"{API}/tasks/batch", json={"project_id": project, "tasks": [{"title": "x", "section": "A", "section_id": "b"}]})
    assert both.status_code == 422


# --- repeated requests ---------------------------------------------------------

def test_repeat_with_the_same_key_creates_once(client, db):
    headers = {"Idempotency-Key": "k1"}
    first = client.post(f"{API}/tasks", json={"title": "once", "priority": 2}, headers=headers)
    again = client.post(f"{API}/tasks", json={"priority": 2, "title": "once"}, headers=headers)

    assert first.status_code == again.status_code == 201
    assert first.json() == again.json() and first.json()["title"] == "once"
    assert "Idempotent-Replayed" not in first.headers and again.headers["Idempotent-Replayed"] == "true"
    assert db.query(Task).count() == 1


def test_key_reused_for_something_else_is_refused(client, db):
    headers = {"Idempotency-Key": "k1"}
    client.post(f"{API}/tasks", json={"title": "once"}, headers=headers)
    assert client.post(f"{API}/tasks", json={"title": "other"}, headers=headers).status_code == 422
    assert client.post(f"{API}/tasks/batch", json={"tasks": [{"title": "once"}]}, headers=headers).status_code == 422
    assert db.query(Task).count() == 1


def test_batch_with_a_key(client, db):
    body = {"tasks": [{"title": "a"}, {"title": "b"}]}
    first = client.post(f"{API}/tasks/batch", json=body, headers={"Idempotency-Key": "b1"})
    again = client.post(f"{API}/tasks/batch", json=body, headers={"Idempotency-Key": "b1"})
    assert first.json() == again.json() and db.query(Task).count() == 2


def test_failed_request_does_not_use_up_its_key(client, db):
    headers = {"Idempotency-Key": "k1"}
    assert client.post(f"{API}/tasks", json={"title": "x", "label_ids": ["nope"]}, headers=headers).status_code == 422
    assert db.query(IdempotencyKey).count() == 0
    assert client.post(f"{API}/tasks", json={"title": "x"}, headers=headers).status_code == 201


def test_key_belongs_to_who_made_the_request(client, db, as_user):
    from conftest import add_user
    add_user("other@example.com")
    client.post(f"{API}/tasks", json={"title": "mine"}, headers={"Idempotency-Key": "same"})
    as_user("other@example.com")
    theirs = client.post(f"{API}/tasks", json={"title": "theirs"}, headers={"Idempotency-Key": "same"})
    assert theirs.status_code == 201 and theirs.json()["title"] == "theirs"


def test_key_must_be_reasonable(client):
    assert client.post(f"{API}/tasks", json={"title": "x"}, headers={"Idempotency-Key": "k" * 256}).status_code == 422
    assert client.post(f"{API}/tasks", json={"title": "x"}, headers={"Idempotency-Key": ""}).status_code == 422


def test_keys_are_forgotten_after_a_day(client, db):
    client.post(f"{API}/tasks", json={"title": "old"}, headers={"Idempotency-Key": "old"})
    client.post(f"{API}/tasks", json={"title": "new"}, headers={"Idempotency-Key": "new"})
    db.query(IdempotencyKey).filter(IdempotencyKey.key == "old").update({"created_at": utcnow() - timedelta(days=1, minutes=1)})
    db.commit()

    assert idempotency.purge(db) == 1
    db.commit()
    assert [row.key for row in db.query(IdempotencyKey)] == ["new"]
    # the forgotten key creates again
    assert client.post(f"{API}/tasks", json={"title": "old"}, headers={"Idempotency-Key": "old"}).status_code == 201
    assert db.query(Task).filter(Task.title == "old").count() == 2


# --- sections ------------------------------------------------------------------

def test_sections_are_reordered_as_a_whole(client, project):
    ids = [client.post(f"{API}/sections", json={"name": name, "project_id": project}).json()["id"] for name in "abc"]
    response = client.post(f"{API}/sections/reorder", json={"project_id": project, "section_ids": [ids[2], ids[0], ids[1]]})
    assert response.status_code == 200 and [section["name"] for section in response.json()] == ["c", "a", "b"]
    assert [section["name"] for section in client.get(f"{API}/sections?project_id={project}").json()] == ["c", "a", "b"]

    for wrong in ([ids[0], ids[1]], [ids[0], ids[1], ids[1]], ids + ["nope"]):
        refused = client.post(f"{API}/sections/reorder", json={"project_id": project, "section_ids": wrong})
        assert refused.status_code == 422 and len(refused.json()["detail"]["sections"]) == 3
    assert client.post(f"{API}/sections/reorder", json={"project_id": "nope", "section_ids": []}).status_code == 404
