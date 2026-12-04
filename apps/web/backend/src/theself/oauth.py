"""The OAuth authorization server of the MCP endpoint: how an application such as ChatGPT gets access.

    the client                         this server                          the person
    GET /oauth/authorize  ─────────►  `start`: checks the client, the
                                      return address, PKCE, the resource;
                                      keeps the request     ──────────────►  the consent screen (web app)
                                      `approve` / `deny`    ◄──────────────  space and rights, or no
    return address ?code= ◄─────────
    POST /oauth/token (code) ──────►  `exchange_code`: the code is good once; an agent grant
                                      (`agents.py`, kind "oauth") with an access and a refresh token
    POST /oauth/token (refresh) ───►  `refresh`: a new pair; the old refresh token is replaced

What is given is an agent grant like the ones issued in Settings: the same
rights, the same MySQL account for a grant of one space, revoked in the same
place. Tokens are opaque (`ts_...`), stored as hashes (`agent_credentials`).

Who can be a client: an application whose client id is the address of its
metadata document on a host named in `OAUTH_CLIENT_HOSTS`, or one entered by
hand (below). There is no open registration. Clients are public: no secret,
PKCE (S256) always.

Command line:

    uv run python -m theself.oauth add-client --name <name> --redirect-uri <address> [--redirect-uri ...]
    uv run python -m theself.oauth list-clients
    uv run python -m theself.oauth remove-client --id <client id>
"""
import argparse
import base64
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy.orm import Session

from . import agents
from .config import settings
from .models import AgentCredential, AgentGrant, Membership, OAuthClient, OAuthRequest, Space, User
from .models.control import (
    CREDENTIAL_ACCESS, CREDENTIAL_REFRESH, GRANT_ACTIVE, GRANT_OAUTH, OAUTH_APPROVED, OAUTH_DENIED, OAUTH_PENDING,
    OAUTH_REPLAYED, OAUTH_USED,
)
from .timeutil import utcnow

logger = logging.getLogger(__name__)

REQUEST_LIFETIME = timedelta(minutes=10)   # to sign in and answer the consent screen
CODE_LIFETIME = timedelta(minutes=1)
ACCESS_LIFETIME = timedelta(hours=1)
# A refresh token presented again within this time of being replaced is a repeat
# after a lost answer, and gets a new pair. Later it is taken for a stolen one.
REFRESH_GRACE = timedelta(seconds=60)
REQUESTS_KEPT = timedelta(days=1)

DOCUMENT_TIMEOUT = 5.0
DOCUMENT_MAX_BYTES = 64 * 1024
DOCUMENT_CACHED = 3600.0      # seconds a client's metadata document is believed
DOCUMENT_FAILURE_CACHED = 60.0


@dataclass(frozen=True)
class Client:
    client_id: str
    name: str
    redirect_uris: tuple[str, ...]


class UnknownClient(Exception):
    """The client or its return address is not known: the person is told, nobody is redirected anywhere."""


class Refused(Exception):
    """An error the client is told about (RFC 6749, 4.1.2.1 for a request; 5.2 at the token endpoint)."""

    def __init__(self, error: str, description: str):
        super().__init__(description)
        self.error, self.description = error, description
        # Set for a refused authorization request: where the client is told
        self.redirect_uri: str | None = None
        self.state: str | None = None


# --- clients -----------------------------------------------------------------

_documents: dict[str, tuple[float, Client | None]] = {}


def _document_address(client_id: str) -> str | None:
    """`client_id` if it is the address of a metadata document on a host that may be a client."""
    try:
        parts = urlsplit(client_id)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.hostname.lower() not in settings.oauth_hosts:
        return None
    # Nothing that makes the address mean another place than it reads
    if port not in (None, 443) or parts.username or parts.password or parts.fragment or not parts.path.strip("/"):
        return None
    return client_id


def _fetch_document(address: str) -> Client | None:
    try:
        response = httpx.get(address, timeout=DOCUMENT_TIMEOUT, follow_redirects=False, headers={"Accept": "application/json"})
        if response.status_code != 200 or len(response.content) > DOCUMENT_MAX_BYTES:
            logger.warning("client metadata %s: status %s, %s bytes", address, response.status_code, len(response.content))
            return None
        document = response.json()
    except (httpx.HTTPError, ValueError):
        logger.warning("client metadata %s could not be read", address, exc_info=True)
        return None
    uris = document.get("redirect_uris") if isinstance(document, dict) else None
    # The document must say it is this client's: one copied to another address is not
    if not isinstance(uris, list) or not uris or not all(isinstance(uri, str) for uri in uris) or document.get("client_id") != address:
        logger.warning("client metadata %s is not a document of that client", address)
        return None
    name = document.get("client_name")
    return Client(address, name[:255] if isinstance(name, str) and name.strip() else urlsplit(address).hostname, tuple(uris))


def find_client(control: Session, client_id: str) -> Client | None:
    row = control.query(OAuthClient).filter(OAuthClient.client_id == client_id).first()
    if row:
        return Client(row.client_id, row.name, tuple(uri for uri in row.redirect_uris.split("\n") if uri))
    address = _document_address(client_id)
    if not address:
        return None
    cached = _documents.get(address)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    client = _fetch_document(address)
    if len(_documents) > 200:
        _documents.clear()
    _documents[address] = (time.monotonic() + (DOCUMENT_CACHED if client else DOCUMENT_FAILURE_CACHED), client)
    return client


# --- the authorization request -----------------------------------------------

def redirect_back(redirect_uri: str, **params: str | None) -> str:
    """The client's return address with the answer. Every answer names this server (`iss`, RFC 9207)."""
    parts = urlsplit(redirect_uri)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query += [(key, value) for key, value in params.items() if value is not None]
    query.append(("iss", settings.api_url))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _same_resource(given: str) -> bool:
    return given.rstrip("/") == settings.mcp_url.rstrip("/")


def start(control: Session, params) -> OAuthRequest:
    """Check an authorization request and keep it. Commits.

    Raises UnknownClient when there is nobody safe to answer, and Refused (with
    `redirect_uri` and `state` set on it) when the client can be told.
    """
    client_id, redirect_uri = params.get("client_id"), params.get("redirect_uri")
    client = find_client(control, client_id) if client_id else None
    if not client:
        raise UnknownClient("This application is not known here.")
    if not redirect_uri and len(client.redirect_uris) == 1:
        redirect_uri = client.redirect_uris[0]
    if redirect_uri not in client.redirect_uris:
        raise UnknownClient("The address this application asks to return to is not one of its own.")

    def refuse(error: str, description: str) -> Refused:
        refused = Refused(error, description)
        refused.redirect_uri, refused.state = redirect_uri, params.get("state")
        return refused

    if params.get("response_type") != "code":
        raise refuse("unsupported_response_type", "response_type must be code")
    challenge = params.get("code_challenge")
    if not challenge or params.get("code_challenge_method") != "S256":
        raise refuse("invalid_request", "PKCE is required: code_challenge with code_challenge_method=S256")
    if not 43 <= len(challenge) <= 128:
        raise refuse("invalid_request", "code_challenge has the wrong length")
    resource = params.get("resource")
    if resource and not _same_resource(resource):
        raise refuse("invalid_target", f"This server gives access to {settings.mcp_url} only")
    scope, state = params.get("scope"), params.get("state")
    if (scope and len(scope) > 500) or (state and len(state) > 4000):
        raise refuse("invalid_request", "scope or state is too long")

    request = OAuthRequest(
        client_id=client.client_id, client_name=client.name, redirect_uri=redirect_uri, state=state,
        code_challenge=challenge, resource=settings.mcp_url, scope=scope, expires_at=utcnow() + REQUEST_LIFETIME,
    )
    control.add(request)
    control.commit()
    return request


def pending(control: Session, request_id: str) -> OAuthRequest | None:
    """A request that can still be answered."""
    request = control.get(OAuthRequest, request_id)
    if not request or request.status != OAUTH_PENDING or request.expires_at <= utcnow():
        return None
    return request


def consent_token(request_id: str, user: User) -> str:
    """What the consent screen shown to `user` sends back with the answer.

    It ties an answer to the person the screen named: a screen left open while
    another account signs in in the same browser holds the token of the first
    person, and its answer is not taken as the second's.
    """
    return hmac.new(settings.session_secret.encode(), f"consent:{request_id}:{user.id}".encode(), hashlib.sha256).hexdigest()


def _answer(control: Session, request: OAuthRequest, values: dict) -> bool:
    """Pending -> answered, once: of two answers (a double click, two tabs) one wins."""
    requests = OAuthRequest.__table__
    done = control.execute(requests.update().where(
        requests.c.id == request.id, requests.c.status == OAUTH_PENDING, requests.c.expires_at > utcnow(),
    ).values(**values))
    control.commit()
    return done.rowcount == 1


def approve(control: Session, request: OAuthRequest, user: User, space: Space | None, can_write: bool, can_delete: bool) -> str | None:
    """Record the person's yes and return the address to send them back to, with the code. None: no longer pending."""
    code = secrets.token_urlsafe(32)
    redirect_uri, state = request.redirect_uri, request.state
    answered = _answer(control, request, {
        "status": OAUTH_APPROVED, "user_id": user.id, "space_id": space.id if space else None,
        "can_write": can_write, "can_delete": bool(can_write and can_delete),
        "code_hash": hashlib.sha256(code.encode()).hexdigest(), "code_expires_at": utcnow() + CODE_LIFETIME,
    })
    return redirect_back(redirect_uri, code=code, state=state) if answered else None


def deny(control: Session, request: OAuthRequest) -> str | None:
    redirect_uri, state = request.redirect_uri, request.state
    answered = _answer(control, request, {"status": OAUTH_DENIED})
    if not answered:
        return None
    return redirect_back(redirect_uri, error="access_denied", error_description="The request was denied", state=state)


# --- tokens ------------------------------------------------------------------

def _tokens(access: str, refresh_token: str, scope: str | None = None) -> dict:
    answer = {
        "access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_LIFETIME.total_seconds()),
        "refresh_token": refresh_token,
    }
    if scope:
        answer["scope"] = scope
    return answer


def _challenge_of(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _replayed(control: Session, request_id: str) -> None:
    """A code came a second time: whoever holds what the first exchange gave may not be the client. Commits.

    The mark on the request and the end of the grant are one commit: after it
    nothing of the grant authenticates, whatever happens to the clean-up (the
    reconciler finishes a grant left REVOKING). If the first exchange has not
    made the grant yet, it finds the mark when it has.
    """
    request = control.query(OAuthRequest).filter(OAuthRequest.id == request_id).with_for_update().populate_existing().one()
    request.status = OAUTH_REPLAYED
    grant_id = request.grant_id
    ended = bool(grant_id) and agents.mark_revoking(control, grant_id)
    control.commit()
    logger.warning("authorization code of request %s was presented again: revoking grant %s", request_id, grant_id)
    if ended:
        try:
            agents.finish_revoking(control, grant_id)
        except Exception:
            control.rollback()
            logger.exception("grant %s is revoked but not cleaned up; the reconciler will", grant_id)


def exchange_code(
    control: Session, client_id: str | None, code: str | None, redirect_uri: str | None,
    code_verifier: str | None, resource: str | None,
) -> dict:
    """A code for an agent grant and its first tokens. Commits. Raises Refused.

    The grant is made here, not at the consent: a code that is never exchanged
    leaves nothing behind. The code is claimed first, together with the id the
    grant will have, so that a second presentation of the code (now, or in a
    year) finds the grant and revokes it. Earlier grants the same person gave
    the same client are revoked: connecting again replaces the connection.
    """
    if not code or not code_verifier or not client_id:
        raise Refused("invalid_request", "code, code_verifier and client_id are required")
    invalid = Refused("invalid_grant", "The authorization code is not valid")
    request = control.query(OAuthRequest).filter(
        OAuthRequest.code_hash == hashlib.sha256(code.encode()).hexdigest()
    ).first()
    if not request or request.client_id != client_id:
        raise invalid
    request_id = request.id
    if request.status in (OAUTH_USED, OAUTH_REPLAYED):
        _replayed(control, request_id)
        raise invalid
    if request.status != OAUTH_APPROVED or not request.code_expires_at or request.code_expires_at <= utcnow():
        raise invalid
    if redirect_uri is not None and redirect_uri != request.redirect_uri:
        raise invalid
    if not secrets.compare_digest(_challenge_of(code_verifier), request.code_challenge):
        raise invalid
    if resource and not _same_resource(resource):
        raise Refused("invalid_target", f"This server gives access to {settings.mcp_url} only")

    grant_id = str(uuid.uuid4())
    requests = OAuthRequest.__table__
    claimed = control.execute(requests.update().where(
        requests.c.id == request_id, requests.c.status == OAUTH_APPROVED,
    ).values(status=OAUTH_USED, grant_id=grant_id))
    control.commit()
    if claimed.rowcount != 1:
        # Another exchange of this code got there first: this one is the second presentation
        _replayed(control, request_id)
        raise invalid

    request = control.get(OAuthRequest, request_id)
    scope = request.scope
    user = control.get(User, request.user_id)
    space = control.get(Space, request.space_id) if request.space_id else None
    if not user or (request.space_id and not space):
        raise invalid
    user_id = user.id
    try:
        _grant, access, refresh_token = agents.issue_oauth_grant(
            control, user, request.client_name, space, bool(request.can_write), bool(request.can_delete),
            grant_id=grant_id, client_id=client_id, resource=request.resource,
            access_expires_at=utcnow() + ACCESS_LIFETIME,
        )
    except agents.NotAMember:
        raise invalid

    def still_mine() -> bool:
        """The grant is alive and its code came once: neither a replay nor another connection ended it meanwhile."""
        control.rollback()
        alive = control.query(AgentGrant.status).filter(AgentGrant.id == grant_id).with_for_update().scalar() == GRANT_ACTIVE
        once = control.query(OAuthRequest.status).filter(OAuthRequest.id == request_id).with_for_update().scalar() == OAUTH_USED
        control.rollback()
        return alive and once

    try:
        # Every other connection of this person to this client ends. Looked up after this grant
        # was committed: of two exchanges at once each sees the other's grant, so at most one
        # connection is left, never two. One that was itself replaced meanwhile replaces nothing.
        if not still_mine():
            raise invalid
        for (earlier_id,) in control.query(AgentGrant.id).filter(
            AgentGrant.user_id == user_id, AgentGrant.kind == GRANT_OAUTH, AgentGrant.client_id == client_id,
            AgentGrant.status == GRANT_ACTIVE, AgentGrant.id != grant_id,
        ).all():
            agents.revoke_grant(control, earlier_id)
        # Tokens of a grant that did not survive this are not handed out as if they worked
        if not still_mine():
            raise invalid
    except Exception:
        # Nor for a connection that could not be made the only one
        control.rollback()
        agents.revoke_grant(control, grant_id)
        raise
    return _tokens(access, refresh_token, scope)


def refresh(control: Session, client_id: str | None, token: str | None, resource: str | None) -> dict:
    """A refresh token for a new access token and a new refresh token. Commits. Raises Refused.

    The token presented is replaced. Presented again within `REFRESH_GRACE` it
    gives another pair (the first answer may have been lost on the way); later
    than that it revokes the whole grant, because one of its two holders is not
    the client.
    """
    invalid = Refused("invalid_grant", "The refresh token is not valid")
    if not token:
        raise Refused("invalid_request", "refresh_token is required")
    found = agents.find_credential(control, token)
    if not found or found.type != CREDENTIAL_REFRESH:
        raise invalid
    credential_id, grant_id = found.id, found.grant_id
    control.rollback()
    # Locked, the grant first (the order `agents.revoke_grant` takes them in): of two requests
    # with the same token the second sees what the first did
    grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().first()
    credential = control.query(AgentCredential).filter(
        AgentCredential.id == credential_id
    ).with_for_update().populate_existing().first()

    def refuse(refused: Refused = invalid, revoke: str | None = None) -> Refused:
        control.rollback()
        if revoke:
            logger.warning("revoking grant %s: %s", grant_id, revoke)
            agents.revoke_grant(control, grant_id)
        return refused

    if not grant or not credential or grant.kind != GRANT_OAUTH or grant.status != GRANT_ACTIVE:
        raise refuse()
    if client_id and client_id != grant.client_id:
        raise refuse()
    if resource and not _same_resource(resource):
        raise refuse(Refused("invalid_target", f"This server gives access to {settings.mcp_url} only"))
    now = utcnow()
    if credential.revoked_at:
        if not credential.replaced_by:
            raise refuse()
        if now - credential.revoked_at > REFRESH_GRACE:
            raise refuse(revoke="a replaced refresh token was presented again")
    if agents.unused_too_long(grant, now):
        raise refuse(revoke="not used for too long")
    if grant.space_id and not control.query(Membership.id).filter(
        Membership.user_id == grant.user_id, Membership.space_id == grant.space_id
    ).first():
        raise refuse()

    _access, access = agents.add_credential(control, grant.id, CREDENTIAL_ACCESS, now + ACCESS_LIFETIME)
    replacement, refresh_token = agents.add_credential(control, grant.id, CREDENTIAL_REFRESH)
    if not credential.revoked_at:
        credential.revoked_at, credential.replaced_by = now, replacement.id
    # Core update: `updated_at` is for changes of the grant, not for its use
    grants = AgentGrant.__table__
    control.execute(grants.update().where(grants.c.id == grant.id).values(last_used_at=now, updated_at=grant.updated_at))
    control.commit()
    return _tokens(access, refresh_token)


def purge(control: Session) -> None:
    """Forget authorization requests a day after they could last be answered. Commits."""
    control.query(OAuthRequest).filter(OAuthRequest.expires_at < utcnow() - REQUESTS_KEPT).delete(synchronize_session=False)
    control.commit()


def purge_job() -> None:
    """Scheduler entry point."""
    from .database import ControlSession
    with ControlSession() as control:
        try:
            purge(control)
        except Exception:
            control.rollback()
            logger.exception("old authorization requests were not purged")


# --- command line ------------------------------------------------------------

def main() -> None:
    from .database import ControlSession

    parser = argparse.ArgumentParser(description="OAuth clients entered by hand")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add-client", help="add a client and print its client id")
    add.add_argument("--name", required=True, help="shown to the person on the consent screen")
    add.add_argument("--redirect-uri", required=True, action="append", help="an address a code may be sent back to (repeatable)")
    commands.add_parser("list-clients")
    remove = commands.add_parser("remove-client")
    remove.add_argument("--id", required=True)
    args = parser.parse_args()

    with ControlSession() as control:
        if args.command == "add-client":
            client = OAuthClient(client_id="c_" + secrets.token_urlsafe(18), name=args.name, redirect_uris="\n".join(args.redirect_uri))
            control.add(client)
            control.commit()
            print(client.client_id)
        elif args.command == "list-clients":
            for client in control.query(OAuthClient).order_by(OAuthClient.created_at):
                print(f"{client.client_id}  {client.name}  {client.redirect_uris.replace(chr(10), ' ')}")
        else:
            control.query(OAuthClient).filter(OAuthClient.client_id == args.id).delete()
            control.commit()


if __name__ == "__main__":
    main()
