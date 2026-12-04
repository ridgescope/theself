"""OAuth for the MCP endpoint: the routes of the authorization server (`oauth.py` holds the rules).

Three kinds of routes:

- what a client calls: the metadata under `/.well-known/`, `/oauth/authorize`, `/oauth/token`;
- what the consent screen of the web app calls, as the signed-in person: `/api/v1/oauth/requests/...`.
  Closed to agents (no `@agent_access` mark), and to any browser but the one that made the request.
"""
import base64
import binascii
import html
import secrets
from typing import Optional
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, model_validator
from sqlalchemy.orm import Session

from .. import oauth, spaces
from ..auth import get_current_user
from ..config import settings
from ..database import get_control_db
from ..models import OAuthRequest, User

router = APIRouter(tags=["oauth"])

AUTHORIZE_PATH = "/oauth/authorize"
TOKEN_PATH = "/oauth/token"
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}

# The session cookie lists the authorization requests this browser made. The consent screen
# answers only those: a link to a request somebody else started (to have the person approve
# access for an application that is in the other one's hands) opens nothing.
SESSION_KEY = "oauth_requests"
SESSION_KEPT = 5


GONE = "This request has expired or was already answered. Start again from the application."
# The screen was shown to another account than the one signed in now
STALE = "This screen is out of date: another account is signed in now. Reload the page."


def consent_url(request_id: str) -> str:
    return f"{settings.frontend_url}/oauth/consent?request={request_id}"


def made_here(request: Request, request_id: str) -> bool:
    return request_id in request.session.get(SESSION_KEY, [])


# --- metadata ----------------------------------------------------------------

@router.get("/.well-known/oauth-authorization-server")
def authorization_server_metadata():
    """RFC 8414. `issuer` is the string clients compare `iss` and the resource metadata with: exactly `API_URL`."""
    return {
        "issuer": settings.api_url,
        "authorization_endpoint": settings.api_url + AUTHORIZE_PATH,
        "token_endpoint": settings.api_url + TOKEN_PATH,
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        # Public clients only: no secret, PKCE always
        "token_endpoint_auth_methods_supported": ["none"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
        # Rights are chosen by the person on the consent screen, not asked for in scopes.
        # A refresh token is always issued; the scope is named for clients that look for it.
        "scopes_supported": ["offline_access"],
    }


@router.get("/.well-known/oauth-protected-resource")
def protected_resource_metadata():
    """RFC 9728, at the root as well: the MCP application serves the same under `.../oauth-protected-resource/mcp`,
    which is where the 401 of the endpoint points; some clients look here first."""
    return {
        "resource": settings.mcp_url,
        "authorization_servers": [settings.api_url],
        "bearer_methods_supported": ["header"],
    }


# --- the authorization request -----------------------------------------------

def _page(message: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>theself</title>"
        "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1 style='font-size:1.25rem'>This connection cannot be made</h1><p>{html.escape(message)}</p></body>",
        status_code=status, headers=NO_STORE,
    )


@router.get(AUTHORIZE_PATH)
def authorize(request: Request, db: Session = Depends(get_control_db)):
    """Where a client sends the person. Keeps the request and shows the consent screen of the web app.

    Whether the person is signed in is found out there: the screen asks for the
    request with the session cookie, and offers the sign-in if there is none.
    """
    try:
        kept = oauth.start(db, request.query_params)
    except oauth.UnknownClient as unknown:
        return _page(str(unknown), 400)
    except oauth.Refused as refused:
        return RedirectResponse(oauth.redirect_back(
            refused.redirect_uri, error=refused.error, error_description=refused.description, state=refused.state,
        ), status_code=302, headers=NO_STORE)
    request.session[SESSION_KEY] = (request.session.get(SESSION_KEY, []) + [kept.id])[-SESSION_KEPT:]
    return RedirectResponse(consent_url(kept.id), status_code=302, headers=NO_STORE)


# --- the consent screen ------------------------------------------------------

class Answer(BaseModel):
    # From the screen the answer is given on (`consent_token` of the request as it was shown)
    consent_token: str


class Consent(Answer):
    # None: every space of the person
    space_id: Optional[str] = None
    can_write: bool = True
    can_delete: bool = False

    @model_validator(mode="after")
    def _delete_needs_write(self):
        if self.can_delete and not self.can_write:
            raise ValueError("can_delete needs can_write")
        return self


def _pending(request: Request, request_id: str, db: Session) -> OAuthRequest:
    kept = oauth.pending(db, request_id) if made_here(request, request_id) else None
    if not kept:
        # Also the answer for a request of another browser: nothing is said about it
        raise HTTPException(status_code=404, detail=GONE)
    return kept


def _shown_to(kept: OAuthRequest, answer: "Answer", user: User) -> None:
    """The answer comes from the screen that was shown to the person who is signed in now."""
    if not secrets.compare_digest(answer.consent_token, oauth.consent_token(kept.id, user)):
        raise HTTPException(status_code=409, detail=STALE)


@router.get("/api/v1/oauth/requests/{request_id}")
def consent_request(request_id: str, request: Request, db: Session = Depends(get_control_db), user: User = Depends(get_current_user)):
    """What the consent screen shows: who asks, and the spaces the person can choose from."""
    kept = _pending(request, request_id, db)
    return {
        "id": kept.id,
        # sent back with the answer: it says the screen was shown to this person
        "consent_token": oauth.consent_token(kept.id, user),
        "client_name": kept.client_name,
        # Where the code goes: the name is the client's own word, this is not
        "client_host": urlsplit(kept.redirect_uri).hostname,
        "user_email": user.email,
        "spaces": [{"id": space.id, "name": space.name, "kind": space.kind} for space, _role in spaces.user_spaces(db, user)],
        "expires_at": kept.expires_at,
    }


@router.post("/api/v1/oauth/requests/{request_id}/approve")
def approve(request_id: str, consent: Consent, request: Request, db: Session = Depends(get_control_db), user: User = Depends(get_current_user)):
    """The person's yes. Answers with the address to go to: the client's, with a code."""
    kept = _pending(request, request_id, db)
    _shown_to(kept, consent, user)
    space = None
    if consent.space_id:
        space = next((space for space, _role in spaces.user_spaces(db, user) if space.id == consent.space_id), None)
        if not space:
            raise HTTPException(status_code=404, detail="Space not found")
    redirect_to = oauth.approve(db, kept, user, space, consent.can_write, consent.can_delete)
    if not redirect_to:
        raise HTTPException(status_code=404, detail=GONE)
    return {"redirect_to": redirect_to}


@router.post("/api/v1/oauth/requests/{request_id}/deny")
def deny(request_id: str, answer: Answer, request: Request, db: Session = Depends(get_control_db), user: User = Depends(get_current_user)):
    """The person's no. Answers with the address to go to: the client's, with the refusal."""
    kept = _pending(request, request_id, db)
    _shown_to(kept, answer, user)
    redirect_to = oauth.deny(db, kept)
    if not redirect_to:
        raise HTTPException(status_code=404, detail=GONE)
    return {"redirect_to": redirect_to}


# --- tokens ------------------------------------------------------------------

def _client_id_of(request: Request, in_form: Optional[str]) -> Optional[str]:
    """Clients are public and name themselves in the form. One that sends its id as HTTP Basic is understood too."""
    if in_form:
        return in_form
    header = request.headers.get("Authorization", "")
    if header[:6].lower() == "basic ":
        try:
            return unquote(base64.b64decode(header[6:]).decode().split(":", 1)[0]) or None
        except (binascii.Error, UnicodeDecodeError):
            return None
    return None


@router.post(TOKEN_PATH)
def token(
    request: Request,
    db: Session = Depends(get_control_db),
    grant_type: Optional[str] = Form(None),
    client_id: Optional[str] = Form(None),
    code: Optional[str] = Form(None),
    redirect_uri: Optional[str] = Form(None),
    code_verifier: Optional[str] = Form(None),
    refresh_token: Optional[str] = Form(None),
    resource: Optional[str] = Form(None),
):
    """RFC 6749, 3.2: a code or a refresh token for tokens. Errors as its section 5.2 says."""
    client = _client_id_of(request, client_id)
    try:
        if grant_type == "authorization_code":
            answer = oauth.exchange_code(db, client, code, redirect_uri, code_verifier, resource)
        elif grant_type == "refresh_token":
            answer = oauth.refresh(db, client, refresh_token, resource)
        else:
            raise oauth.Refused("unsupported_grant_type", "grant_type must be authorization_code or refresh_token")
    except oauth.Refused as refused:
        return JSONResponse({"error": refused.error, "error_description": refused.description}, status_code=400, headers=NO_STORE)
    return JSONResponse(answer, headers=NO_STORE)
