"""OAuth for the MCP endpoint, as a client goes through it: the request, the consent, the code, the tokens.

SQLite with real authentication (`real_auth`). The client here is one entered
by hand (`OAuthClient`), except where the metadata document of a client is the
subject. That an access token opens the MCP endpoint is in test_mcp.py.
"""
import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from theself import agents, oauth
from theself.config import settings
from theself.main import app
from theself.models import AgentCredential, AgentGrant, OAuthClient, OAuthRequest
from theself.models.control import (
    CREDENTIAL_ACCESS, CREDENTIAL_REFRESH, GRANT_ACTIVE, GRANT_OAUTH, GRANT_REVOKED, OAUTH_USED,
)
from theself.routers import auth as auth_routes
from theself.timeutil import utcnow

from conftest import TEST_USER_EMAIL, add_user
from test_agents import bearer, session_of

pytestmark = pytest.mark.usefixtures("real_auth")

REDIRECT = "https://client.example/callback"
CONSENT = f"{settings.frontend_url}/oauth/consent?request="
TOKEN = "/oauth/token"


@pytest.fixture(autouse=True)
def no_cached_documents():
    oauth._documents.clear()
    yield
    oauth._documents.clear()


@pytest.fixture
def me(db):
    return session_of(db)


@pytest.fixture
def org(client, me) -> str:
    return client.post("/api/v1/spaces", json={"name": "Org"}, headers=me).json()["id"]


@pytest.fixture
def app_id(db) -> str:
    db.add(OAuthClient(client_id="c_test", name="Test App", redirect_uris=REDIRECT))
    db.commit()
    return "c_test"


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def ask(client, client_id: str, challenge: str | None = None, **params):
    """The client's authorization request, as the person's browser makes it."""
    query = {
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "state": "st-1",
        "code_challenge": challenge or pkce()[1], "code_challenge_method": "S256", "resource": settings.mcp_url, **params,
    }
    return client.get("/oauth/authorize", params={key: value for key, value in query.items() if value is not None}, follow_redirects=False)


def screen(client, who, asked) -> tuple[str, str]:
    """The consent screen is shown to the person, as the web app does on opening it.
    Returns the request's id and the token the screen sends back with the answer."""
    request_id = asked.headers["location"][len(CONSENT):]
    shown = client.get(f"/api/v1/oauth/requests/{request_id}", headers=who)
    assert shown.status_code == 200, shown.text
    return request_id, shown.json()["consent_token"]


def approve(client, who, request_id: str, token: str, **choice):
    return client.post(f"/api/v1/oauth/requests/{request_id}/approve", headers=who, json={"consent_token": token, **choice})


def deny(client, who, request_id: str, token: str):
    return client.post(f"/api/v1/oauth/requests/{request_id}/deny", headers=who, json={"consent_token": token})


def answer_of(location: str) -> dict:
    return {key: values[0] for key, values in parse_qs(urlsplit(location).query).items()}


def consent(client, me, client_id: str, **choice) -> tuple[dict, str]:
    """Ask and approve. Returns what the client gets back at its return address, and the code verifier."""
    verifier, challenge = pkce()
    asked = ask(client, client_id, challenge)
    assert asked.status_code == 302 and asked.headers["location"].startswith(CONSENT), asked.text
    approved = approve(client, me, *screen(client, me, asked), **choice)
    assert approved.status_code == 200, approved.text
    location = approved.json()["redirect_to"]
    assert location.startswith(REDIRECT + "?")
    return answer_of(location), verifier


def exchange(client, client_id: str, code: str, verifier: str, /, **over):
    """The client's exchange of a code; `over` replaces fields of the request."""
    return client.post(TOKEN, data={
        "grant_type": "authorization_code", "client_id": client_id, "code": code, "redirect_uri": REDIRECT,
        "code_verifier": verifier, "resource": settings.mcp_url,
    } | over)


def connect(client, me, client_id: str, **choice) -> dict:
    """The whole way: tokens of a new connection."""
    answer, verifier = consent(client, me, client_id, **choice)
    tokens = exchange(client, client_id, answer["code"], verifier)
    assert tokens.status_code == 200, tokens.text
    return tokens.json()


def renew(client, client_id: str, refresh_token: str):
    return client.post(TOKEN, data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh_token})


def works(client, access_token: str) -> bool:
    return client.get("/api/v1/auth/agent", headers=bearer(access_token)).status_code == 200


# --- metadata ----------------------------------------------------------------

def test_metadata_says_what_a_client_needs(client):
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == settings.api_url
    assert server["authorization_endpoint"] == settings.api_url + "/oauth/authorize"
    assert server["token_endpoint"] == settings.api_url + "/oauth/token"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["client_id_metadata_document_supported"] is True
    assert server["authorization_response_iss_parameter_supported"] is True
    assert "registration_endpoint" not in server

    resource = client.get("/.well-known/oauth-protected-resource").json()
    assert resource["resource"] == settings.mcp_url
    # the issuer is found by this exact string
    assert resource["authorization_servers"] == [server["issuer"]]


# --- the whole way -----------------------------------------------------------

def test_connection_from_request_to_tokens(client, db, me, app_id, provisioner):
    verifier, challenge = pkce()
    asked = ask(client, app_id, challenge)
    request_id = asked.headers["location"][len(CONSENT):]
    assert asked.headers["cache-control"] == "no-store"

    shown = client.get(f"/api/v1/oauth/requests/{request_id}", headers=me).json()
    assert shown["client_name"] == "Test App" and shown["client_host"] == "client.example"
    assert shown["user_email"] == TEST_USER_EMAIL and [space["kind"] for space in shown["spaces"]] == ["personal"]

    approved = approve(client, me, request_id, shown["consent_token"]).json()
    answer = answer_of(approved["redirect_to"])
    assert answer["state"] == "st-1" and answer["iss"] == settings.api_url and set(answer) == {"code", "state", "iss"}
    assert not db.query(AgentGrant).count()  # nothing is granted until the code is exchanged

    response = exchange(client, app_id, answer["code"], verifier)
    tokens = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    assert tokens["access_token"] != tokens["refresh_token"]

    grant = db.query(AgentGrant).one()
    assert (grant.kind, grant.client_id, grant.resource, grant.status) == (GRANT_OAUTH, app_id, settings.mcp_url, GRANT_ACTIVE)
    # by default: every space, reading and writing, no deleting
    assert (grant.space_id, grant.can_write, grant.can_delete, grant.db_user) == (None, True, False, None)
    assert db.query(OAuthRequest).one().status == OAUTH_USED
    secrets_kept = {credential.type: credential for credential in db.query(AgentCredential)}
    assert set(secrets_kept) == {CREDENTIAL_ACCESS, CREDENTIAL_REFRESH}
    assert secrets_kept[CREDENTIAL_ACCESS].expires_at and not secrets_kept[CREDENTIAL_REFRESH].expires_at
    assert tokens["access_token"] not in (secrets_kept[CREDENTIAL_ACCESS].secret_hash, secrets_kept[CREDENTIAL_ACCESS].prefix)

    # the access token is an agent's token; the refresh token opens nothing
    itself = client.get("/api/v1/auth/agent", headers=bearer(tokens["access_token"])).json()
    assert (itself["name"], itself["kind"], itself["resource"], itself["token_hint"]) == ("Test App", "oauth", settings.mcp_url, None)
    assert client.get("/api/v1/auth/agent", headers=bearer(tokens["refresh_token"])).status_code == 401
    # and the person sees and revokes it where the other accesses are
    [listed] = client.get("/api/v1/auth/agents", headers=me).json()
    assert listed["id"] == grant.id
    assert client.delete(f"/api/v1/auth/agents/{grant.id}", headers=me).status_code == 204
    assert not works(client, tokens["access_token"])
    assert renew(client, app_id, tokens["refresh_token"]).json()["error"] == "invalid_grant"


def test_access_to_one_space_gets_its_own_account(client, db, me, org, app_id, provisioner):
    tokens = connect(client, me, app_id, space_id=org, can_write=False)
    grant = db.query(AgentGrant).one()
    assert grant.space_id == org and not grant.can_write and grant.db_user
    assert provisioner.calls[-1] == ("grant_agent_account", grant.db_user, "Org", "SELECT")
    spaces_seen = client.get("/api/v1/spaces", headers=bearer(tokens["access_token"])).json()
    assert [space["id"] for space in spaces_seen] == [org]


def test_choice_is_checked(client, me, app_id):
    request_id, token = screen(client, me, ask(client, app_id))
    assert approve(client, me, request_id, token, can_write=False, can_delete=True).status_code == 422
    assert approve(client, me, request_id, token, space_id="not-mine").status_code == 404
    assert client.post(f"/api/v1/oauth/requests/{request_id}/approve", headers=me, json={}).status_code == 422
    assert approve(client, me, request_id, token, can_delete=True).status_code == 200


# --- who may ask, and what for -----------------------------------------------

def test_unknown_client_or_return_address_is_told_to_the_person_not_redirected(client, app_id):
    for params in ({"client_id": "nobody"}, {"redirect_uri": "https://evil.example/callback"}, {"client_id": None}):
        refused = ask(client, params.pop("client_id", app_id), **params)
        assert refused.status_code == 400 and "location" not in refused.headers
        assert "cannot be made" in refused.text


@pytest.mark.parametrize("params, error", [
    ({"response_type": "token"}, "unsupported_response_type"),
    ({"code_challenge_method": "plain"}, "invalid_request"),
    ({"code_challenge_method": None}, "invalid_request"),
    ({"code_challenge": "short"}, "invalid_request"),
    ({"resource": "https://other.example/mcp"}, "invalid_target"),
])
def test_bad_request_is_told_to_the_client_with_state_and_issuer(client, db, app_id, params, error):
    refused = ask(client, app_id, **params)
    assert refused.status_code == 302 and refused.headers["location"].startswith(REDIRECT + "?")
    answer = answer_of(refused.headers["location"])
    assert (answer["error"], answer["state"], answer["iss"]) == (error, "st-1", settings.api_url)
    assert not db.query(OAuthRequest).count()


def test_resource_may_be_left_out_and_is_ours_then(client, db, me, app_id):
    assert ask(client, app_id, resource=None).status_code == 302
    assert db.query(OAuthRequest).one().resource == settings.mcp_url


# --- the consent screen ------------------------------------------------------

def test_consent_is_for_the_signed_in_person_in_the_browser_that_asked(client, db, me, app_id):
    asked = ask(client, app_id)
    request_id = asked.headers["location"][len(CONSENT):]
    url = f"/api/v1/oauth/requests/{request_id}"

    assert client.get(url).status_code == 401
    request_id, token = screen(client, me, asked)
    # an agent cannot approve another agent's access
    agent = client.post("/api/v1/auth/agents", headers=me, json={"name": "agent"}).json()["token"]
    assert approve(client, bearer(agent), request_id, token).status_code == 403

    # another browser: the same person, signed in, sent a link to a request they did not start
    elsewhere = TestClient(app)
    assert elsewhere.get(url, headers=me).status_code == 404
    assert approve(elsewhere, me, request_id, token).status_code == 404
    assert deny(elsewhere, me, request_id, token).status_code == 404

    assert approve(client, me, request_id, token).status_code == 200


def test_answer_is_taken_only_from_the_screen_shown_to_the_person_signed_in(client, db, me, app_id):
    """Alice has the screen open; Bob signs in in another tab of the same browser. Alice's screen must not grant Bob's data."""
    add_user("bob@example.com")
    bob = session_of(db, "bob@example.com")
    asked = ask(client, app_id)
    request_id, alices = screen(client, me, asked)

    assert approve(client, bob, request_id, alices).status_code == 409
    assert deny(client, bob, request_id, alices).status_code == 409
    assert approve(client, me, request_id, "").status_code == 409
    # Bob reloads the screen: it names Bob now, and its answer is Bob's. Alice's old screen is still only Alice's.
    request_id, bobs = screen(client, bob, asked)
    assert bobs != alices
    assert approve(client, bob, request_id, alices).status_code == 409
    assert approve(client, me, request_id, bobs).status_code == 409
    assert answer_of(approve(client, bob, request_id, bobs).json()["redirect_to"])["code"]
    # and nothing that is shown afterwards changes whose code it is
    assert client.get(f"/api/v1/oauth/requests/{request_id}", headers=me).status_code == 404
    from theself.models import User
    assert db.query(OAuthRequest).one().user_id == db.query(User).filter(User.email == "bob@example.com").one().id


def test_deny_goes_back_with_the_refusal(client, db, me, app_id):
    request_id, token = screen(client, me, ask(client, app_id))
    answer = answer_of(deny(client, me, request_id, token).json()["redirect_to"])
    assert (answer["error"], answer["state"], answer["iss"]) == ("access_denied", "st-1", settings.api_url)
    # answered once
    assert approve(client, me, request_id, token).status_code == 404
    assert client.get(f"/api/v1/oauth/requests/{request_id}", headers=me).status_code == 404


def test_request_is_answered_once_and_in_time(client, db, me, app_id):
    first, token = screen(client, me, ask(client, app_id))
    assert approve(client, me, first, token).status_code == 200
    assert approve(client, me, first, token).status_code == 404

    late, token = screen(client, me, ask(client, app_id))
    db.query(OAuthRequest).filter(OAuthRequest.id == late).update({"expires_at": utcnow() - timedelta(seconds=1)})
    db.commit()
    assert client.get(f"/api/v1/oauth/requests/{late}", headers=me).status_code == 404
    assert approve(client, me, late, token).status_code == 404

    db.query(OAuthRequest).update({"expires_at": utcnow() - timedelta(days=2)})
    db.commit()
    oauth.purge(db)
    assert not db.query(OAuthRequest).count()


# --- the code ----------------------------------------------------------------

def test_code_needs_its_verifier_client_and_return_address(client, db, me, app_id):
    db.add(OAuthClient(client_id="c_other", name="Other", redirect_uris=REDIRECT))
    db.commit()
    answer, verifier = consent(client, me, app_id)
    code = answer["code"]

    for over in ({"code_verifier": pkce()[0]}, {"client_id": "c_other"}, {"redirect_uri": REDIRECT + "/x"}, {"code": code + "x"}):
        refused = exchange(client, app_id, code, verifier, **over)
        assert refused.status_code == 400 and refused.json()["error"] == "invalid_grant", over
    assert exchange(client, app_id, code, verifier, resource="https://other.example/mcp").json()["error"] == "invalid_target"
    assert exchange(client, app_id, code, verifier, code_verifier="").json()["error"] == "invalid_request"
    assert not db.query(AgentGrant).count()
    # none of that used the code up
    assert exchange(client, app_id, code, verifier).status_code == 200


def test_code_expires_in_a_minute(client, db, me, app_id):
    answer, verifier = consent(client, me, app_id)
    assert timedelta(seconds=50) < db.query(OAuthRequest).one().code_expires_at - utcnow() <= timedelta(minutes=1)
    db.query(OAuthRequest).update({"code_expires_at": utcnow() - timedelta(seconds=1)})
    db.commit()
    assert exchange(client, app_id, answer["code"], verifier).json()["error"] == "invalid_grant"


def test_code_presented_twice_revokes_what_it_gave(client, db, me, app_id):
    answer, verifier = consent(client, me, app_id)
    tokens = exchange(client, app_id, answer["code"], verifier).json()
    assert works(client, tokens["access_token"])

    again = exchange(client, app_id, answer["code"], verifier)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"
    assert db.query(AgentGrant).one().status == GRANT_REVOKED
    assert not works(client, tokens["access_token"])


def test_code_presented_again_while_the_first_exchange_is_under_way(client, db, me, app_id, monkeypatch):
    """The second presentation arrives after the code is claimed and before the grant exists: the first must not get tokens."""
    answer, verifier = consent(client, me, app_id)
    issue = agents.issue_oauth_grant
    second = {}

    def issue_after_a_replay(*args, **kwargs):
        second["answer"] = exchange(client, app_id, answer["code"], verifier)
        return issue(*args, **kwargs)

    monkeypatch.setattr(agents, "issue_oauth_grant", issue_after_a_replay)
    first = exchange(client, app_id, answer["code"], verifier)
    assert first.status_code == 400 and second["answer"].status_code == 400
    assert first.json()["error"] == second["answer"].json()["error"] == "invalid_grant"
    db.expire_all()
    assert [grant.status for grant in db.query(AgentGrant)] == [GRANT_REVOKED]


def test_two_connections_made_at_once_leave_at_most_one(client, db, me, app_id, monkeypatch):
    one, verifier_one = consent(client, me, app_id)
    two, verifier_two = consent(client, me, app_id)
    issue = agents.issue_oauth_grant
    inner = {}

    def issue_with_another_exchange_in_between(*args, **kwargs):
        if not inner:
            inner["tokens"] = None
            inner["tokens"] = exchange(client, app_id, two["code"], verifier_two).json()
        return issue(*args, **kwargs)

    monkeypatch.setattr(agents, "issue_oauth_grant", issue_with_another_exchange_in_between)
    outer = exchange(client, app_id, one["code"], verifier_one).json()
    db.expire_all()
    assert [grant.status for grant in db.query(AgentGrant)].count(GRANT_ACTIVE) == 1
    assert [works(client, tokens["access_token"]) for tokens in (inner["tokens"], outer)] == [False, True]


def test_connection_replaced_while_it_was_being_made_gets_no_tokens(client, db, me, app_id, monkeypatch):
    """Another connection finished between this one's grant and its turn to replace: it must not end that one, nor pass off dead tokens."""
    one, verifier_one = consent(client, me, app_id)
    two, verifier_two = consent(client, me, app_id)
    issue = agents.issue_oauth_grant
    inner = {}

    def issue_then_let_the_other_finish(*args, **kwargs):
        made = issue(*args, **kwargs)
        if not inner:
            inner["answer"] = None
            inner["answer"] = exchange(client, app_id, two["code"], verifier_two)
        return made

    monkeypatch.setattr(agents, "issue_oauth_grant", issue_then_let_the_other_finish)
    outer = exchange(client, app_id, one["code"], verifier_one)
    assert outer.status_code == 400 and outer.json()["error"] == "invalid_grant"
    assert inner["answer"].status_code == 200 and works(client, inner["answer"].json()["access_token"])
    db.expire_all()
    assert sorted(grant.status for grant in db.query(AgentGrant)) == [GRANT_ACTIVE, GRANT_REVOKED]


def test_replay_ends_the_grant_even_if_its_clean_up_fails(client, db, me, app_id, monkeypatch):
    answer, verifier = consent(client, me, app_id)
    tokens = exchange(client, app_id, answer["code"], verifier).json()

    def fail(control, grant_id):
        raise RuntimeError("MySQL went away")

    # (a context of its own: undoing the test's patches would bring back the real provisioner)
    with monkeypatch.context() as broken:
        broken.setattr(agents, "finish_revoking", fail)
        assert exchange(client, app_id, answer["code"], verifier).json()["error"] == "invalid_grant"
        assert not works(client, tokens["access_token"])
        assert renew(client, app_id, tokens["refresh_token"]).json()["error"] == "invalid_grant"
    agents.reconcile_grants(db)
    db.expire_all()
    assert db.query(AgentGrant).one().status == GRANT_REVOKED


def test_exchange_that_fails_half_way_leaves_no_access(client, db, me, app_id, monkeypatch):
    answer, verifier = consent(client, me, app_id)
    connect(client, me, app_id)  # an earlier connection, whose revocation will fail
    revoke = agents.revoke_grant
    calls = []

    def revoke_failing_once(control, grant_id):
        calls.append(grant_id)
        if len(calls) == 1:
            raise RuntimeError("the database went away")
        return revoke(control, grant_id)

    monkeypatch.setattr(agents, "revoke_grant", revoke_failing_once)
    with pytest.raises(RuntimeError):
        exchange(client, app_id, answer["code"], verifier)
    db.expire_all()
    # the new grant was taken back; the earlier connection is as it was
    assert sorted(grant.status for grant in db.query(AgentGrant)) == [GRANT_ACTIVE, GRANT_REVOKED]
    assert db.query(AgentGrant).filter(AgentGrant.status == GRANT_REVOKED).one().id == calls[1]


def test_token_endpoint_speaks_oauth(client, app_id):
    assert client.post(TOKEN, data={"grant_type": "password"}).json()["error"] == "unsupported_grant_type"
    assert client.post(TOKEN, data={}).json()["error"] == "unsupported_grant_type"
    assert client.post(TOKEN, data={"grant_type": "refresh_token"}).json()["error"] == "invalid_request"
    assert client.post(TOKEN, data={"grant_type": "refresh_token", "refresh_token": "ts_nothing"}).json()["error"] == "invalid_grant"


def test_client_may_name_itself_in_a_basic_header(client, me, app_id):
    answer, verifier = consent(client, me, app_id)
    basic = base64.b64encode(f"{app_id}:".encode()).decode()
    response = client.post(TOKEN, headers={"Authorization": f"Basic {basic}"}, data={
        "grant_type": "authorization_code", "code": answer["code"], "redirect_uri": REDIRECT, "code_verifier": verifier,
    })
    assert response.status_code == 200, response.text


# --- refreshing --------------------------------------------------------------

def test_refresh_gives_a_new_pair_for_the_same_grant(client, db, me, app_id):
    first = connect(client, me, app_id)
    second = renew(client, app_id, first["refresh_token"])
    assert second.status_code == 200, second.text
    second = second.json()
    assert second["access_token"] != first["access_token"] and second["refresh_token"] != first["refresh_token"]
    assert works(client, second["access_token"]) and works(client, first["access_token"])  # the old one lives out its hour
    grant = db.query(AgentGrant).one()
    assert grant.status == GRANT_ACTIVE and grant.last_used_at
    old = db.query(AgentCredential).filter(AgentCredential.type == CREDENTIAL_REFRESH, AgentCredential.revoked_at.isnot(None)).one()
    assert old.replaced_by

    # another client cannot use it
    assert renew(client, "c_other", second["refresh_token"]).json()["error"] == "invalid_grant"
    # an access token is not a refresh token
    assert renew(client, app_id, second["access_token"]).json()["error"] == "invalid_grant"
    assert db.query(AgentGrant).one().status == GRANT_ACTIVE


def test_repeat_right_after_a_refresh_is_a_lost_answer(client, db, me, app_id):
    first = connect(client, me, app_id)
    second = renew(client, app_id, first["refresh_token"]).json()
    repeated = renew(client, app_id, first["refresh_token"])
    assert repeated.status_code == 200
    assert works(client, repeated.json()["access_token"]) and works(client, second["access_token"])
    # both pairs go on
    assert renew(client, app_id, repeated.json()["refresh_token"]).status_code == 200
    assert renew(client, app_id, second["refresh_token"]).status_code == 200
    assert db.query(AgentGrant).one().status == GRANT_ACTIVE


def test_replaced_refresh_token_presented_later_revokes_the_grant(client, db, me, app_id):
    first = connect(client, me, app_id)
    second = renew(client, app_id, first["refresh_token"]).json()
    db.query(AgentCredential).filter(AgentCredential.replaced_by.isnot(None)).update(
        {"revoked_at": utcnow() - oauth.REFRESH_GRACE - timedelta(seconds=1)}
    )
    db.commit()

    stolen = renew(client, app_id, first["refresh_token"])
    assert stolen.status_code == 400 and stolen.json()["error"] == "invalid_grant"
    db.expire_all()
    assert db.query(AgentGrant).one().status == GRANT_REVOKED
    assert not works(client, second["access_token"])
    assert renew(client, app_id, second["refresh_token"]).json()["error"] == "invalid_grant"


def test_replaced_refresh_token_is_known_for_as_long_as_the_grant_lives(client, db, me, app_id):
    first = connect(client, me, app_id)
    second = renew(client, app_id, first["refresh_token"]).json()
    db.query(AgentCredential).filter(AgentCredential.replaced_by.isnot(None)).update({"revoked_at": utcnow() - timedelta(days=400)})
    db.commit()
    agents.reconcile_grants(db)

    assert renew(client, app_id, first["refresh_token"]).json()["error"] == "invalid_grant"
    db.expire_all()
    assert db.query(AgentGrant).one().status == GRANT_REVOKED
    assert not works(client, second["access_token"])
    # once the grant has been over for a day its secrets go
    db.query(AgentGrant).update({"revoked_at": utcnow() - timedelta(days=2)})
    db.commit()
    agents.reconcile_grants(db)
    assert not db.query(AgentCredential).count()


def test_refresh_does_not_revive_a_connection_unused_for_too_long(client, db, me, app_id):
    """Between the day it ran out and the sweep that revokes it."""
    tokens = connect(client, me, app_id)
    db.query(AgentGrant).update({"created_at": utcnow() - agents.OAUTH_IDLE - timedelta(minutes=1)})
    db.commit()
    assert renew(client, app_id, tokens["refresh_token"]).json()["error"] == "invalid_grant"
    db.expire_all()
    assert db.query(AgentGrant).one().status == GRANT_REVOKED


def test_refresh_stops_when_the_owner_left_the_space(client, db, me, org, app_id):
    from theself.models import Membership
    tokens = connect(client, me, app_id, space_id=org)
    db.query(Membership).filter(Membership.space_id == org).delete()
    db.commit()
    assert renew(client, app_id, tokens["refresh_token"]).json()["error"] == "invalid_grant"


# --- connections come and go -------------------------------------------------

def test_connecting_again_replaces_the_connection(client, db, me, app_id):
    db.add(OAuthClient(client_id="c_other", name="Other", redirect_uris=REDIRECT))
    db.commit()
    personal = client.post("/api/v1/auth/agents", headers=me, json={"name": "Claude Code"}).json()
    other = connect(client, me, "c_other")
    first = connect(client, me, app_id)
    second = connect(client, me, app_id)

    assert not works(client, first["access_token"])
    assert renew(client, app_id, first["refresh_token"]).json()["error"] == "invalid_grant"
    # the new one, another application's, and a token issued in Settings are not touched
    assert works(client, second["access_token"]) and works(client, other["access_token"]) and works(client, personal["token"])
    assert sorted(grant["name"] for grant in client.get("/api/v1/auth/agents", headers=me).json()) == ["Claude Code", "Other", "Test App"]


def test_another_persons_connection_is_not_replaced(client, db, me, app_id):
    add_user("other@example.com")
    theirs = connect(client, session_of(db, "other@example.com"), app_id)
    mine = connect(client, me, app_id)
    assert works(client, theirs["access_token"]) and works(client, mine["access_token"])


def test_unused_connection_is_revoked_and_dead_secrets_are_forgotten(client, db, me, app_id):
    personal = client.post("/api/v1/auth/agents", headers=me, json={"name": "Claude Code"}).json()
    tokens = connect(client, me, app_id)
    renewed = renew(client, app_id, tokens["refresh_token"]).json()
    long_ago = utcnow() - agents.OAUTH_IDLE - timedelta(days=1)

    # used recently: stays, though it was made long ago
    db.query(AgentGrant).update({"created_at": long_ago})
    db.commit()
    agents.reconcile_grants(db)
    assert works(client, renewed["access_token"])

    # the access tokens ran out days ago: forgotten; the replaced refresh token is kept, to know it if it comes back
    db.query(AgentCredential).filter(AgentCredential.type == CREDENTIAL_ACCESS).update({"expires_at": utcnow() - timedelta(days=2)})
    db.commit()
    agents.reconcile_grants(db)
    assert {credential.type for credential in db.query(AgentCredential)} == {"personal", CREDENTIAL_REFRESH}
    assert db.query(AgentCredential).filter(AgentCredential.type == CREDENTIAL_REFRESH).count() == 2

    db.query(AgentGrant).update({"last_used_at": long_ago})
    db.commit()
    agents.reconcile_grants(db)
    db.expire_all()
    assert {grant.kind: grant.status for grant in db.query(AgentGrant)} == {"oauth": GRANT_REVOKED, "personal": GRANT_ACTIVE}
    assert works(client, personal["token"])
    assert renew(client, app_id, renewed["refresh_token"]).json()["error"] == "invalid_grant"


# --- a client that names its metadata document -------------------------------

DOCUMENT = "https://chatgpt.com/oauth/client.json"


class Answer:
    def __init__(self, body, status_code=200):
        self._body, self.status_code = body, status_code
        self.content = repr(body).encode()

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.fixture
def documents(monkeypatch):
    """What the addresses of metadata documents answer; `documents.asked` lists the requests made."""
    class Documents(dict):
        asked: list[str] = []

    served = Documents({DOCUMENT: Answer({"client_id": DOCUMENT, "client_name": "ChatGPT", "redirect_uris": [REDIRECT]})})
    served.asked = []

    def get(address, **options):
        served.asked.append(address)
        # a redirect is an answer, never followed: the document must be at the address the client named
        assert options["follow_redirects"] is False and options["timeout"]
        return served.get(address) or Answer({}, 404)

    monkeypatch.setattr(oauth.httpx, "get", get)
    return served


def test_client_known_by_its_metadata_document(client, db, me, documents):
    tokens = connect(client, me, DOCUMENT)
    grant = db.query(AgentGrant).one()
    assert (grant.name, grant.client_id) == ("ChatGPT", DOCUMENT)
    assert works(client, tokens["access_token"])
    assert renew(client, DOCUMENT, tokens["refresh_token"]).status_code == 200
    assert not db.query(OAuthClient).count()
    # read once, then believed for a while
    connect(client, me, DOCUMENT)
    assert documents.asked == [DOCUMENT]


@pytest.mark.parametrize("client_id", [
    "https://evil.example/oauth/client.json",        # a host that may not be a client
    "http://chatgpt.com/oauth/client.json",          # not https
    "https://chatgpt.com.evil.example/client.json",
    "https://chatgpt.com@evil.example/client.json",
    "https://chatgpt.com:8443/oauth/client.json",
    "https://chatgpt.com/",                          # no document
    "https://chatgpt.com/oauth/client.json#x",
])
def test_documents_are_read_only_from_the_hosts_named(client, documents, client_id):
    documents[client_id] = Answer({"client_id": client_id, "redirect_uris": [REDIRECT]})
    assert ask(client, client_id).status_code == 400
    assert documents.asked == []


@pytest.mark.parametrize("document", [
    Answer({"client_id": "https://chatgpt.com/oauth/other.json", "redirect_uris": [REDIRECT]}),  # another client's
    Answer({"client_id": DOCUMENT}),
    Answer({"client_id": DOCUMENT, "redirect_uris": "https://client.example/callback"}),
    Answer(["not", "an", "object"]),
    Answer(ValueError("not JSON")),
    Answer({"client_id": DOCUMENT, "redirect_uris": [REDIRECT]}, status_code=302),
    Answer({"client_id": DOCUMENT, "redirect_uris": [REDIRECT]}, status_code=403),
])
def test_wrong_document_is_no_client(client, documents, document):
    documents[DOCUMENT] = document
    assert ask(client, DOCUMENT).status_code == 400
    # and the failure is not asked for again at once
    assert ask(client, DOCUMENT).status_code == 400
    assert documents.asked == [DOCUMENT]


def test_return_address_must_be_in_the_document(client, documents):
    assert ask(client, DOCUMENT, redirect_uri="https://chatgpt.com/elsewhere").status_code == 400


# --- signing in on the way ---------------------------------------------------

@pytest.fixture
def google(monkeypatch):
    """Google's side of the sign-in, without Google."""
    async def authorize_redirect(request, redirect_uri):
        from starlette.responses import RedirectResponse
        return RedirectResponse("https://accounts.google.example/")

    async def authorize_access_token(request):
        return {"userinfo": {"email": TEST_USER_EMAIL, "sub": "google-sub-1", "email_verified": True, "name": "Test User"}}

    monkeypatch.setattr(settings, "google_client_id", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes.oauth.google, "authorize_redirect", authorize_redirect)
    monkeypatch.setattr(auth_routes.oauth.google, "authorize_access_token", authorize_access_token)


def test_a_refused_google_account_returns_to_the_login_page(db, google, monkeypatch):
    async def stranger(request):
        return {"userinfo": {"email": "stranger@example.com", "sub": "google-sub-9", "email_verified": True}}

    monkeypatch.setattr(auth_routes.oauth.google, "authorize_access_token", stranger)
    monkeypatch.setattr(settings, "allowed_email", "")
    browser = TestClient(app)
    refused = browser.get("/api/v1/auth/callback", follow_redirects=False)
    assert refused.status_code == 302
    assert refused.headers["location"] == f"{settings.frontend_url}/login?error=access_denied"
    assert "auth_token=" not in refused.headers.get("set-cookie", "")


def test_sign_in_without_a_google_client_returns_to_the_login_page(client, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "")
    refused = client.get("/api/v1/auth/google", follow_redirects=False)
    assert refused.status_code == 302
    assert refused.headers["location"] == f"{settings.frontend_url}/login?error=google_not_configured"


def test_sign_in_on_the_way_returns_to_the_consent_screen(client, db, app_id, google):
    request_id = ask(client, app_id).headers["location"][len(CONSENT):]
    assert client.get(f"/api/v1/oauth/requests/{request_id}").status_code == 401

    assert client.get("/api/v1/auth/google", params={"oauth_request": request_id}, follow_redirects=False).status_code == 307
    back = client.get("/api/v1/auth/callback", follow_redirects=False)
    assert back.status_code == 302 and back.headers["location"] == CONSENT + request_id
    assert "auth_token=" in back.headers["set-cookie"]

    # signed in by the cookie now: the screen opens, and the next sign-in goes home as before
    assert client.get(f"/api/v1/oauth/requests/{request_id}").status_code == 200
    client.get("/api/v1/auth/google", follow_redirects=False)
    assert client.get("/api/v1/auth/callback", follow_redirects=False).headers["location"] == settings.frontend_url


def test_sign_in_returns_only_to_a_request_of_this_browser(client, db, app_id, google):
    request_id = ask(client, app_id).headers["location"][len(CONSENT):]
    elsewhere = TestClient(app)
    for wanted in (request_id, "https://evil.example/", "../../x"):
        elsewhere.get("/api/v1/auth/google", params={"oauth_request": wanted}, follow_redirects=False)
        assert elsewhere.get("/api/v1/auth/callback", follow_redirects=False).headers["location"] == settings.frontend_url
