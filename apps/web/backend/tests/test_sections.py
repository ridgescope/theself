def _project(client, name="P"):
    return client.post("/api/v1/projects", json={"name": name}).json()["id"]


def _section(client, project_id, name="S"):
    response = client.post("/api/v1/sections", json={"name": name, "project_id": project_id})
    assert response.status_code == 201
    return response.json()["id"]


def _task(client, title, **fields):
    response = client.post("/api/v1/tasks", json={"title": title, **fields})
    assert response.status_code == 201
    return response.json()["id"]


def _layout(client, project_id):
    """[(title, section_id)] of the project's tasks in list order."""
    key = project_id or "inbox"
    return [(t["title"], t["section_id"]) for t in client.get("/api/v1/tasks", params={"project_id": key}).json()]


def _move(client, task_id, project_id, section_id, index):
    return client.post(f"/api/v1/tasks/{task_id}/move", json={"project_id": project_id, "section_id": section_id, "index": index})


def test_create_and_list_sections(client):
    p = _project(client)
    other = _project(client, "Other")
    a = _section(client, p, "A")
    b = _section(client, p, "B")
    _section(client, other, "X")

    sections = client.get("/api/v1/sections", params={"project_id": p}).json()
    assert [(s["id"], s["name"], s["position"], s["collapsed"]) for s in sections] == [(a, "A", 0, False), (b, "B", 1, False)]
    assert len(client.get("/api/v1/sections").json()) == 3


def test_create_section_validation(client):
    assert client.post("/api/v1/sections", json={"name": "S", "project_id": "nonexistent"}).status_code == 404
    assert client.post("/api/v1/sections", json={"name": "", "project_id": _project(client)}).status_code == 422


def test_rename_and_collapse_section(client):
    s = _section(client, _project(client))
    assert client.patch(f"/api/v1/sections/{s}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    data = client.patch(f"/api/v1/sections/{s}", json={"collapsed": True}).json()
    assert (data["name"], data["collapsed"]) == ("Renamed", True)
    assert client.patch("/api/v1/sections/nonexistent", json={"name": "x"}).status_code == 404


def test_task_created_in_section_gets_its_project(client):
    p = _project(client)
    s = _section(client, p)
    task = client.post("/api/v1/tasks", json={"title": "t", "section_id": s}).json()
    assert (task["project_id"], task["section_id"]) == (p, s)

    other = _project(client, "Other")
    assert client.post("/api/v1/tasks", json={"title": "t", "section_id": s, "project_id": other}).status_code == 422
    assert client.post("/api/v1/tasks", json={"title": "t", "section_id": "nonexistent"}).status_code == 404


def test_update_task_section_and_project(client):
    p = _project(client)
    other = _project(client, "Other")
    s = _section(client, p)
    t = _task(client, "t")

    # Choosing a section moves the task into the section's project
    data = client.patch(f"/api/v1/tasks/{t}", json={"section_id": s}).json()
    assert (data["project_id"], data["section_id"]) == (p, s)
    assert _layout(client, p) == [("t", s)]
    assert _layout(client, None) == []

    # Unrelated updates keep the section
    assert client.patch(f"/api/v1/tasks/{t}", json={"title": "renamed"}).json()["section_id"] == s
    assert client.patch(f"/api/v1/tasks/{t}", json={"project_id": p}).json()["section_id"] == s

    # Another project takes the task out of the section
    data = client.patch(f"/api/v1/tasks/{t}", json={"project_id": other}).json()
    assert (data["project_id"], data["section_id"]) == (other, None)

    assert client.patch(f"/api/v1/tasks/{t}", json={"section_id": s, "project_id": other}).status_code == 422
    data = client.patch(f"/api/v1/tasks/{t}", json={"section_id": s}).json()
    assert client.patch(f"/api/v1/tasks/{t}", json={"section_id": None}).json()["section_id"] is None
    assert client.get(f"/api/v1/tasks/{t}").json()["project_id"] == p


def test_delete_section_deletes_its_tasks(client):
    p = _project(client)
    s = _section(client, p)
    kept = _task(client, "kept", project_id=p)
    gone = _task(client, "gone", section_id=s)

    # what happens to the tasks is one of two things
    assert client.delete(f"/api/v1/sections/{s}?tasks=burn").status_code == 422
    assert client.delete(f"/api/v1/sections/{s}").status_code == 204

    assert client.get("/api/v1/sections", params={"project_id": p}).json() == []
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"project_id": p}).json()] == [kept]
    assert [t["id"] for t in client.get("/api/v1/tasks", params={"deleted": "true"}).json()] == [gone]


def test_delete_project_deletes_its_sections(client):
    p = _project(client)
    other = _project(client, "Other")
    s = _section(client, p)
    kept = _section(client, other)
    _task(client, "t", section_id=s)

    assert client.delete(f"/api/v1/projects/{p}").status_code == 204
    assert [x["id"] for x in client.get("/api/v1/sections").json()] == [kept]


def test_move_reorders_within_a_project(client):
    p = _project(client)
    a = _task(client, "a", project_id=p)
    _task(client, "b", project_id=p)
    c = _task(client, "c", project_id=p)

    assert _move(client, c, p, None, 0).status_code == 200
    assert _layout(client, p) == [("c", None), ("a", None), ("b", None)]
    _move(client, c, p, None, 1)
    assert _layout(client, p) == [("a", None), ("c", None), ("b", None)]
    _move(client, a, p, None, 99)
    assert _layout(client, p) == [("c", None), ("b", None), ("a", None)]


def test_move_into_and_between_sections(client):
    p = _project(client)
    s1 = _section(client, p, "S1")
    s2 = _section(client, p, "S2")
    a = _task(client, "a", project_id=p)
    _task(client, "b", project_id=p)
    x = _task(client, "x", section_id=s1)
    y = _task(client, "y", section_id=s1)

    def in_section(section_id):
        return [title for title, section in _layout(client, p) if section == section_id]

    # into an empty section
    assert _move(client, a, p, s2, 0).json()["section_id"] == s2
    assert (in_section(None), in_section(s1), in_section(s2)) == (["b"], ["x", "y"], ["a"])

    # between the tasks of another section
    _move(client, a, p, s1, 1)
    assert (in_section(None), in_section(s1), in_section(s2)) == (["b"], ["x", "a", "y"], [])

    # reorder inside a section, then back out of it to the top
    _move(client, y, p, s1, 0)
    assert in_section(s1) == ["y", "x", "a"]
    _move(client, x, p, None, 0)
    assert (in_section(None), in_section(s1)) == (["x", "b"], ["y", "a"])


def test_move_to_another_project_and_inbox(client):
    p = _project(client)
    q = _project(client, "Q")
    s = _section(client, q)
    a = _task(client, "a", project_id=p)
    _task(client, "b", project_id=q)

    data = _move(client, a, q, s, 0).json()
    assert (data["project_id"], data["section_id"]) == (q, s)
    assert _layout(client, p) == []
    assert client.get("/api/v1/tasks/positions", params={"context_type": "project", "context_key": p}).json() == []

    _move(client, a, None, None, 0)
    assert _layout(client, None) == [("a", None)]
    assert _layout(client, q) == [("b", None)]


def test_move_skips_completed_tasks_when_counting(client):
    p = _project(client)
    a = _task(client, "a", project_id=p)
    done = _task(client, "done", project_id=p)
    _task(client, "c", project_id=p)
    client.post(f"/api/v1/tasks/{done}/complete")

    _move(client, a, p, None, 1)
    open_titles = [t["title"] for t in client.get("/api/v1/tasks", params={"project_id": p, "completed": "false"}).json()]
    assert open_titles == ["c", "a"]


def test_move_validation(client):
    p = _project(client)
    other = _project(client, "Other")
    s = _section(client, p)
    t = _task(client, "t", project_id=p)

    assert _move(client, t, other, s, 0).status_code == 422
    assert _move(client, t, p, "nonexistent", 0).status_code == 404
    assert _move(client, t, "nonexistent", None, 0).status_code == 404
    assert _move(client, "nonexistent", p, None, 0).status_code == 404
    assert _layout(client, p) == [("t", None)]


# --- one section of a name in a project -----------------------------------------

def test_project_has_one_section_of_a_name(client):
    project = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    other = client.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    done = client.post("/api/v1/sections", json={"name": "Done", "project_id": project}).json()["id"]
    doing = client.post("/api/v1/sections", json={"name": "Doing", "project_id": project}).json()["id"]

    for name in ("Done", "done", "  DONE "):
        response = client.post("/api/v1/sections", json={"name": name, "project_id": project})
        assert response.status_code == 409 and "already has a section named 'Done'" in response.json()["detail"]
    assert client.patch(f"/api/v1/sections/{doing}", json={"name": "done"}).status_code == 409
    assert len(client.get(f"/api/v1/sections?project_id={project}").json()) == 2

    # the same name in another project, its own name in another spelling, a free name
    assert client.post("/api/v1/sections", json={"name": "Done", "project_id": other}).status_code == 201
    assert client.patch(f"/api/v1/sections/{done}", json={"name": "DONE"}).json()["name"] == "DONE"
    assert client.patch(f"/api/v1/sections/{doing}", json={"name": "Review"}).json()["name"] == "Review"
    # collapsing is not a change of the name
    assert client.patch(f"/api/v1/sections/{done}", json={"collapsed": True}).status_code == 200
    # and the name is free again once its section is gone
    client.delete(f"/api/v1/sections/{done}?tasks=detach")
    assert client.post("/api/v1/sections", json={"name": "Done", "project_id": project}).status_code == 201


def test_several_sections_are_renamed_together_or_not_at_all(client):
    project = client.post("/api/v1/projects", json={"name": "Stages"}).json()["id"]
    other = client.post("/api/v1/projects", json={"name": "Elsewhere"}).json()["id"]
    a, b, c = (client.post("/api/v1/sections", json={"name": name, "project_id": project}).json()["id"] for name in ("A", "B", "C"))
    foreign = client.post("/api/v1/sections", json={"name": "X", "project_id": other}).json()["id"]

    def rename(*pairs, of=project):
        return client.post("/api/v1/sections/rename", json={"project_id": of, "sections": [{"id": i, "name": n} for i, n in pairs]})

    def names() -> list[str]:
        return [section["name"] for section in client.get(f"/api/v1/sections?project_id={project}").json()]

    # a swap, and a third in the same request; the answer is the whole project in order
    swapped = rename((a, "B"), (b, "A"), (c, " Done "))
    assert swapped.status_code == 200, swapped.text
    assert [section["name"] for section in swapped.json()] == ["B", "A", "Done"] == names()

    # a name that would be used twice, a section of another project, an unknown one: nothing changes
    assert rename((a, "x"), (b, " X ")).status_code == 409
    assert rename((a, "done")).status_code == 409
    assert rename((a, "fine"), (foreign, "y")).status_code == 404
    assert rename((a, "fine"), ("nope", "y")).status_code == 404
    assert rename((a, "fine"), of="nope").status_code == 404
    assert rename((a, "one"), (a, "two")).status_code == 422
    assert rename((a, "")).status_code == 422
    assert names() == ["B", "A", "Done"]
    # its own name in another case is a rename
    assert rename((a, "b")).status_code == 200 and names() == ["b", "A", "Done"]
