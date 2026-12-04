"""Agent grants: issuing, signing in with a token, what a grant may do, revoking.

These run on SQLite with real authentication (`real_auth`): requests carry a
session token or an agent token, as in production. The MySQL side (the grant's
own account) is the fake provisioner here and is tested in test_mysql_agents.py.
"""
import uuid
from datetime import timedelta

import pytest
from fastapi.routing import APIRoute

from theself import agents, spaces
from theself.auth import create_jwt_token
from theself.main import app
from theself.models import AgentCredential, AgentGrant, Membership, Space, User
from theself.models.control import GRANT_ACTIVE, GRANT_PROVISIONING, GRANT_REVOKED, GRANT_REVOKING
from theself.timeutil import utcnow

from conftest import TEST_USER_EMAIL, add_user

pytestmark = pytest.mark.usefixtures("real_auth")

OTHER_EMAIL = "other@example.com"


def session_of(db, email: str = TEST_USER_EMAIL) -> dict:
    """Headers of a signed-in person."""
    user = db.query(User).filter(User.email == email).first()
    return {"Authorization": f"Bearer {create_jwt_token(user.id, user.email, user.token_version)}"}


def bearer(token: str, space_id: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if space_id:
        headers["X-Space-Id"] = space_id
    return headers


@pytest.fixture
def me(db):
    return session_of(db)


@pytest.fixture
def personal(client, me) -> str:
    return next(space["id"] for space in client.get("/api/v1/spaces", headers=me).json() if space["kind"] == "personal")


@pytest.fixture
def org(client, me) -> str:
    return client.post("/api/v1/spaces", json={"name": "Org"}, headers=me).json()["id"]


@pytest.fixture
def issue(client, me):
    def issue(space_id=None, write=True, delete=False, headers=None, **extra) -> dict:
        response = client.post("/api/v1/auth/agents", headers=headers or me, json={
            "name": "agent", "space_id": space_id, "can_write": write, "can_delete": delete, **extra,
        })
        assert response.status_code == 201, response.text
        return response.json()
    return issue


# --- issuing and signing in ---------------------------------------------------

def test_issue_shows_the_token_once_and_stores_only_its_hash(client, db, me, org, issue, provisioner):
    created = issue(org)
    token = created["token"]
    assert token.startswith("ts_") and len(token) == 3 + 8 + 43
    assert created["space_id"] == org and created["space_name"] == "Org"
    assert created["token_hint"] == token[:11]

    [listed] = client.get("/api/v1/auth/agents", headers=me).json()
    assert listed["id"] == created["id"] and "token" not in listed

    credential = db.query(AgentCredential).one()
    assert token not in (credential.secret_hash, credential.prefix) and len(credential.secret_hash) == 64
    grant = db.query(AgentGrant).one()
    assert grant.status == GRANT_ACTIVE and grant.db_user.startswith("a") and len(grant.db_user) == 31
    assert ("create_agent_account", grant.db_user) in provisioner.calls
    assert ("grant_agent_account", grant.db_user, "Org", "SELECT, INSERT, UPDATE, DELETE") in provisioner.calls


def test_read_only_grant_gets_select_only(db, org, issue, provisioner):
    issue(org, write=False)
    assert provisioner.calls[-1] == ("grant_agent_account", db.query(AgentGrant).one().db_user, "Org", "SELECT")


def test_grant_for_all_spaces_has_no_account_of_its_own(db, issue, provisioner):
    issue(None)
    grant = db.query(AgentGrant).one()
    assert grant.db_user is None and grant.status == GRANT_ACTIVE
    assert not [call for call in provisioner.calls if "agent" in call[0]]


def test_delete_needs_write(client, me):
    response = client.post("/api/v1/auth/agents", headers=me, json={"name": "x", "can_write": False, "can_delete": True})
    assert response.status_code == 422


def test_grant_for_a_space_of_someone_else_is_refused(client, db, me, issue):
    add_user(OTHER_EMAIL)
    theirs = client.post("/api/v1/spaces", json={"name": "Theirs"}, headers=session_of(db, OTHER_EMAIL)).json()["id"]
    response = client.post("/api/v1/auth/agents", headers=me, json={"name": "x", "space_id": theirs})
    assert response.status_code == 404
    assert db.query(AgentGrant).count() == 0


def test_token_signs_in_as_its_owner(client, org, issue):
    token = issue(org)["token"]
    assert client.get("/api/v1/auth/me", headers=bearer(token)).json()["email"] == TEST_USER_EMAIL


def test_agent_can_ask_what_its_access_is(client, me, org, issue):
    created = issue(org, write=True, delete=False)
    described = client.get("/api/v1/auth/agent", headers=bearer(created["token"])).json()
    assert described == {key: value for key, value in created.items() if key != "token"} | {"last_used_at": described["last_used_at"]}
    assert "token" not in described and described["space_name"] == "Org"
    # a person has no grant to describe
    assert client.get("/api/v1/auth/agent", headers=me).status_code == 404


@pytest.mark.parametrize("damage", [
    lambda token: token[:-1] + ("a" if token[-1] != "a" else "b"),  # right prefix, wrong secret
    lambda token: "ts_" + "x" * 51,
    lambda token: "ts_short",
    lambda token: token + "x",
])
def test_wrong_token_is_refused(client, org, issue, damage):
    token = issue(org)["token"]
    assert client.get("/api/v1/auth/me", headers=bearer(damage(token))).status_code == 401


def test_header_wins_over_cookie(client, db, me, org, issue):
    token = issue(org)["token"]
    client.cookies.set("auth_token", me["Authorization"].removeprefix("Bearer "))
    # the cookie alone is the person
    assert client.get("/api/v1/auth/agents").status_code == 200
    # with an agent token in the header the request is the agent's, and agents do not manage grants
    assert client.get("/api/v1/auth/agents", headers=bearer(token)).status_code == 403
    # a bad token in the header is not rescued by a good cookie
    assert client.get("/api/v1/auth/me", headers=bearer("ts_" + "x" * 51)).status_code == 401
    # the scheme name is case-insensitive: however it is written, the header decides
    for scheme in ("bearer", "BEARER"):
        headers = {"Authorization": f"{scheme} {token}"}
        assert client.get("/api/v1/auth/agents", headers=headers).status_code == 403
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": "bearer "}).status_code == 401


def test_last_used_is_recorded_at_most_once_a_minute(client, db, org, issue):
    token = issue(org)["token"]
    client.get("/api/v1/auth/me", headers=bearer(token))
    first = db.query(AgentGrant).one().last_used_at
    assert first is not None
    client.get("/api/v1/auth/me", headers=bearer(token))
    db.expire_all()
    assert db.query(AgentGrant).one().last_used_at == first

    db.query(AgentGrant).update({"last_used_at": first - timedelta(minutes=2)})
    db.commit()
    client.get("/api/v1/auth/me", headers=bearer(token))
    db.expire_all()
    assert db.query(AgentGrant).one().last_used_at >= first


# --- revoking, expiry, states -------------------------------------------------

def test_revoke_ends_the_token_and_drops_the_account(client, db, me, org, issue, provisioner):
    created = issue(org)
    db_user = db.query(AgentGrant).one().db_user
    assert client.delete(f"/api/v1/auth/agents/{created['id']}", headers=me).status_code == 204

    assert client.get("/api/v1/auth/me", headers=bearer(created["token"])).status_code == 401
    assert client.get("/api/v1/auth/agents", headers=me).json() == []
    assert provisioner.calls[-1] == ("drop_agent_account", db_user)
    db.expire_all()
    grant = db.query(AgentGrant).one()
    assert grant.status == GRANT_REVOKED and grant.revoked_at is not None
    assert db.query(AgentCredential).one().revoked_at is not None
    # again: nothing left to revoke
    assert client.delete(f"/api/v1/auth/agents/{created['id']}", headers=me).status_code == 204


def test_revoking_someone_elses_grant_is_not_found(client, db, org, issue):
    created = issue(org)
    add_user(OTHER_EMAIL)
    response = client.delete(f"/api/v1/auth/agents/{created['id']}", headers=session_of(db, OTHER_EMAIL))
    assert response.status_code == 404
    assert client.get("/api/v1/auth/me", headers=bearer(created["token"])).status_code == 200


@pytest.mark.parametrize("status", [GRANT_PROVISIONING, GRANT_REVOKING, GRANT_REVOKED])
def test_only_an_active_grant_signs_in(client, db, org, issue, status):
    token = issue(org)["token"]
    db.query(AgentGrant).update({"status": status})
    db.commit()
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_expired_grant_is_refused_and_then_revoked(client, db, me, org, issue, provisioner):
    created = issue(org, expires_in_days=1)
    assert created["expires_at"] is not None
    assert client.get("/api/v1/auth/me", headers=bearer(created["token"])).status_code == 200

    db.query(AgentGrant).update({"expires_at": utcnow() - timedelta(seconds=1)})
    db.commit()
    assert client.get("/api/v1/auth/me", headers=bearer(created["token"])).status_code == 401

    agents.reconcile_grants(db)
    db.expire_all()
    assert db.query(AgentGrant).one().status == GRANT_REVOKED
    assert provisioner.accounts == {}


@pytest.mark.parametrize("change", [
    {"expires_at": utcnow() - timedelta(seconds=1)},
    {"revoked_at": utcnow()},
    {"type": "refresh"},
])
def test_credential_that_expired_or_was_revoked_is_refused_while_its_grant_lives(client, db, org, issue, change):
    token = issue(org)["token"]
    db.query(AgentCredential).update(change)
    db.commit()
    assert db.query(AgentGrant).one().status == GRANT_ACTIVE
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_logout_everywhere_keeps_agent_grants(client, db, me, org, issue):
    token = issue(org)["token"]
    assert client.post("/api/v1/auth/logout-all", headers=me).status_code == 204
    assert client.get("/api/v1/auth/me", headers=me).status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200


# --- what a grant may do --------------------------------------------------------

def _board(client, headers) -> dict:
    """A project with a section, a label and tasks, made by the person."""
    # a name of its own: a space has one project of a name
    project = client.post("/api/v1/projects", json={"name": f"P {uuid.uuid4().hex[:8]}"}, headers=headers).json()["id"]
    section = client.post("/api/v1/sections", json={"name": "S", "project_id": project}, headers=headers).json()["id"]
    label = client.post("/api/v1/labels", json={"name": f"L {uuid.uuid4().hex[:8]}", "color": "#ff0000"}, headers=headers).json()["id"]
    task = client.post("/api/v1/tasks", json={"title": "T", "project_id": project}, headers=headers).json()["id"]
    return {"project": project, "section": section, "label": label, "task": task}


RIGHTS = [
    # (can_write, can_delete), expected status of: read, write, delete
    ((False, False), 200, 403, 403),
    ((True, False), 200, 200, 403),
    ((True, True), 200, 200, 204),
]


@pytest.mark.parametrize("flags, read, write, delete", RIGHTS)
def test_rights_on_data(client, me, org, issue, flags, read, write, delete):
    """The rights are the grant's, whatever it covers: which space a grant works on is checked below."""
    human = {**me, "X-Space-Id": org}
    ids = _board(client, human)
    token = issue(org, write=flags[0], delete=flags[1])["token"]
    agent = bearer(token, org)

    def status(method: str, path: str, **kwargs) -> int:
        return client.request(method, f"/api/v1{path}", headers=agent, **kwargs).status_code

    def created(code: int) -> int:
        return 201 if code == 200 else code

    for path in ("/tasks", f"/tasks/{ids['task']}", "/projects", f"/projects/{ids['project']}", "/sections",
                 "/labels", f"/labels/{ids['label']}", "/search?q=T", "/tasks/positions?context_type=project&context_key=inbox",
                 "/auth/me", "/spaces"):
        assert status("GET", path) == read, path

    assert status("POST", "/tasks", json={"title": "new"}) == created(write)
    assert status("PATCH", f"/tasks/{ids['task']}", json={"title": "renamed"}) == write
    assert status("POST", f"/tasks/{ids['task']}/complete") == write
    assert status("POST", f"/tasks/{ids['task']}/uncomplete") == write
    assert status("POST", f"/tasks/{ids['task']}/move", json={"project_id": ids["project"], "section_id": ids["section"], "index": 0}) == write
    assert status("PATCH", f"/tasks/{ids['task']}/position", json={"context_type": "project", "context_key": ids["project"], "new_position": 0}) == write
    assert status("POST", f"/tasks/reorder?context_type=project&context_key={ids['project']}", json=[ids["task"]]) == write
    assert status("DELETE", f"/tasks/{ids['task']}/position?context_type=project&context_key={ids['project']}") == (204 if write == 200 else write)
    assert status("POST", "/projects", json={"name": "new"}) == created(write)
    assert status("PATCH", f"/projects/{ids['project']}", json={"name": "renamed"}) == write
    assert status("POST", f"/projects/{ids['project']}/move", json={"parent_id": None, "index": 0}) == write
    assert status("POST", "/sections", json={"name": "new", "project_id": ids["project"]}) == created(write)
    assert status("PATCH", f"/sections/{ids['section']}", json={"name": "renamed"}) == write
    assert status("POST", "/labels", json={"name": "new", "color": "#00ff00"}) == created(write)
    assert status("GET", "/statuses") == read
    assert status("POST", "/statuses", json={"name": "new", "color": "#00ff00"}) == created(write)
    assert status("PATCH", f"/labels/{ids['label']}", json={"name": "renamed"}) == write

    assert status("POST", "/sections/rename", json={"project_id": ids["project"], "sections": [{"id": ids["section"], "name": "renamed again"}]}) == write
    assert status("POST", "/sections/reorder", json={"project_id": ids["project"], "section_ids": [
        section["id"] for section in client.get(f"/api/v1/sections?project_id={ids['project']}", headers=human).json()
    ]}) == write
    assert status("POST", "/tasks/batch", json={"tasks": [{"title": "a"}, {"title": "b"}]}) == created(write)
    assert status("POST", "/tasks/batch-update", json={"task_ids": [ids["task"]], "priority": 2}) == write
    assert status("POST", "/tasks/batch-edit", json={"tasks": [{"id": ids["task"], "expected_version": 1, "title": "t"}]}) in ({200, 409} if write == 200 else {403})
    assert status("POST", "/tasks/arrange", json={"task_ids": [ids["task"], "nope"]}) == (404 if write == 200 else 403)
    assert status("GET", "/tasks/summary") == read
    assert status("GET", f"/tasks/{ids['task']}/comments") == read
    commented = client.request("POST", f"/api/v1/tasks/{ids['task']}/comments", headers=agent, json={"body": "note"})
    assert commented.status_code == created(write)
    if write == 200:
        # one's own comment is changed and deleted with the right to write alone
        own = f"/tasks/{ids['task']}/comments/{commented.json()['id']}"
        assert status("PATCH", own, json={"body": "edited"}) == 200
        assert status("DELETE", own) == 204
    assert status("POST", f"/tasks/{ids['task']}/complete", json={"comment": "done"}) == write
    assert status("POST", f"/tasks/{ids['task']}/uncomplete") == write
    assert status("GET", "/search/summary?q=T") == read
    # a section may go without the right to delete when its tasks stay
    detached = _board(client, human)
    assert status("DELETE", f"/sections/{detached['section']}?tasks=detach") == (204 if write == 200 else write)
    restored = _board(client, human)
    client.delete(f"/api/v1/tasks/{restored['task']}", headers=human)
    assert status("POST", f"/tasks/{restored['task']}/restore") == write

    # each delete on a board of its own: deleting a project or a section takes the tasks along
    for kind in ("task", "section", "project", "label"):
        fresh = _board(client, human)
        assert status("DELETE", f"/{kind}s/{fresh[kind]}") == delete, kind


def _api_routes() -> list[APIRoute]:
    found = []
    for route in app.routes:
        # an included router keeps its routes to itself
        found += [route] if isinstance(route, APIRoute) else getattr(getattr(route, "original_router", None), "routes", [])
    assert len(found) > 50
    return [route for route in found if isinstance(route, APIRoute)]


def test_every_route_is_public_marked_for_agents_or_for_people_only():
    """A new route must be classified: a data route without a mark would silently refuse agents, which is the safe side."""
    open_to_agents, people_only = set(), set()
    for route in _api_routes():
        for method in route.methods:
            (open_to_agents if hasattr(route.endpoint, "agent_access") else people_only).add((method, route.path))

    data = ("/api/v1/tasks", "/api/v1/projects", "/api/v1/sections", "/api/v1/labels", "/api/v1/statuses", "/api/v1/search")
    assert all(path.startswith(data) for _method, path in open_to_agents - {("GET", "/api/v1/auth/me"), ("GET", "/api/v1/auth/agent"), ("GET", "/api/v1/spaces")})
    assert not [route for route in people_only if route[1].startswith(data)]
    assert {("GET", "/api/v1/auth/me"), ("GET", "/api/v1/auth/agent"), ("GET", "/api/v1/spaces")} <= open_to_agents
    # deleting is marked as deleting
    for route in _api_routes():
        if "DELETE" in route.methods and hasattr(route.endpoint, "agent_access"):
            # not deletions of tasks: a place in a list, one's own comment, and a section (which asks for the right itself when its tasks go too)
            only_write = route.path.endswith(("/position", "/comments/{comment_id}")) or route.path == "/api/v1/sections/{section_id}"
            assert route.endpoint.agent_access == ("write" if only_write else "delete"), route.path


@pytest.mark.parametrize("method, path, body", [
    ("GET", "/auth/agents", None),
    ("POST", "/auth/agents", {"name": "more"}),
    ("DELETE", "/auth/agents/{grant}", None),
    ("POST", "/auth/logout-all", None),
    ("GET", "/auth/logout", None),
    ("POST", "/spaces", {"name": "New"}),
    ("PATCH", "/spaces/{org}", {"name": "Renamed"}),
    ("GET", "/spaces/{org}/members", None),
    ("POST", "/spaces/{org}/members", {"email": "x@example.com"}),
    ("DELETE", "/spaces/{org}/members/{user}", None),
    ("PATCH", "/auth/me", {"timezone": "UTC"}),
])
def test_people_only_routes_refuse_agents(client, db, org, issue, user, method, path, body):
    created = issue(org, write=True, delete=True)
    path = path.format(org=org, grant=created["id"], user=user.id)
    response = client.request(method, f"/api/v1{path}", headers=bearer(created["token"]), json=body, follow_redirects=False)
    if path == "/auth/logout":
        # public: it only clears a cookie of the browser that calls it
        assert response.status_code == 302
    else:
        assert response.status_code == 403, response.text
    assert db.query(AgentGrant).filter(AgentGrant.status == GRANT_ACTIVE).count() == 1
    assert db.query(Space).count() == 2


# --- which space ----------------------------------------------------------------

def test_grant_for_one_space_works_there_whatever_the_header(client, me, personal, org, issue):
    client.post("/api/v1/projects", json={"name": "in org"}, headers={**me, "X-Space-Id": org})
    token = issue(org)["token"]

    created = client.post("/api/v1/projects", json={"name": "by agent"}, headers=bearer(token))
    assert created.status_code == 201 and created.json()["space_id"] == org
    assert client.get("/api/v1/projects", headers=bearer(token, org)).status_code == 200
    assert client.get("/api/v1/projects", headers=bearer(token, personal)).status_code == 404
    assert client.get("/api/v1/projects", headers=bearer(token, "nonsense")).status_code == 404
    everything = client.get("/api/v1/projects", headers=bearer(token, "all")).json()
    assert {project["space_id"] for project in everything} == {org}
    # a request that works on one space still does not take "all"
    assert client.post("/api/v1/projects", json={"name": "x"}, headers=bearer(token, "all")).status_code == 400


def test_grant_for_all_spaces_must_name_the_space(client, db, me, personal, org, issue):
    token = issue(None)["token"]

    response = client.get("/api/v1/projects", headers=bearer(token))
    assert response.status_code == 400
    assert {space["id"] for space in response.json()["detail"]["spaces"]} == {personal, org}

    assert client.post("/api/v1/projects", json={"name": "x"}, headers=bearer(token, org)).json()["space_id"] == org
    assert client.post("/api/v1/projects", json={"name": "y"}, headers=bearer(token, personal)).json()["space_id"] == personal
    assert client.get("/api/v1/projects", headers=bearer(token, "all")).status_code == 200

    add_user(OTHER_EMAIL)
    theirs = client.post("/api/v1/spaces", json={"name": "Theirs"}, headers=session_of(db, OTHER_EMAIL)).json()["id"]
    assert client.get("/api/v1/projects", headers=bearer(token, theirs)).status_code == 404


def test_agent_sees_the_spaces_of_its_grant(client, personal, org, issue):
    one = client.get("/api/v1/spaces", headers=bearer(issue(org)["token"])).json()
    assert [space["id"] for space in one] == [org]
    every = client.get("/api/v1/spaces", headers=bearer(issue(None)["token"])).json()
    assert [space["id"] for space in every] == [personal, org]


def test_grant_for_one_space_cannot_transfer_tasks_out(client, me, personal, org, issue):
    task = client.post("/api/v1/tasks", json={"title": "T"}, headers={**me, "X-Space-Id": org}).json()["id"]
    token = issue(org, write=True, delete=True)["token"]
    response = client.post(f"/api/v1/tasks/{task}/transfer", json={"space_id": personal}, headers=bearer(token))
    assert response.status_code == 403
    assert client.get(f"/api/v1/tasks/{task}", headers=bearer(token)).status_code == 200


def test_grant_for_all_spaces_needs_write_to_transfer(client, me, personal, org, issue):
    task = client.post("/api/v1/tasks", json={"title": "T"}, headers={**me, "X-Space-Id": org}).json()["id"]
    read_only = issue(None, write=False)["token"]
    response = client.post(f"/api/v1/tasks/{task}/transfer", json={"space_id": personal}, headers=bearer(read_only, org))
    assert response.status_code == 403


# --- leaving a space ------------------------------------------------------------

def _member_with_grants(client, db, me, org, issue):
    add_user(OTHER_EMAIL)
    client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER_EMAIL}, headers=me)
    other = session_of(db, OTHER_EMAIL)
    return other, issue(org, headers=other), issue(None, headers=other)


@pytest.mark.parametrize("leaves", [False, True])
def test_removal_from_a_space_revokes_the_grants_for_it(client, db, me, org, issue, provisioner, leaves):
    other, for_org, for_all = _member_with_grants(client, db, me, org, issue)
    mine = issue(org)
    other_id = db.query(User).filter(User.email == OTHER_EMAIL).one().id
    org_account = db.get(AgentGrant, for_org["id"]).db_user

    response = client.delete(f"/api/v1/spaces/{org}/members/{other_id}", headers=other if leaves else me)
    assert response.status_code == 204

    assert client.get("/api/v1/auth/me", headers=bearer(for_org["token"])).status_code == 401
    assert db.get(AgentGrant, for_org["id"]).status == GRANT_REVOKED
    assert ("drop_agent_account", org_account) in provisioner.calls
    # the grant for all spaces lives on, without that space
    assert client.get("/api/v1/projects", headers=bearer(for_all["token"], org)).status_code == 404
    assert client.get("/api/v1/auth/me", headers=bearer(for_all["token"])).status_code == 200
    # another member's grant is untouched
    assert client.get("/api/v1/projects", headers=bearer(mine["token"])).status_code == 200


def test_failed_removal_keeps_the_membership_and_the_grants(client, db, me, org, issue, provisioner, monkeypatch):
    other, for_org, _ = _member_with_grants(client, db, me, org, issue)
    other_id = db.query(User).filter(User.email == OTHER_EMAIL).one().id

    def fail(db_user):
        raise RuntimeError("MySQL is away")
    monkeypatch.setattr(provisioner, "drop_agent_account", fail)
    with pytest.raises(RuntimeError):
        client.delete(f"/api/v1/spaces/{org}/members/{other_id}", headers=me)

    assert db.query(Membership).filter(Membership.user_id == other_id, Membership.space_id == org).count() == 1
    assert db.get(AgentGrant, for_org["id"]).status == GRANT_ACTIVE
    assert client.get("/api/v1/auth/me", headers=bearer(for_org["token"])).status_code == 200
    # The person is still a member, so their own rights in MySQL must not have been taken:
    # nothing gives those back before the next start
    assert ("revoke", OTHER_EMAIL, "Org") not in provisioner.calls


def test_removal_that_fails_on_the_users_own_rights_keeps_the_grants(client, db, me, org, issue, provisioner, monkeypatch):
    other, for_org, _ = _member_with_grants(client, db, me, org, issue)
    other_id = db.query(User).filter(User.email == OTHER_EMAIL).one().id

    def fail(user, space):
        raise RuntimeError("MySQL is away")
    monkeypatch.setattr(provisioner, "revoke", fail)
    with pytest.raises(RuntimeError):
        client.delete(f"/api/v1/spaces/{org}/members/{other_id}", headers=me)

    assert db.query(Membership).filter(Membership.user_id == other_id, Membership.space_id == org).count() == 1
    grant = db.get(AgentGrant, for_org["id"])
    assert grant.status == GRANT_ACTIVE and grant.db_user not in provisioner.accounts
    # the account that was dropped on the way comes back
    agents.reconcile_grants(db)
    assert provisioner.accounts[grant.db_user] == {db.get(Space, org).db_name: "SELECT, INSERT, UPDATE, DELETE"}


def test_token_of_a_grant_whose_owner_left_is_refused_even_before_the_reconciler(client, db, org, issue):
    token = issue(org)["token"]
    db.query(Membership).filter(Membership.space_id == org).delete()
    db.commit()
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


# --- failures and the reconciler ----------------------------------------------

def test_owner_removed_while_the_grant_is_being_issued(db, user, org, provisioner, monkeypatch):
    """Between the two transactions of an issue the owner leaves the space: the grant must not come to life."""
    real = agents._activate

    def removed_meanwhile(control, grant_id):
        membership = control.query(Membership).filter(Membership.user_id == user.id, Membership.space_id == org).one()
        spaces.remove_member(control, user, control.get(Space, org), membership)
        real(control, grant_id)
    monkeypatch.setattr(agents, "_activate", removed_meanwhile)

    with pytest.raises(agents.NotAMember):
        agents.issue_grant(db, user, "agent", db.get(Space, org))
    assert [grant.status for grant in db.query(AgentGrant)] == [GRANT_REVOKED]
    assert provisioner.accounts == {}


def test_reconciler_finishes_a_revoke(client, db, me, org, provisioner, issue, monkeypatch):
    created = issue(org)

    def fail(db_user):
        raise RuntimeError("MySQL is away")
    with monkeypatch.context() as patch:
        patch.setattr(provisioner, "drop_agent_account", fail)
        with pytest.raises(RuntimeError):
            client.delete(f"/api/v1/auth/agents/{created['id']}", headers=me)

    # the token is dead although the account is still there
    assert db.get(AgentGrant, created["id"]).status == GRANT_REVOKING
    assert client.get("/api/v1/auth/me", headers=bearer(created["token"])).status_code == 401
    assert len(provisioner.accounts) == 1

    agents.reconcile_grants(db)
    db.expire_all()
    assert db.get(AgentGrant, created["id"]).status == GRANT_REVOKED
    assert provisioner.accounts == {}


def test_reconciler_revokes_the_grant_of_a_former_member(db, org, provisioner, issue):
    created = issue(org)
    db.query(Membership).filter(Membership.space_id == org).delete()
    db.commit()
    agents.reconcile_grants(db)
    db.expire_all()
    assert db.get(AgentGrant, created["id"]).status == GRANT_REVOKED
    assert provisioner.accounts == {}


def test_reconciler_restores_accounts_and_rights_and_drops_orphans(db, org, provisioner, issue):
    writer, reader = issue(org), issue(org, write=False)
    writer_account, reader_account = (db.get(AgentGrant, created["id"]).db_user for created in (writer, reader))
    space_db = db.get(Space, org).db_name

    del provisioner.accounts[writer_account]                       # the account is gone
    provisioner.accounts[reader_account] = {space_db: "SELECT, INSERT, UPDATE, DELETE", "other": "SELECT"}  # too many rights
    provisioner.accounts["a" + "0" * 30] = {}                       # nobody's account
    provisioner.calls.clear()

    agents.reconcile_grants(db)
    assert provisioner.accounts == {
        writer_account: {space_db: "SELECT, INSERT, UPDATE, DELETE"},
        reader_account: {space_db: "SELECT"},
    }

    # nothing to do: MySQL is only read
    provisioner.calls.clear()
    agents.reconcile_grants(db)
    assert provisioner.calls == []
    # on start every password is reset as well
    agents.reconcile_grants(db, full=True)
    assert sorted(call[0] for call in provisioner.calls) == ["create_agent_account", "create_agent_account"]


def test_reconciler_goes_on_after_a_grant_that_fails(db, org, provisioner, issue, monkeypatch):
    first, second = issue(org), issue(org)
    db.query(AgentGrant).update({"status": GRANT_REVOKING})
    db.commit()
    broken = db.get(AgentGrant, first["id"]).db_user
    real = provisioner.drop_agent_account

    def fail_one(db_user):
        if db_user == broken:
            raise RuntimeError("MySQL is away")
        real(db_user)
    monkeypatch.setattr(provisioner, "drop_agent_account", fail_one)

    agents.reconcile_grants(db)
    db.expire_all()
    assert db.get(AgentGrant, first["id"]).status == GRANT_REVOKING
    assert db.get(AgentGrant, second["id"]).status == GRANT_REVOKED


# --- the API document -----------------------------------------------------------

def test_openapi_declares_the_token_and_the_space_header(client):
    document = client.get("/openapi.json").json()
    schemes = document["components"]["securitySchemes"]
    assert schemes["HTTPBearer"] == {"type": "http", "scheme": "bearer", "description": schemes["HTTPBearer"]["description"]}
    assert schemes["APIKeyCookie"]["name"] == "auth_token"
    # the token and the cookie are alternatives; the space header is a parameter, not a way to sign in
    listing = document["paths"]["/api/v1/tasks"]["get"]
    assert sorted(name for requirement in listing["security"] for name in requirement) == ["APIKeyCookie", "HTTPBearer"]
    assert [p["in"] for p in listing["parameters"] if p["name"] == "X-Space-Id"] == ["header"]
    assert not [p for p in document["paths"]["/api/v1/spaces"]["get"].get("parameters", []) if p["name"] == "X-Space-Id"]
    assert "security" not in document["paths"]["/api/v1/health"]["get"]
