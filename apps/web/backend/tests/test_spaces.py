"""Spaces, membership and which space a request works on (logic; MySQL enforcement is in test_mysql_spaces.py)."""

import pytest
from fastapi import HTTPException

from theself.config import settings
from theself.models import Invitation, Membership, Space, User
from theself.routers.auth import _login_user
from theself.spaces import user_spaces

from conftest import TEST_USER_EMAIL, add_user

OTHER = "other@example.com"


def _spaces(client):
    return client.get("/api/v1/spaces").json()


def _organization(client, name="Acme"):
    response = client.post("/api/v1/spaces", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def _in(space_id):
    return {"X-Space-Id": space_id}


def test_user_starts_with_a_personal_space(client):
    assert [(s["name"], s["kind"], s["role"]) for s in _spaces(client)] == [("Personal", "personal", "owner")]


def test_create_organization_provisions_a_database_for_its_owner(client, provisioner):
    _organization(client, "Acme")
    assert [(s["name"], s["kind"], s["role"]) for s in _spaces(client)] == [
        ("Personal", "personal", "owner"), ("Acme", "organization", "owner"),
    ]
    kinds = [call[0] for call in provisioner.calls]
    assert kinds == ["create_database", "migrate_space", "ensure_db_user", "grant"]
    assert provisioner.calls[-1] == ("grant", TEST_USER_EMAIL, "Acme")


def test_rows_say_which_space_they_are_in(client):
    personal = _spaces(client)[0]["id"]
    org = _organization(client)

    # no header: the personal space
    assert client.post("/api/v1/tasks", json={"title": "mine"}).json()["space_id"] == personal
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=_in(org)).json()
    assert project["space_id"] == org
    task = client.post("/api/v1/tasks", json={"title": "ours", "project_id": project["id"]}, headers=_in(org)).json()
    assert task["space_id"] == org
    section = client.post("/api/v1/sections", json={"name": "S", "project_id": project["id"]}, headers=_in(org)).json()
    assert section["space_id"] == org


def test_organization_is_renamed_by_its_administrator(client):
    org = _organization(client, "Acme")
    response = client.patch(f"/api/v1/spaces/{org}", json={"name": "  Acme Labs "})
    assert (response.status_code, response.json()["name"]) == (200, "Acme Labs")
    assert [s["name"] for s in _spaces(client)] == ["Personal", "Acme Labs"]
    # the case of its own name can change
    assert client.patch(f"/api/v1/spaces/{org}", json={"name": "ACME LABS"}).status_code == 200
    assert client.patch(f"/api/v1/spaces/{org}", json={"name": "   "}).status_code == 422
    personal = _spaces(client)[0]["id"]
    assert client.patch(f"/api/v1/spaces/{personal}", json={"name": "Mine"}).status_code == 400


def test_two_spaces_of_a_user_cannot_share_a_name(client):
    org = _organization(client, "Acme")
    _organization(client, "Beta")
    assert client.post("/api/v1/spaces", json={"name": " acme "}).status_code == 409
    assert client.post("/api/v1/spaces", json={"name": "personal"}).status_code == 409
    response = client.patch(f"/api/v1/spaces/{org}", json={"name": "BETA"})
    assert response.status_code == 409 and "Beta" in response.json()["detail"]
    assert [s["name"] for s in _spaces(client)] == ["Personal", "Acme", "Beta"]


def test_unknown_or_foreign_space_is_not_found(client, as_user):
    add_user(OTHER)
    org = _organization(client)

    assert client.get("/api/v1/tasks", headers=_in("nonexistent")).status_code == 404
    as_user(OTHER)
    # the organization exists, but this user is not a member
    assert client.get("/api/v1/tasks", headers=_in(org)).status_code == 404
    assert client.post("/api/v1/tasks", json={"title": "x"}, headers=_in(org)).status_code == 404
    assert client.get(f"/api/v1/spaces/{org}/members").status_code == 404


def test_all_spaces_is_for_listings_only(client):
    _organization(client)
    for path in ("/api/v1/tasks", "/api/v1/projects", "/api/v1/labels", "/api/v1/sections", "/api/v1/search?q=a"):
        assert client.get(path, headers=_in("all")).status_code == 200, path
    assert client.post("/api/v1/tasks", json={"title": "x"}, headers=_in("all")).status_code == 400
    assert client.post("/api/v1/projects", json={"name": "x"}, headers=_in("all")).status_code == 400


def test_owner_adds_an_existing_user(client, provisioner, as_user):
    add_user(OTHER)
    org = _organization(client)

    response = client.post(f"/api/v1/spaces/{org}/members", json={"email": "Other@Example.com"})
    assert response.status_code == 201
    assert (response.json()["email"], response.json()["role"], response.json()["pending"]) == (OTHER, "member", False)
    assert provisioner.calls[-1] == ("grant", OTHER, "Acme")
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER}).status_code == 409

    as_user(OTHER)
    assert [(s["name"], s["role"]) for s in _spaces(client)] == [("Personal", "owner"), ("Acme", "member")]
    assert client.get("/api/v1/tasks", headers=_in(org)).status_code == 200
    assert [m["email"] for m in client.get(f"/api/v1/spaces/{org}/members").json()] == [OTHER, TEST_USER_EMAIL]


def test_only_an_owner_manages_members(client, as_user):
    add_user(OTHER)
    add_user("third@example.com")
    org = _organization(client)
    client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER})
    owner_id = next(m["user_id"] for m in client.get(f"/api/v1/spaces/{org}/members").json() if m["role"] == "owner")

    as_user(OTHER)
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": "third@example.com"}).status_code == 403
    assert client.delete(f"/api/v1/spaces/{org}/members/{owner_id}").status_code == 403
    assert client.patch(f"/api/v1/spaces/{org}", json={"name": "Mine now"}).status_code == 403


def test_remove_member_revokes_database_access(client, provisioner, as_user):
    add_user(OTHER)
    org = _organization(client)
    member_id = client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER}).json()["user_id"]

    assert client.delete(f"/api/v1/spaces/{org}/members/{member_id}").status_code == 204
    assert provisioner.calls[-1] == ("revoke", OTHER, "Acme")
    as_user(OTHER)
    assert client.get("/api/v1/tasks", headers=_in(org)).status_code == 404
    assert [s["name"] for s in _spaces(client)] == ["Personal"]


def test_last_owner_cannot_be_removed(client):
    org = _organization(client)
    owner_id = client.get(f"/api/v1/spaces/{org}/members").json()[0]["user_id"]
    assert client.delete(f"/api/v1/spaces/{org}/members/{owner_id}").status_code == 400


def test_personal_space_has_no_members_to_manage(client):
    personal = _spaces(client)[0]["id"]
    assert client.post(f"/api/v1/spaces/{personal}/members", json={"email": OTHER}).status_code == 400


def test_invitation_becomes_membership_on_first_sign_in(client, db, provisioner, monkeypatch):
    org = _organization(client)
    invited = "newcomer@example.com"

    response = client.post(f"/api/v1/spaces/{org}/members", json={"email": invited})
    assert (response.status_code, response.json()["pending"], response.json()["user_id"]) == (201, True, None)
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": invited}).status_code == 409
    assert [(m["email"], m["pending"]) for m in client.get(f"/api/v1/spaces/{org}/members").json()] == [
        (TEST_USER_EMAIL, False), (invited, True),
    ]

    # Not on the allow-list, but invited: the Google sign-in is accepted
    user = _login_user(db, {"sub": "g-" + invited, "email": invited, "email_verified": True, "name": "New"})
    names = {space.name for space, _role in user_spaces(db, user)}
    assert names == {"Personal", "Acme"}
    assert db.query(Invitation).count() == 0
    assert ("grant", invited, "Acme") in provisioner.calls
    assert ("grant", invited, "Personal") in provisioner.calls


def test_cancelled_invitation_does_not_let_the_person_in(client, db):
    org = _organization(client)
    client.post(f"/api/v1/spaces/{org}/members", json={"email": "newcomer@example.com"})
    assert client.delete(f"/api/v1/spaces/{org}/invitations/newcomer@example.com").status_code == 204

    with pytest.raises(HTTPException) as denied:
        _login_user(db, {"sub": "g-" + "newcomer@example.com", "email": "newcomer@example.com", "email_verified": True})
    assert denied.value.status_code == 403
    assert db.query(User).filter(User.email == "newcomer@example.com").count() == 0


def test_sign_up_needs_the_allow_list_or_an_invitation(db, monkeypatch):
    monkeypatch.setattr(settings, "allowed_email", "a@example.com, B@example.com")

    with pytest.raises(HTTPException) as denied:
        _login_user(db, {"sub": "g-" + "stranger@example.com", "email": "stranger@example.com", "email_verified": True})
    assert denied.value.status_code == 403

    user = _login_user(db, {"sub": "g-" + "b@example.com", "email": "b@example.com", "email_verified": True, "name": "B"})
    spaces_of_b = db.query(Space).join(Membership, Membership.space_id == Space.id).filter(Membership.user_id == user.id).all()
    assert [(s.name, s.kind) for s in spaces_of_b] == [("Personal", "personal")]
    # signing in again does not create a second personal space
    _login_user(db, {"sub": "g-" + "b@example.com", "email": "b@example.com", "email_verified": True, "name": "B"})
    assert db.query(Membership).filter(Membership.user_id == user.id).count() == 1


def test_reorder_with_explicit_positions(client):
    """A lane that spans spaces stores, in each space, its tasks with their index in the whole lane."""
    a = client.post("/api/v1/tasks", json={"title": "a"}).json()["id"]
    b = client.post("/api/v1/tasks", json={"title": "b"}).json()["id"]
    context = {"context_type": "ongoing", "context_key": "ongoing"}

    response = client.post("/api/v1/tasks/reorder", params={**context, "positions": "4,1"}, json=[a, b])
    assert response.status_code == 200
    positions = client.get("/api/v1/tasks/positions", params=context).json()
    assert [(p["task_id"], p["position"]) for p in positions] == [(b, 1), (a, 4)]

    # without positions: 0..n-1 in the given order, as before
    client.post("/api/v1/tasks/reorder", params=context, json=[a, b])
    positions = client.get("/api/v1/tasks/positions", params=context).json()
    assert [(p["task_id"], p["position"]) for p in positions] == [(a, 0), (b, 1)]

    assert client.post("/api/v1/tasks/reorder", params={**context, "positions": "1"}, json=[a, b]).status_code == 422
    assert client.post("/api/v1/tasks/reorder", params={**context, "positions": "x,y"}, json=[a, b]).status_code == 422


def test_failed_grant_leaves_no_membership(client, db, provisioner, monkeypatch):
    """A membership never exists without its grant: if granting fails, nothing is committed."""
    add_user(OTHER)
    org = _organization(client)

    def fail(user, space):
        raise RuntimeError("MySQL is away")
    monkeypatch.setattr(provisioner, "grant", fail)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER})
    other = db.query(User).filter(User.email == OTHER).one()
    assert db.query(Membership).filter(Membership.user_id == other.id, Membership.space_id == org).count() == 0
    assert provisioner.calls[-1] == ("revoke", OTHER, "Acme")


def test_failed_revoke_keeps_the_membership_so_removal_can_be_retried(client, db, provisioner, monkeypatch):
    add_user(OTHER)
    org = _organization(client)
    member_id = client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER}).json()["user_id"]

    working_revoke = provisioner.revoke

    def fail(user, space):
        raise RuntimeError("MySQL is away")
    monkeypatch.setattr(provisioner, "revoke", fail)
    with pytest.raises(RuntimeError):
        client.delete(f"/api/v1/spaces/{org}/members/{member_id}")
    assert db.query(Membership).filter(Membership.user_id == member_id, Membership.space_id == org).count() == 1

    monkeypatch.setattr(provisioner, "revoke", working_revoke)
    assert client.delete(f"/api/v1/spaces/{org}/members/{member_id}").status_code == 204
    db.expire_all()
    assert db.query(Membership).filter(Membership.user_id == member_id, Membership.space_id == org).count() == 0


def test_member_can_leave_but_not_remove_others(client, provisioner, as_user):
    add_user(OTHER)
    add_user("third@example.com")
    org = _organization(client)
    other_id = client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER}).json()["user_id"]
    third_id = client.post(f"/api/v1/spaces/{org}/members", json={"email": "third@example.com"}).json()["user_id"]

    as_user(OTHER)
    assert client.delete(f"/api/v1/spaces/{org}/members/{third_id}").status_code == 403
    assert client.delete(f"/api/v1/spaces/{org}/members/{other_id}").status_code == 204
    assert provisioner.calls[-1] == ("revoke", OTHER, "Acme")
    assert [s["name"] for s in _spaces(client)] == ["Personal"]


def test_anyone_creates_an_organization_and_administers_it(client, as_user):
    add_user(OTHER)
    as_user(OTHER)
    org = _organization(client, "Mine")
    assert [(s["name"], s["role"]) for s in _spaces(client)] == [("Personal", "owner"), ("Mine", "owner")]
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": "x@example.com"}).status_code == 201


def test_members_are_added_with_a_role_and_roles_can_be_changed(client, db, as_user):
    add_user(OTHER)
    add_user("third@example.com")
    org = _organization(client)

    admin = client.post(f"/api/v1/spaces/{org}/members", json={"email": OTHER, "role": "owner"})
    assert (admin.status_code, admin.json()["role"]) == (201, "owner")
    plain = client.post(f"/api/v1/spaces/{org}/members", json={"email": "third@example.com"})
    assert plain.json()["role"] == "member"
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": "z@example.com", "role": "king"}).status_code == 422
    other_id, third_id = admin.json()["user_id"], plain.json()["user_id"]
    me_id = db.query(User).filter(User.email == TEST_USER_EMAIL).one().id

    # an ordinary member changes nothing
    as_user("third@example.com")
    assert client.patch(f"/api/v1/spaces/{org}/members/{other_id}", json={"role": "member"}).status_code == 403
    assert client.post(f"/api/v1/spaces/{org}/members", json={"email": "y@example.com"}).status_code == 403

    # the second administrator does: promotes, demotes, and may demote the first one
    as_user(OTHER)
    assert client.patch(f"/api/v1/spaces/{org}/members/{third_id}", json={"role": "owner"}).json()["role"] == "owner"
    assert client.patch(f"/api/v1/spaces/{org}/members/{third_id}", json={"role": "member"}).json()["role"] == "member"
    assert client.patch(f"/api/v1/spaces/{org}/members/{me_id}", json={"role": "member"}).status_code == 200
    # but the last administrator stays one
    assert client.patch(f"/api/v1/spaces/{org}/members/{other_id}", json={"role": "member"}).status_code == 400
    assert client.patch(f"/api/v1/spaces/{org}/members/nobody", json={"role": "owner"}).status_code == 404

    as_user(TEST_USER_EMAIL)
    assert next(s["role"] for s in _spaces(client) if s["id"] == org) == "member"


def test_invitation_carries_the_role(client, db):
    org = _organization(client)
    invited = client.post(f"/api/v1/spaces/{org}/members", json={"email": "boss@example.com", "role": "owner"})
    assert (invited.json()["pending"], invited.json()["role"]) == (True, "owner")
    client.post(f"/api/v1/spaces/{org}/members", json={"email": "plain@example.com", "role": "owner"})
    changed = client.patch(f"/api/v1/spaces/{org}/invitations/plain@example.com", json={"role": "member"})
    assert (changed.status_code, changed.json()["role"]) == (200, "member")
    assert client.patch(f"/api/v1/spaces/{org}/invitations/nobody@example.com", json={"role": "member"}).status_code == 404

    boss = _login_user(db, {"sub": "g-boss", "email": "boss@example.com", "email_verified": True})
    plain = _login_user(db, {"sub": "g-plain", "email": "plain@example.com", "email_verified": True})
    roles = {m.user_id: m.role for m in db.query(Membership).filter(Membership.space_id == org)}
    assert (roles[boss.id], roles[plain.id]) == ("owner", "member")


def test_blank_organization_name_is_refused(client):
    assert client.post("/api/v1/spaces", json={"name": "   "}).status_code == 422
    org = _organization(client, "  Acme  ")
    assert next(s["name"] for s in _spaces(client) if s["id"] == org) == "Acme"


def test_account_is_bound_to_the_google_account_not_the_email(db, monkeypatch):
    monkeypatch.setattr(settings, "allowed_email", "a@example.com")
    first = _login_user(db, {"sub": "google-1", "email": "a@example.com", "email_verified": True})
    assert first.google_sub == "google-1"
    first_id = first.id

    # The address now belongs to another Google account: it does not open the first one's data
    with pytest.raises(HTTPException) as denied:
        _login_user(db, {"sub": "google-2", "email": "a@example.com", "email_verified": True})
    assert denied.value.status_code == 403

    # The same Google account under a new address is still the same user
    renamed = _login_user(db, {"sub": "google-1", "email": "a2@example.com", "email_verified": True})
    assert (renamed.id, renamed.email) == (first_id, "a2@example.com")


def test_existing_user_is_bound_on_the_next_sign_in(db, user):
    assert user.google_sub is None
    assert _login_user(db, {"sub": "google-9", "email": TEST_USER_EMAIL, "email_verified": True}).google_sub == "google-9"
    with pytest.raises(HTTPException):
        _login_user(db, {"sub": "google-10", "email": TEST_USER_EMAIL, "email_verified": True})


def test_invitation_cancelled_during_sign_in_gives_no_membership(client, db, provisioner):
    from theself.routers.auth import _accept_invitation

    add_user(OTHER)
    org = _organization(client)
    client.post(f"/api/v1/spaces/{org}/members", json={"email": "late@example.com"})
    invitation = db.query(Invitation).one()
    invitation_id = invitation.id
    other = db.query(User).filter(User.email == OTHER).one()

    # the owner cancels after the sign-in has read the invitation
    assert client.delete(f"/api/v1/spaces/{org}/invitations/late@example.com").status_code == 204
    provisioner.calls.clear()
    db.expire_all()

    assert _accept_invitation(db, other, invitation_id, org) is False
    assert db.query(Membership).filter(Membership.user_id == other.id, Membership.space_id == org).count() == 0
    assert provisioner.calls == []


def test_transfer_needs_another_space_the_user_belongs_to(client, as_user):
    add_user(OTHER)
    personal = _spaces(client)[0]["id"]
    task = client.post("/api/v1/tasks", json={"title": "t"}).json()["id"]
    as_user(OTHER)
    foreign = _organization(client, "Not mine")
    as_user(TEST_USER_EMAIL)

    assert client.post(f"/api/v1/tasks/{task}/transfer", json={"space_id": personal}).status_code == 422
    assert client.post(f"/api/v1/tasks/{task}/transfer", json={"space_id": foreign}).status_code == 404
    assert client.post(f"/api/v1/tasks/{task}/transfer", json={"space_id": "nonexistent"}).status_code == 404
    assert client.post("/api/v1/tasks/nonexistent/transfer", json={"space_id": foreign}).status_code == 404
    assert client.get(f"/api/v1/tasks/{task}").json()["space_id"] == personal


def test_user_created_from_the_command_line_has_a_personal_space_and_signs_in_with_google(db, monkeypatch):
    from theself.users import create_user
    monkeypatch.setattr(settings, "allowed_email", "")  # sign-up closed: the user exists already

    user, space, created = create_user(db, " First@Example.com ", "First")
    assert (created, user.email, user.name, user.google_sub) == (True, "first@example.com", "First", None)
    assert (space.name, space.kind) == ("Personal", "personal")
    # again: the same user and space, nothing new
    again, same, created = create_user(db, "first@example.com")
    assert (created, again.id, same.id) == (False, user.id, space.id)
    assert db.query(Membership).filter(Membership.user_id == user.id).count() == 1

    # the first Google sign-in with that email is this account, and it keeps its space
    signed_in = _login_user(db, {"sub": "g-first", "email": "first@example.com", "email_verified": True, "name": "F"})
    assert (signed_in.id, signed_in.google_sub) == (user.id, "g-first")
    assert db.query(Membership).filter(Membership.user_id == user.id).count() == 1
