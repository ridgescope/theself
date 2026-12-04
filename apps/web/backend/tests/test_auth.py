"""Sign-in with a Google ID token: the token is verified locally against Google's keys."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from theself.config import DEV_JWT_SECRET, Settings, settings
from theself.routers import auth as auth_router

CLIENT_ID = "test-client-id.apps.googleusercontent.com"
ALLOWED = "owner@example.com"

google_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJWKClient:
    """Stands in for Google's key endpoint and always serves google_key's public half."""

    def get_signing_key_from_jwt(self, token):
        class Key:
            key = google_key.public_key()
        return Key()


@pytest.fixture(autouse=True)
def google(monkeypatch):
    monkeypatch.setattr(auth_router, "google_jwks_client", FakeJWKClient())
    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "allowed_email", ALLOWED)


def make_token(key=google_key, **overrides):
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "1234567890",
        "email": ALLOWED, "email_verified": True, "name": "Owner",
        "iat": now, "exp": now + 3600,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


def login(client, token):
    return client.post("/api/v1/auth/google/mobile", json={"id_token": token})


def test_valid_token_logs_in_and_issues_usable_jwt(client):
    from theself.auth import decode_jwt_token

    response = login(client, make_token())
    assert response.status_code == 200
    payload = decode_jwt_token(response.json()["token"])
    assert payload["email"] == ALLOWED


@pytest.mark.parametrize("overrides,status", [
    ({"aud": "someone-else.apps.googleusercontent.com"}, 401),
    ({"iss": "https://evil.example.com"}, 401),
    ({"exp": int(time.time()) - 3600}, 401),
    ({"email_verified": False}, 403),
    ({"email_verified": None}, 403),
    ({"email": "intruder@example.com"}, 403),
    ({"email": None}, 400),
])
def test_rejected_tokens(client, overrides, status):
    assert login(client, make_token(**overrides)).status_code == status


def test_token_signed_by_another_key_is_rejected(client):
    assert login(client, make_token(key=other_key)).status_code == 401


def test_unsigned_and_garbage_tokens_are_rejected(client):
    unsigned = jwt.encode({"aud": CLIENT_ID, "email": ALLOWED, "email_verified": True}, key=None, algorithm="none")
    assert login(client, unsigned).status_code == 401

    class Broken:
        def get_signing_key_from_jwt(self, token):
            raise jwt.DecodeError("not a token")
    auth_router.google_jwks_client = Broken()
    assert login(client, "garbage").status_code == 401


def test_unreachable_google_is_a_503_not_a_500(client):
    class Offline:
        def get_signing_key_from_jwt(self, token):
            raise jwt.PyJWKClientConnectionError("offline")
    auth_router.google_jwks_client = Offline()
    assert login(client, make_token()).status_code == 503


REAL_SECRET = "s" * 40
REAL_KEY = "k" * 40


def test_default_secret_is_refused_outside_localhost():
    Settings(jwt_secret=DEV_JWT_SECRET, cookie_domain="localhost").check()
    Settings(jwt_secret=REAL_SECRET, space_master_key=REAL_KEY, cookie_domain=".example.com").check()
    with pytest.raises(RuntimeError):
        Settings(jwt_secret=DEV_JWT_SECRET, space_master_key=REAL_KEY, cookie_domain=".example.com").check()
    # The key the per-user database passwords are derived from must be set as well
    with pytest.raises(RuntimeError):
        Settings(jwt_secret=REAL_SECRET, cookie_domain=".example.com").check()


@pytest.mark.parametrize("weak", ["", "   ", "short"])
def test_empty_or_short_secrets_are_refused_outside_localhost(weak):
    with pytest.raises(RuntimeError):
        Settings(jwt_secret=weak, space_master_key=REAL_KEY, cookie_domain=".example.com").check()
    with pytest.raises(RuntimeError):
        Settings(jwt_secret=REAL_SECRET, space_master_key=weak, cookie_domain=".example.com").check()


def test_proxy_headers_middleware_is_outermost_and_cors_has_no_extra_origins():
    from theself.main import app
    names = [m.cls.__name__ for m in app.user_middleware]
    assert names[0] == "ProxyHeadersMiddleware"
    cors = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
    assert cors.kwargs["allow_origins"] == [settings.frontend_url]


def test_session_cookie_key_differs_from_jwt_secret():
    s = Settings(jwt_secret="a-real-secret")
    assert s.session_secret != s.jwt_secret
    assert s.session_secret == Settings(jwt_secret="a-real-secret").session_secret


def test_api_documents_are_served_on_a_development_machine_only():
    from theself.main import docs_urls
    assert docs_urls(Settings(cookie_domain="localhost")) == {
        "docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json",
    }
    assert docs_urls(Settings(cookie_domain=".example.com")) == {"docs_url": None, "redoc_url": None, "openapi_url": None}


def test_mcp_endpoint_accepts_the_host_of_the_api_and_this_machine():
    assert Settings(api_url="https://api.example.com").mcp_hosts == [
        "api.example.com", "api.example.com:*", "localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*",
    ]
    assert Settings(api_url="http://localhost:20001").mcp_hosts == ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    assert Settings(api_url="https://api.example.com", mcp_allowed_hosts=" a.example , b.example:* ").mcp_hosts == ["a.example", "b.example:*"]
